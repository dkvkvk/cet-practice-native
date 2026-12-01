using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace CetPractice.Desktop
{
    internal sealed class SessionForm : Form
    {
        private readonly Backend backend;
        private readonly int id;
        private readonly AudioDeck audio;
        private readonly System.Windows.Forms.Timer autosave = new System.Windows.Forms.Timer { Interval = 5000 };
        private readonly SemaphoreSlim saveGate = new SemaphoreSlim(1, 1);
        private readonly Stopwatch clock = Stopwatch.StartNew();
        private readonly string clientId = Guid.NewGuid().ToString("N");
        private readonly Dictionary<string, string> answers = new Dictionary<string, string>();
        private readonly Dictionary<string, string> pending = new Dictionary<string, string>();
        private readonly ListBox navigation = new ListBox { Dock = DockStyle.Fill, IntegralHeight = false, Name = "QuestionNavigation", AccessibleName = "题目导航" };
        private readonly RichTextBox material = NativeControls.Reader();
        private readonly RichTextBox stem = NativeControls.Reader();
        private readonly FlowLayoutPanel choices = new FlowLayoutPanel { Name = "AnswerOptions", AccessibleName = "作答选项", Dock = DockStyle.Fill,
            WrapContents = false, AutoScroll = true, FlowDirection = FlowDirection.TopDown, BackColor = Color.White };
        private readonly TextBox draft = new TextBox { Name = "AnswerDraft", AccessibleName = "作答草稿", Dock = DockStyle.Fill, Multiline = true,
            MaxLength = 10000, ScrollBars = ScrollBars.Vertical };
        private readonly Button save = NativeControls.Button("保存进度");
        private readonly Button submit = NativeControls.Button("交卷", true);
        private readonly Button prev = NativeControls.Button("上一题");
        private readonly Button next = NativeControls.Button("下一题");
        private readonly Button clear = NativeControls.Button("清除作答");
        private readonly Button explanation = NativeControls.Button("解析与笔记");
        private readonly Button image = NativeControls.Button("查看题图");
        private readonly Label heading = NativeControls.Label(String.Empty, true);
        private readonly Label questionHeading = NativeControls.Label(String.Empty);
        private readonly Label status = NativeControls.Label("进度会在本机自动保存");
        private readonly Label score = NativeControls.Label(String.Empty);
        private Dictionary<string, object> data, session, paper;
        private List<Dictionary<string, object>> questions;
        private string imagePath;
        private bool updating, submitted, busy, savedOnExit, closing;
        private readonly bool listeningPractice;
        private long stateRevision, clientRevision;
        private int savedChange, change, elapsed;
        private double savedAudioPosition;
        private string savedAudioPaper;

        internal SessionForm(Backend backend, int id, Dictionary<string, object> data)
        {
            this.backend = backend;
            this.id = id;
            this.data = data;
            session = Data.Map(data, "session");
            paper = Data.Map(data, "paper");
            questions = Data.Rows(data, "questions").ToList();
            submitted = Data.Text(session, "submitted_at").Length > 0;
            listeningPractice = Data.Text(session, "mode") == "redo" && questions.Count > 0
                && questions.All(q => Data.Text(q, "section") == "listening");
            stateRevision = Data.Long(session, "state_revision");
            elapsed = Data.Int(session, "elapsed_sec");
            savedAudioPaper = Data.Text(session, "audio_paper_key");
            savedAudioPosition = Data.Number(session, "audio_pos");
            foreach (var item in Data.Map(session, "answers") ?? new Dictionary<string, object>())
                answers[item.Key] = Convert.ToString(item.Value);
            audio = new AudioDeck(backend, savedAudioPaper, savedAudioPosition);

            Text = Data.Paper(paper) + " · CET Practice";
            StartPosition = FormStartPosition.CenterParent;
            ClientSize = new Size(1160, 735);
            MinimumSize = new Size(820, 570);
            AutoScaleMode = AutoScaleMode.Font;
            Font = new Font("Segoe UI", 10);
            BackColor = NativeControls.Background;
            ForeColor = NativeControls.Ink;
            heading.Text = Data.Paper(paper) + (listeningPractice ? " · 听力专项" :
                Data.Text(session, "mode") == "full" ? "" : " · 错题重做");
            material.Name = "MaterialPane";
            material.AccessibleName = "材料";
            stem.Name = "QuestionStem";
            stem.AccessibleName = "题目";
            score.Name = "ResultSummary";
            score.AccessibleName = "练习结果";
            score.MaximumSize = new Size(1040, 0);
            score.Visible = false;

            TableLayoutPanel layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(16, 10, 16, 10), RowCount = 6, ColumnCount = 1 };
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.Controls.Add(heading, 0, 0);
            layout.Controls.Add(score, 0, 1);
            FlowLayoutPanel bar = NativeControls.Bar();
            Button exit = NativeControls.Button("返回");
            bar.Controls.AddRange(new Control[] { prev, next, clear, explanation, image, save, submit, exit });
            layout.Controls.Add(bar, 0, 2);
            layout.Controls.Add(BuildReaders(), 0, 3);
            layout.Controls.Add(audio.Control, 0, 4);
            layout.Controls.Add(status, 0, 5);
            Controls.Add(layout);

            navigation.SelectedIndexChanged += (_, e) => ShowQuestion();
            choices.SizeChanged += (_, e) => ResizeOptions();
            draft.TextChanged += (_, e) => { if (!updating && !submitted && Current != null) SetAnswer(draft.Text); };
            prev.Click += (_, e) => { if (navigation.SelectedIndex > 0) navigation.SelectedIndex--; };
            next.Click += (_, e) => { if (navigation.SelectedIndex < navigation.Items.Count - 1) navigation.SelectedIndex++; };
            clear.Click += (_, e) => { SetAnswer(null); ShowQuestion(); };
            save.Click += async (_, e) => await SaveFromButton();
            submit.Click += async (_, e) => await Submit();
            explanation.Click += async (_, e) => await Explain();
            image.Click += (_, e) => ShowImage();
            exit.Click += (_, e) => Close();
            autosave.Tick += async (_, e) => await SaveInBackground();
            Shown += (_, e) => { if (!submitted) autosave.Start(); };
            FormClosed += (_, e) => { autosave.Dispose(); audio.Dispose(); };
            int restore = questions.FindIndex(q => Data.Text(q, "uid") == Data.Text(session, "current_uid"));
            RenderNavigation(Math.Max(0, restore));
            RenderResult();
        }

        private Dictionary<string, object> Current
        {
            get
            {
                int index = navigation.SelectedIndex;
                return index >= 0 && index < questions.Count ? questions[index] : null;
            }
        }

        private Control BuildReaders()
        {
            TableLayoutPanel work = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 3, RowCount = 2 };
            work.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 186));
            work.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            work.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            work.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            work.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            work.Controls.Add(NativeControls.Label("题目导航"), 0, 0);
            work.Controls.Add(NativeControls.Label("材料"), 1, 0);
            work.Controls.Add(questionHeading, 2, 0);
            work.Controls.Add(navigation, 0, 1);
            work.Controls.Add(material, 1, 1);
            TableLayoutPanel right = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 2 };
            right.RowStyles.Add(new RowStyle(SizeType.Percent, 33));
            right.RowStyles.Add(new RowStyle(SizeType.Percent, 67));
            right.Controls.Add(stem, 0, 0);
            Panel answer = new Panel { Dock = DockStyle.Fill };
            answer.Controls.Add(choices);
            answer.Controls.Add(draft);
            right.Controls.Add(answer, 0, 1);
            work.Controls.Add(right, 2, 1);
            return work;
        }

        private void RenderNavigation(int index)
        {
            updating = true;
            navigation.BeginUpdate();
            navigation.Items.Clear();
            foreach (var question in questions) navigation.Items.Add(NavigationText(question));
            if (questions.Count > 0) navigation.SelectedIndex = Math.Min(index, questions.Count - 1);
            navigation.EndUpdate();
            updating = false;
            ShowQuestion(false);
        }

        private string NavigationText(Dictionary<string, object> question)
        {
            string uid = Data.Text(question, "uid");
            var verdict = Data.Map(Data.Map(Data.Map(session, "result"), "detail"), uid);
            string stamp = Data.Text(verdict, "verdict");
            string answer;
            string symbol = stamp == "correct" ? "✓" : stamp == "wrong" ? "×" :
                answers.TryGetValue(uid, out answer) && !String.IsNullOrWhiteSpace(answer) ? "●" : "○";
            return symbol + " " + Data.Section(question) + " · " + Data.Int(question, "q_no");
        }

        private void ShowQuestion(bool changeProgress = true)
        {
            if (updating || Current == null) return;
            updating = true;
            var question = Current;
            string uid = Data.Text(question, "uid");
            string key = Data.Text(question, "paper_key");
            var item = MaterialText.Pick(data, question);
            string group = Data.Text(question, "group_key");
            if (!group.StartsWith("text_", StringComparison.Ordinal)) group = "";
            else group = " · Text " + group.Substring(5);
            questionHeading.Text = Data.Section(question) + " · 第 " + Data.Int(question, "q_no") + " 题" + group;
            material.Text = MaterialText.Format(item, submitted);
            imagePath = MaterialText.Image(backend, item);
            string currentAnswer;
            answers.TryGetValue(uid, out currentAnswer);
            string content = MaterialText.Stem(question);
            if (submitted)
            {
                var itemResult = Data.Map(Data.Map(Data.Map(session, "result"), "detail"), uid);
                string verdict = Data.Text(itemResult, "verdict");
                if (verdict.Length > 0)
                    content += "\n\n" + Verdict(verdict) + " · 你的作答 " + Data.Fallback(Data.Text(itemResult, "choice"), "—")
                        + " · 参考答案 " + Data.Fallback(Data.Text(itemResult, "answer"), "—");
            }
            stem.Text = content;
            string type = Data.Text(question, "qtype");
            var options = MaterialText.Options(question, item);
            bool writable = type == "essay" || type == "translation";
            draft.Visible = writable;
            choices.Visible = !writable;
            draft.ReadOnly = submitted;
            if (writable)
            {
                draft.Text = currentAnswer ?? "";
            }
            else
            {
                choices.SuspendLayout();
                while (choices.Controls.Count > 0) choices.Controls[0].Dispose();
                foreach (var option in options)
                {
                    RadioButton choice = new RadioButton { Text = option.Key + "   " + option.Value, Tag = option.Key, UseMnemonic = false, AutoSize = true,
                        Margin = new Padding(9, 6, 9, 6), Enabled = !submitted, Checked = option.Key == currentAnswer,
                        AccessibleName = "选项 " + option.Key };
                    choice.CheckedChanged += (_, e) => { if (!updating && choice.Checked) SetAnswer((string)choice.Tag); };
                    choices.Controls.Add(choice);
                }
                if (options.Count == 0) choices.Controls.Add(NativeControls.Label("本题没有可选答案。"));
                choices.ResumeLayout();
                ResizeOptions();
            }
            string path = key == Data.Text(paper, "paper_key") ? Data.Text(paper, "audio_path") : "";
            audio.Configure(key, Data.Text(Data.Map(data, "audio_by_paper"), key), path);
            if (changeProgress) change++;
            updating = false;
            SetAvailable();
        }

        private void ResizeOptions()
        {
            foreach (Control choice in choices.Controls)
                choice.MaximumSize = new Size(Math.Max(80, choices.ClientSize.Width - 36), 0);
        }

        private static string Verdict(string verdict)
        {
            switch (verdict)
            {
                case "correct": return "答对";
                case "wrong": return "答错";
                case "unanswered": return "未作答";
                default: return "无参考答案";
            }
        }

        private void SetAnswer(string answer)
        {
            if (Current == null || submitted) return;
            string uid = Data.Text(Current, "uid");
            if (String.IsNullOrWhiteSpace(answer)) { answers.Remove(uid); answer = null; }
            else answers[uid] = answer;
            pending[uid] = answer;
            change++;
            updating = true;
            navigation.Items[navigation.SelectedIndex] = NavigationText(Current);
            updating = false;
            status.Text = "已作答 " + answers.Count + " / " + questions.Count + " · 等待保存";
            SetAvailable();
        }

        private void SetAvailable()
        {
            bool available = Current != null && !busy;
            navigation.Enabled = !busy;
            prev.Enabled = available && navigation.SelectedIndex > 0;
            next.Enabled = available && navigation.SelectedIndex < questions.Count - 1;
            clear.Enabled = available && !submitted && answers.ContainsKey(Data.Text(Current, "uid"));
            explanation.Enabled = available && (!listeningPractice || submitted);
            image.Enabled = available && imagePath != null;
            save.Enabled = available && !submitted;
            submit.Enabled = available && !submitted;
            choices.Enabled = draft.Enabled = !busy;
        }

        private async Task Flush(bool force)
        {
            if (submitted || Current == null) return;
            await saveGate.WaitAsync();
            try
            {
                if (submitted) return;
                double position = audio.Position;
                string audioPaper = audio.Paper;
                bool audioChanged = audioPaper != savedAudioPaper || Math.Abs(position - savedAudioPosition) >= 3;
                if (!force && change == savedChange && !audioChanged) return;
                int committingChange = change;
                var committing = new Dictionary<string, string>(pending);
                string uid = Data.Text(Current, "uid");
                var transport = await backend.Send("PUT", "/api/sessions/" + id, new
                {
                    answers = committing, current_uid = uid, elapsed_sec = elapsed + (int)clock.Elapsed.TotalSeconds,
                    audio_pos = position, audio_paper_key = audioPaper, client_id = clientId,
                    client_revision = ++clientRevision, base_revision = stateRevision
                });
                foreach (var answer in committing)
                {
                    string current;
                    if (pending.TryGetValue(answer.Key, out current) && current == answer.Value) pending.Remove(answer.Key);
                }
                stateRevision = Data.Long(transport, "state_revision");
                savedChange = committingChange;
                savedAudioPaper = audioPaper;
                savedAudioPosition = position;
                if (!IsDisposed)
                    status.Text = "已作答 " + answers.Count + " / " + questions.Count + (change == savedChange ? " · 已保存" : " · 等待保存");
            }
            finally { saveGate.Release(); }
        }

        private async Task SaveInBackground()
        {
            if (busy || closing || saveGate.CurrentCount == 0) return;
            try { await Flush(false); }
            catch (Exception ex) { if (!IsDisposed) status.Text = "保存失败 · " + ex.Message; }
        }

        private async Task SaveFromButton()
        {
            if (busy) return;
            busy = true;
            SetAvailable();
            try { await Flush(true); }
            catch (Exception ex) { if (!IsDisposed) NativeControls.ShowError(this, ex); }
            finally { busy = false; if (!IsDisposed) SetAvailable(); }
        }

        private async Task Explain()
        {
            if (busy || Current == null) return;
            string uid = Data.Text(Current, "uid");
            if (!submitted && MessageBox.Show(this, "打开后会记录本题已查看解析。继续？", "查看解析", MessageBoxButtons.OKCancel,
                MessageBoxIcon.Question) != DialogResult.OK) return;
            busy = true;
            SetAvailable();
            try
            {
                if (!submitted) await backend.Send("POST", "/api/sessions/" + id + "/reveal", new { uid });
                var question = await backend.Get("/api/questions/" + Uri.EscapeDataString(uid) + "?session=" + id);
                if (IsDisposed) return;
                using (var window = new DetailForm(backend, question)) window.ShowDialog(this);
            }
            catch (Exception ex) { if (!IsDisposed) NativeControls.ShowError(this, ex); }
            finally { busy = false; if (!IsDisposed) SetAvailable(); }
        }

        private async Task Submit()
        {
            if (busy || submitted) return;
            if (MessageBox.Show(this, "提交本次作答并查看结果？", "交卷", MessageBoxButtons.OKCancel,
                MessageBoxIcon.Question) != DialogResult.OK) return;
            busy = true;
            SetAvailable();
            try
            {
                await Flush(true);
                var response = await backend.Send("POST", "/api/sessions/" + id + "/submit");
                submitted = true;
                autosave.Stop();
                session["submitted_at"] = "submitted";
                session["result"] = Data.Map(response, "result");
                int index = navigation.SelectedIndex;
                RenderNavigation(index);
                RenderResult();
                data = await backend.Get("/api/sessions/" + id);
                session = Data.Map(data, "session");
                questions = Data.Rows(data, "questions").ToList();
                RenderNavigation(index);
                RenderResult();
            }
            catch (Exception ex) { if (!IsDisposed) NativeControls.ShowError(this, ex); }
            finally { busy = false; if (!IsDisposed) SetAvailable(); }
        }

        private void RenderResult()
        {
            score.Visible = submitted;
            if (!submitted) return;
            var result = Data.Map(session, "result");
            string accuracy = Data.Value(result, "accuracy") == null ? "—" : Data.Number(result, "accuracy").ToString("P1");
            score.Text = "已交卷   正确 " + Data.Int(result, "correct") + "   错误 " + Data.Int(result, "wrong")
                + "   未答 " + Data.Int(result, "unanswered") + "   无参考答案 " + Data.Int(result, "no_key") + "   正确率 " + accuracy;
            var estimate = Data.Map(result, "score");
            if (Data.Int(estimate, "total") > 0)
                score.Text += "   参考分 " + Data.Text(estimate, "earned") + " / " + Data.Text(estimate, "total");
            status.Text = Data.Fallback(Data.Text(result, "note"), "本次交卷记录已保存");
        }

        private void ShowImage()
        {
            if (imagePath == null) return;
            try
            {
                using (var window = new Form { Text = "试卷题图", StartPosition = FormStartPosition.CenterParent, ClientSize = new Size(880, 650) })
                using (Image source = Image.FromFile(imagePath))
                {
                    window.Controls.Add(new PictureBox { Dock = DockStyle.Fill, SizeMode = PictureBoxSizeMode.Zoom, Image = source, BackColor = Color.White });
                    window.ShowDialog(this);
                }
            }
            catch (IOException ex) { NativeControls.ShowError(this, ex); }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            base.OnFormClosing(e);
            if (submitted || savedOnExit || Current == null) return;
            e.Cancel = true;
            if (!closing && !busy) SaveAndClose();
        }

        private async void SaveAndClose()
        {
            closing = busy = true;
            SetAvailable();
            try
            {
                await Flush(true);
                savedOnExit = true;
            }
            catch (Exception ex)
            {
                savedOnExit = MessageBox.Show(this, ex.Message + "\n\n是否仍然关闭本次练习？", "保存未完成",
                    MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
            }
            closing = busy = false;
            if (savedOnExit) BeginInvoke(new Action(Close));
            else SetAvailable();
        }
    }
}
