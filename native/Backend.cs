using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace CetPractice.Desktop
{
    internal sealed class Backend : IDisposable
    {
        private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        private readonly HttpClient http = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
        {
            Timeout = TimeSpan.FromSeconds(16)
        };
        private readonly StringBuilder stderr = new StringBuilder();
        private Process process;
        private string instanceToken;
        private string instanceId;
        private bool ready;
        private readonly ReleaseContent release;
        private readonly bool bundledRuntime;

        internal string RuntimeDirectory { get; private set; }
        internal string ProfileDirectory { get; private set; }

        internal Backend(string runtimeDirectory, string profileDirectory)
        {
            ProfileDirectory = profileDirectory;
            release = new ReleaseContent(profileDirectory);
            bundledRuntime = File.Exists(Path.Combine(runtimeDirectory, "CET-Practice-Backend.exe"));
            RuntimeDirectory = bundledRuntime ? runtimeDirectory : release.RuntimePath;
        }

        internal bool HasRuntime { get { return bundledRuntime || release.RuntimeReady; } }
        internal Task PrepareRuntime(IProgress<string> progress, CancellationToken cancellation)
        {
            return bundledRuntime ? Task.FromResult(0) : release.PrepareRuntime(progress, cancellation);
        }

        internal async Task Start()
        {
            string executable = Path.Combine(RuntimeDirectory, "CET-Practice-Backend.exe");
            if (!File.Exists(executable))
                throw new FileNotFoundException("找不到题库组件。请完整解压程序文件夹。", executable);

            Directory.CreateDirectory(ProfileDirectory);
            ProcessStartInfo start = new ProcessStartInfo(executable, "--no-browser --port 0")
            {
                WorkingDirectory = RuntimeDirectory,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            };
            start.EnvironmentVariables["CET_PRACTICE_USER_DIR"] = ProfileDirectory;
            process = new Process { StartInfo = start };
            process.ErrorDataReceived += (_, e) =>
            {
                if (e.Data == null) return;
                lock (stderr)
                {
                    if (stderr.Length > 5000) stderr.Clear();
                    stderr.AppendLine(e.Data);
                }
            };
            process.Start();
            process.BeginErrorReadLine();
            process.BeginOutputReadLine();

            string recordPath = Path.Combine(ProfileDirectory, "data", "server.json");
            DateTime deadline = DateTime.UtcNow.AddSeconds(40);
            while (DateTime.UtcNow < deadline && !process.HasExited)
            {
                Dictionary<string, object> record = null;
                try
                {
                    if (File.Exists(recordPath)) record = Parse(File.ReadAllText(recordPath, Encoding.UTF8));
                }
                catch (IOException) { }
                catch (ArgumentException) { }
                // An old record or another process must never become our API or shutdown target.
                int port = Data.Int(record, "port");
                if (port > 0 && Data.Int(record, "pid") == process.Id)
                {
                    instanceToken = Data.Text(record, "token");
                    instanceId = Data.Text(record, "instance_id");
                    http.BaseAddress = new Uri("http://127.0.0.1:" + port + "/");
                    break;
                }
                await Task.Delay(120).ConfigureAwait(false);
            }
            while (http.BaseAddress != null && DateTime.UtcNow < deadline && !process.HasExited)
            {
                try
                {
                    Dictionary<string, object> health = await Send("GET", "/api/health").ConfigureAwait(false);
                    if (Data.Bool(health, "ok") && Data.Text(health, "instance_id") == instanceId)
                    {
                        ready = true;
                        return;
                    }
                }
                catch (HttpRequestException) { }
                catch (TaskCanceledException) { }
                await Task.Delay(150).ConfigureAwait(false);
            }
            lock (stderr)
                throw new InvalidOperationException("题库未能启动。请确认程序已完整解压且学习数据未被其他实例占用。\n" + stderr);
        }

        internal Dictionary<string, object> Parse(string source)
        {
            lock (json) return json.Deserialize<Dictionary<string, object>>(source);
        }

        internal async Task<string> Request(string method, string path, object body = null)
        {
            using (HttpRequestMessage request = new HttpRequestMessage(new HttpMethod(method), path))
            {
                if (body != null)
                {
                    string serialized;
                    lock (json) serialized = json.Serialize(body);
                    request.Content = new StringContent(serialized, Encoding.UTF8, "application/json");
                }
                if (path == "/api/local/shutdown" && !String.IsNullOrEmpty(instanceToken))
                    request.Headers.Add("X-CET6-Instance", instanceToken);
                using (HttpResponseMessage response = await http.SendAsync(request).ConfigureAwait(false))
                {
                    string contents = await response.Content.ReadAsStringAsync().ConfigureAwait(false);
                    if (!response.IsSuccessStatusCode)
                    {
                        string detail;
                        try { detail = Data.Text(Parse(contents), "detail"); }
                        catch (ArgumentException) { detail = String.Empty; }
                        if (String.IsNullOrEmpty(detail)) detail = response.ReasonPhrase;
                        throw new InvalidOperationException((int)response.StatusCode + " · " + detail);
                    }
                    return contents;
                }
            }
        }

        internal async Task<Dictionary<string, object>> Send(string method, string path, object body = null)
        {
            return Parse(await Request(method, path, body).ConfigureAwait(false));
        }

        internal Task<Dictionary<string, object>> Get(string path) { return Send("GET", path); }

        internal string AudioPath(string relative)
        {
            if (String.IsNullOrEmpty(relative)) return null;
            string configured = Data.Text(ReadProfileSettings(), "resource_directory");
            string resourceDirectory = Path.GetFullPath(Path.Combine(RuntimeDirectory,
                String.IsNullOrEmpty(configured) ? "resources" : configured));
            return ExistingChild(resourceDirectory, relative) ?? release.CachedAudio(relative);
        }

        internal bool CanFetchAudio(string relative) { return release.HasAudio(relative); }

        internal bool CanFetchPaperAudio(string paperKey)
        {
            if (String.IsNullOrEmpty(paperKey)) return false;
            string prefix = "";
            if (paperKey.StartsWith("cet4-", StringComparison.Ordinal))
            {
                prefix = "cet4/";
                paperKey = paperKey.Substring(5);
            }
            int index = paperKey.LastIndexOf('-');
            return index > 0 && release.HasAudio(prefix + paperKey.Substring(0, index)
                + "/第" + paperKey.Substring(index + 1) + "套/听力/听力音频.m4a");
        }

        internal async Task<string> GetAudio(string relative, IProgress<string> progress, CancellationToken cancellation)
        {
            string local = AudioPath(relative);
            return local ?? await release.FetchAudio(relative, progress, cancellation).ConfigureAwait(false);
        }

        internal string ImagePath(string relative)
        {
            return ExistingChild(Path.Combine(RuntimeDirectory, "_internal", "kaoyan-assets"),
                relative.TrimStart('/').Substring("kaoyan-assets/".Length));
        }

        private Dictionary<string, object> ReadProfileSettings()
        {
            string path = Path.Combine(ProfileDirectory, "settings.json");
            return File.Exists(path) ? Parse(File.ReadAllText(path, Encoding.UTF8)) : null;
        }

        private static string ExistingChild(string parent, string relative)
        {
            string fullParent = Path.GetFullPath(parent).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
                + Path.DirectorySeparatorChar;
            string fullPath = Path.GetFullPath(Path.Combine(fullParent, relative));
            return fullPath.StartsWith(fullParent, StringComparison.OrdinalIgnoreCase) && File.Exists(fullPath) ? fullPath : null;
        }

        public void Dispose()
        {
            try
            {
                if (process != null && !process.HasExited)
                {
                    if (ready)
                    {
                        try { Request("POST", "/api/local/shutdown").Wait(2500); }
                        catch (AggregateException) { }
                    }
                    if (!process.WaitForExit(3500)) process.Kill();
                }
            }
            catch (InvalidOperationException) { }
            finally
            {
                if (process != null) process.Dispose();
                http.Dispose();
            }
        }
    }
}
