using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace CetPractice.Desktop
{
    internal sealed class ReleaseContent
    {
        private const string Release = "https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/";
        private const string NoAudio = Release + "CET-Practice-v1.5.0-Windows-x64-NoAudio.zip";
        private const string WithAudio = Release + "CET-Practice-v1.5.0-Windows-x64-WithAudio.zip";
        private const long RuntimeSize = 46603132, AudioArchiveSize = 825900729;
        private const string RuntimeHash = "4abb942aa5ea5eedf4674b4e8385759a9c53ac1f3aac59e535e4e007edd49168";
        private const string RuntimeExe = "CET-Practice-Backend.exe";
        private const int BufferSize = 65536;
        private static readonly HttpClient Remote = CreateClient();
        private static readonly Lazy<Dictionary<string, object>> Catalog = new Lazy<Dictionary<string, object>>(ReadCatalog);
        private readonly string content, audio;
        internal string RuntimePath { get; private set; }

        internal ReleaseContent(string profile)
        {
            content = Path.GetFullPath(Path.Combine(profile, "content"));
            RuntimePath = Path.Combine(content, "runtime-1.5.0");
            audio = Path.Combine(content, "audio-1.5.0");
        }

        internal bool RuntimeReady
        {
            get {
                return File.Exists(Path.Combine(RuntimePath, "ready.txt"))
                    && File.Exists(Path.Combine(RuntimePath, RuntimeExe))
                    && File.Exists(Path.Combine(RuntimePath, "_internal", "seed", "cet6.db"));
            }
        }

        internal bool HasAudio(string relative)
        {
            return !String.IsNullOrEmpty(relative) && Catalog.Value.ContainsKey(relative.Replace('\\', '/'));
        }

        internal string CachedAudio(string relative)
        {
            if (!HasAudio(relative)) return null;
            var entry = Data.Map(Catalog.Value, relative.Replace('\\', '/'));
            string file = Child(audio, relative);
            return File.Exists(file) && new FileInfo(file).Length == Data.Long(entry, "bytes") ? file : null;
        }

        internal async Task PrepareRuntime(IProgress<string> progress, CancellationToken cancellation)
        {
            if (RuntimeReady) return;
            Directory.CreateDirectory(content);
            string work = Path.Combine(content, ".setup-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(work);
            try
            {
                string zipPath = Path.Combine(work, "upstream.zip");
                Report(progress, "正在连接 GitHub，准备下载题库组件（约 44 MiB）…");
                using (var request = new HttpRequestMessage(HttpMethod.Get, NoAudio))
                using (var response = await Remote.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellation).ConfigureAwait(false))
                {
                    response.EnsureSuccessStatusCode();
                    using (var stream = await response.Content.ReadAsStreamAsync().ConfigureAwait(false))
                        await SaveVerified(stream, zipPath, RuntimeSize, RuntimeHash, "正在下载题库组件", progress, cancellation).ConfigureAwait(false);
                }
                Report(progress, "正在校验并解压题库组件…");
                string staging = Path.Combine(work, "runtime");
                await Task.Run(() => ExtractRuntime(zipPath, staging, cancellation), cancellation).ConfigureAwait(false);
                cancellation.ThrowIfCancellationRequested();
                if (Directory.Exists(RuntimePath))
                    Directory.Move(RuntimePath, Path.Combine(work, "previous"));
                try { Directory.Move(staging, RuntimePath); }
                catch
                {
                    string previous = Path.Combine(work, "previous");
                    if (Directory.Exists(previous) && !Directory.Exists(RuntimePath)) Directory.Move(previous, RuntimePath);
                    throw;
                }
            }
            finally { Directory.Delete(work, true); }
        }

        internal async Task<string> FetchAudio(string relative, IProgress<string> progress, CancellationToken cancellation)
        {
            string existing = CachedAudio(relative);
            if (existing != null) return existing;
            if (!HasAudio(relative)) throw new InvalidOperationException("这套试卷没有可用的官方听力。");
            string key = relative.Replace('\\', '/');
            var entry = Data.Map(Catalog.Value, key);
            long header = Data.Long(entry, "header"), packed = Data.Long(entry, "packed");
            long size = Data.Long(entry, "bytes");
            int method = Data.Int(entry, "method");
            string output = Child(audio, key);
            Directory.CreateDirectory(Path.GetDirectoryName(output));
            string temp = output + "." + Guid.NewGuid().ToString("N") + ".partial";
            Report(progress, "正在连接 GitHub，仅下载本套听力…");
            try
            {
                int headerSize = 30;
                using (var response = await AudioRange(header, headerSize, cancellation).ConfigureAwait(false))
                {
                    byte[] bytes = await response.Content.ReadAsByteArrayAsync().ConfigureAwait(false);
                    if (bytes.Length != headerSize || BitConverter.ToUInt32(bytes, 0) != 0x04034b50
                        || BitConverter.ToUInt16(bytes, 8) != method || (BitConverter.ToUInt16(bytes, 6) & 1) != 0)
                        throw new InvalidDataException("官方听力包的索引已改变。");
                    headerSize += BitConverter.ToUInt16(bytes, 26) + BitConverter.ToUInt16(bytes, 28);
                }
                using (var response = await AudioRange(header + headerSize, packed, cancellation).ConfigureAwait(false))
                using (var source = await response.Content.ReadAsStreamAsync().ConfigureAwait(false))
                {
                    if (method == 8)
                    {
                        using (var unpacked = new DeflateStream(source, CompressionMode.Decompress))
                            await SaveVerified(unpacked, temp, size, Data.Text(entry, "sha256"), "正在下载本套听力", progress, cancellation).ConfigureAwait(false);
                    }
                    else if (method == 0)
                        await SaveVerified(source, temp, size, Data.Text(entry, "sha256"), "正在下载本套听力", progress, cancellation).ConfigureAwait(false);
                    else throw new InvalidDataException("官方听力包使用了不受支持的压缩格式。");
                }
                cancellation.ThrowIfCancellationRequested();
                if (File.Exists(output)) File.Replace(temp, output, null);
                else File.Move(temp, output);
                return output;
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
        }

        private static async Task<HttpResponseMessage> AudioRange(long start, long count, CancellationToken cancellation)
        {
            long end = start + count - 1;
            using (var request = new HttpRequestMessage(HttpMethod.Get, WithAudio + "?cet_range=" + start))
            {
                request.Headers.Range = new RangeHeaderValue(start, end);
                var response = await Remote.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellation).ConfigureAwait(false);
                var range = response.Content.Headers.ContentRange;
                if (response.StatusCode == HttpStatusCode.PartialContent && range != null
                    && range.From == start && range.To == end && range.Length == AudioArchiveSize
                    && (!response.Content.Headers.ContentLength.HasValue || response.Content.Headers.ContentLength == count))
                    return response;
                int status = (int)response.StatusCode;
                response.Dispose();
                throw new IOException("GitHub 没有返回这套官方听力的数据片段（HTTP " + status + "）。请重试。");
            }
        }

        private static async Task SaveVerified(Stream input, string output, long length, string expectedHash,
            string action, IProgress<string> progress, CancellationToken cancellation)
        {
            using (var file = new FileStream(output, FileMode.CreateNew, FileAccess.Write, FileShare.None, BufferSize, true))
            using (var sha = SHA256.Create())
            {
                var buffer = new byte[BufferSize];
                long written = 0;
                int lastPercent = -1, count;
                while ((count = await input.ReadAsync(buffer, 0, buffer.Length, cancellation).ConfigureAwait(false)) != 0)
                {
                    written += count;
                    if (written > length) throw new InvalidDataException("下载的数据超出预期大小。");
                    sha.TransformBlock(buffer, 0, count, buffer, 0);
                    await file.WriteAsync(buffer, 0, count, cancellation).ConfigureAwait(false);
                    int percent = (int)(100 * written / length);
                    if (percent != lastPercent)
                    {
                        Report(progress, action + " " + percent + "%");
                        lastPercent = percent;
                    }
                }
                sha.TransformFinalBlock(new byte[0], 0, 0);
                string digest = BitConverter.ToString(sha.Hash).Replace("-", "");
                if (written != length || !String.Equals(digest, expectedHash, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("下载校验失败。请重试。");
            }
        }

        private static void ExtractRuntime(string zipPath, string folder, CancellationToken cancellation)
        {
            const string prefix = "CET-Practice/";
            const string web = "_internal/frontend/dist/";
            Directory.CreateDirectory(folder);
            using (var file = File.OpenRead(zipPath))
            using (var zip = new ZipArchive(file, ZipArchiveMode.Read))
            {
                foreach (var item in zip.Entries)
                {
                    cancellation.ThrowIfCancellationRequested();
                    if (item.Name.Length == 0 || !item.FullName.StartsWith(prefix, StringComparison.Ordinal)) continue;
                    string name = item.FullName.Substring(prefix.Length);
                    if (name == "CET-Practice.exe") name = RuntimeExe;
                    else if (name.StartsWith(web + "kaoyan-assets/", StringComparison.Ordinal))
                        name = "_internal/" + name.Substring(web.Length);
                    else if ((!name.StartsWith("_internal/", StringComparison.Ordinal) || name.StartsWith("_internal/frontend/", StringComparison.Ordinal))
                        && !name.StartsWith("third_party_licenses/", StringComparison.Ordinal)
                        && name != "THIRD_PARTY_NOTICES.md" && name != "LICENSE-NOTICE.md")
                        continue;
                    string destination = Child(folder, name);
                    Directory.CreateDirectory(Path.GetDirectoryName(destination));
                    using (Stream source = item.Open())
                    using (var target = new FileStream(destination, FileMode.CreateNew))
                        source.CopyTo(target);
                }
            }
            if (!File.Exists(Path.Combine(folder, RuntimeExe)) || !File.Exists(Path.Combine(folder, "_internal", "seed", "cet6.db")))
                throw new InvalidDataException("题库发布包缺少程序或题库。");
            File.WriteAllText(Path.Combine(folder, "ready.txt"), "1.5.0");
        }

        private static string Child(string directory, string relative)
        {
            string parent = Path.GetFullPath(directory).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
                + Path.DirectorySeparatorChar;
            string path = Path.GetFullPath(Path.Combine(parent, relative.Replace('/', Path.DirectorySeparatorChar)));
            if (!path.StartsWith(parent, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("下载文件路径无效。");
            return path;
        }

        private static void Report(IProgress<string> progress, string message)
        {
            if (progress != null) progress.Report(message);
        }

        private static Dictionary<string, object> ReadCatalog()
        {
            using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("ListeningCatalog.json"))
            {
                if (stream == null) return new Dictionary<string, object>();
                using (var reader = new StreamReader(stream))
                    return new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(reader.ReadToEnd());
            }
        }

        private static HttpClient CreateClient()
        {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            var client = new HttpClient(new HttpClientHandler { MaxAutomaticRedirections = 5 });
            client.Timeout = TimeSpan.FromMinutes(4);
            client.DefaultRequestHeaders.UserAgent.ParseAdd("CET-Practice-Native/1.5");
            return client;
        }
    }
}
