using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using System.Windows.Media;
using CancellationTokenSource = System.Threading.CancellationTokenSource;

namespace CetPractice.Desktop
{
    internal sealed class AudioDeck : IDisposable
    {
        private readonly Backend backend;
        private readonly MediaPlayer player = new MediaPlayer();
        private readonly Timer clock = new Timer { Interval = 250 };
        private readonly Button play = NativeControls.Button("播放听力");
        private readonly TrackBar progress = new TrackBar { Name = "AudioProgress", AccessibleName = "听力进度", Minimum = 0, Maximum = 1,
            TickStyle = TickStyle.None, Width = 260, Height = 32, AutoSize = false };
        private readonly Label timestamp = NativeControls.Label("无听力音频");
        private readonly ComboBox speed = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "听力倍速", Width = 76 };
        private readonly ComboBox passages = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "听力篇目", Width = 170 };
        private readonly Button jump = NativeControls.Button("跳转篇目");
        private static readonly Lazy<Dictionary<string, object>> Cues = new Lazy<Dictionary<string, object>>(ReadCues);
        private readonly Dictionary<string, double> positions = new Dictionary<string, double>();
        private string relativeFile, downloadProgress;
        private bool available, needsDownload;
        private CancellationTokenSource transfer;
        private bool opened, ready, playing, busy, disposed;
        private int generation;

        internal FlowLayoutPanel Control { get; private set; }
        internal string Paper { get; private set; }

        internal double Position
        {
            get
            {
                if (ready) return Math.Max(0, player.Position.TotalSeconds);
                double previous;
                return Paper != null && positions.TryGetValue(Paper, out previous) ? previous : 0;
            }
        }

        internal AudioDeck(Backend backend, string previousPaper, double previousPosition)
        {
            this.backend = backend;
            if (!String.IsNullOrEmpty(previousPaper)) positions[previousPaper] = previousPosition;
            Control = NativeControls.Bar();
            Control.Controls.AddRange(new System.Windows.Forms.Control[] { play, progress, timestamp, speed, passages, jump });
            speed.Items.AddRange(new object[] { "0.75×", "1.0×", "1.25×", "1.5×" });
            speed.SelectedIndex = 1;
            speed.SelectedIndexChanged += (_, e) => { if (ready) player.SpeedRatio = Rate; };
            play.Click += async (_, e) => await Toggle();
            progress.Scroll += (_, e) => { if (ready) player.Position = TimeSpan.FromSeconds(progress.Value); };
            player.MediaOpened += (_, e) =>
            {
                ready = true;
                busy = false;
                double previous;
                if (Paper != null && positions.TryGetValue(Paper, out previous)) Seek(previous);
                FillPassages();
                player.SpeedRatio = Rate;
                player.Play();
                playing = true;
                Refresh();
            };
            player.MediaEnded += (_, e) => { playing = false; Refresh(); };
            player.MediaFailed += (_, e) =>
            {
                opened = ready = playing = busy = false;
                player.Close();
                passages.Items.Clear();
                Refresh();
                timestamp.Text = "Windows 无法播放这份音频";
            };
            clock.Tick += (_, e) => Refresh();
            passages.SelectedIndexChanged += (_, e) => jump.Enabled = ready && passages.SelectedItem != null;
            jump.Click += (_, e) =>
            {
                var cue = passages.SelectedItem as Passage;
                if (ready && cue != null) { Seek(cue.Start); Refresh(); }
            };
            clock.Start();
            Refresh();
        }

        private double Rate { get { return new[] { 0.75, 1.0, 1.25, 1.5 }[Math.Max(0, speed.SelectedIndex)]; } }

        internal void Configure(string paper, string url, string file)
        {
            if (paper == Paper) return;
            if (Paper != null) positions[Paper] = Position;
            generation++;
            if (transfer != null) transfer.Cancel();
            transfer = null;
            downloadProgress = null;
            player.Close();
            opened = ready = playing = busy = false;
            Paper = paper;
            relativeFile = file;
            bool bundled = !String.IsNullOrEmpty(url) || backend.AudioPath(file) != null;
            needsDownload = !bundled && (!String.IsNullOrEmpty(file) ? backend.CanFetchAudio(file) : backend.CanFetchPaperAudio(paper));
            available = bundled || needsDownload;
            passages.Items.Clear();
            Refresh();
        }

        private async Task Toggle()
        {
            if (transfer != null) { transfer.Cancel(); return; }
            if (busy || !available) return;
            if (playing)
            {
                player.Pause();
                playing = false;
                Refresh();
                return;
            }
            if (ready)
            {
                if (player.NaturalDuration.HasTimeSpan && Position >= player.NaturalDuration.TimeSpan.TotalSeconds - 0.5) Seek(0);
                player.Play();
                playing = true;
                Refresh();
                return;
            }
            if (opened) return;

            int openGeneration = generation;
            busy = true;
            Refresh();
            try
            {
                if (String.IsNullOrEmpty(relativeFile))
                {
                    var response = await backend.Get("/api/papers/" + Uri.EscapeDataString(Paper));
                    if (disposed || openGeneration != generation) return;
                    relativeFile = Data.Text(Data.Map(response, "paper"), "audio_path");
                }
                string path = backend.AudioPath(relativeFile);
                if (path == null)
                {
                    using (var request = new CancellationTokenSource())
                    {
                        transfer = request;
                        downloadProgress = "正在连接 GitHub…";
                        Refresh();
                        try
                        {
                            path = await backend.GetAudio(relativeFile, new Progress<string>(message =>
                            {
                                if (!disposed && openGeneration == generation && transfer == request) downloadProgress = message;
                            }), request.Token);
                        }
                        finally
                        {
                            if (transfer == request) transfer = null;
                        }
                    }
                }
                if (disposed || openGeneration != generation) return;
                needsDownload = false;
                downloadProgress = null;
                player.Open(new Uri(path));
                opened = true;
            }
            catch (OperationCanceledException)
            {
                if (!disposed && openGeneration == generation)
                {
                    busy = false;
                    downloadProgress = null;
                    Refresh();
                }
            }
            catch (Exception ex)
            {
                if (!disposed && openGeneration == generation)
                {
                    busy = false;
                    downloadProgress = null;
                    Refresh();
                    MessageBox.Show(Control, ex.Message, "听力播放", MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
            }
        }

        private void Seek(double seconds)
        {
            if (player.NaturalDuration.HasTimeSpan)
                seconds = Math.Min(seconds, player.NaturalDuration.TimeSpan.TotalSeconds);
            player.Position = TimeSpan.FromSeconds(Math.Max(0, seconds));
        }

        private void FillPassages()
        {
            passages.Items.Clear();
            if (Paper == null || !player.NaturalDuration.HasTimeSpan) return;
            var set = Data.Map(Cues.Value, Paper);
            double duration = player.NaturalDuration.TimeSpan.TotalSeconds;
            if (Math.Abs(duration - Data.Number(set, "duration")) >= 1.0) return;
            foreach (var cue in Data.Rows(set, "cues"))
            {
                double start = Data.Number(cue, "start");
                if (start >= 0 && start < duration)
                    passages.Items.Add(new Passage(start, "第 " + Data.Int(cue, "number") + " 篇 · "
                        + Data.Int(cue, "from") + "–" + Data.Int(cue, "to") + " 题"));
            }
            if (passages.Items.Count > 0) passages.SelectedIndex = 0;
        }

        private static Dictionary<string, object> ReadCues()
        {
            var result = new Dictionary<string, object>();
            var json = new JavaScriptSerializer();
            var assembly = Assembly.GetExecutingAssembly();
            foreach (string name in new[] { "CET4ListeningCues.json", "CET6ListeningCues.json" })
            {
                using (Stream stream = assembly.GetManifestResourceStream(name))
                {
                    if (stream == null) continue;
                    using (var reader = new StreamReader(stream))
                        foreach (var pair in json.Deserialize<Dictionary<string, object>>(reader.ReadToEnd())) result[pair.Key] = pair.Value;
                }
            }
            return result;
        }

        private sealed class Passage
        {
            internal readonly double Start;
            private readonly string label;
            internal Passage(double start, string label) { Start = start; this.label = label; }
            public override string ToString() { return label; }
        }

        private void Refresh()
        {
            play.Enabled = transfer != null || (available && !busy);
            play.Text = transfer != null ? "取消下载" : busy ? "正在读取听力…" : playing ? "暂停" :
                needsDownload ? "下载并播放" : "播放听力";
            progress.Enabled = ready;
            speed.Enabled = available;
            passages.Enabled = ready && passages.Items.Count > 0;
            jump.Enabled = ready && passages.SelectedItem != null;
            double seconds = Position;
            double duration = ready && player.NaturalDuration.HasTimeSpan ? player.NaturalDuration.TimeSpan.TotalSeconds : 0;
            progress.Maximum = Math.Max(1, (int)Math.Ceiling(duration));
            progress.Value = Math.Min(progress.Maximum, (int)seconds);
            if (downloadProgress != null) timestamp.Text = downloadProgress;
            else if (available)
                timestamp.Text = TimeSpan.FromSeconds(seconds).ToString(@"mm\:ss") + " / " +
                    (duration > 0 ? TimeSpan.FromSeconds(duration).ToString(@"mm\:ss") : "—");
            else
                timestamp.Text = "无听力音频";
        }

        public void Dispose()
        {
            if (disposed) return;
            disposed = true;
            if (transfer != null) transfer.Cancel();
            clock.Dispose();
            player.Close();
        }
    }
}
