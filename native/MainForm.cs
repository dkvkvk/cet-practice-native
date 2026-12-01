using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace CetPractice.Desktop
{
    internal sealed class MainForm : Form
    {
        private static readonly string[] Exams = { "cet4", "cet6", "kaoyan" };
        private readonly Backend backend;
        private readonly ComboBox exam = new ComboBox { Name = "ExamSelector", AccessibleName = "考试类型", DropDownStyle = ComboBoxStyle.DropDownList, Width = 162 };
        private readonly ComboBox wrongFilter = new ComboBox { Name = "WrongFilter", AccessibleName = "错题题型", DropDownStyle = ComboBoxStyle.DropDownList, Width = 130 };
        private readonly CheckBox unresolved = new CheckBox { Text = "只看未掌握", Checked = true, AutoSize = true, Margin = new Padding(9, 9, 11, 5) };
        private readonly TabControl tabs = new TabControl { Name = "MainTabs", Dock = DockStyle.Fill };
        private readonly DataGridView papers = NativeControls.Grid(new[] { "试卷", "客观题", "听力", "进度" }, new[] { 44, 13, 13, 30 });
        private readonly DataGridView wrong = NativeControls.Grid(new[] { "试卷", "题型", "题目", "错题状态" }, new[] { 30, 15, 36, 19 });
        private readonly DataGridView history = NativeControls.Grid(new[] { "试卷", "类型", "交卷时间", "正确", "错误", "正确率" }, new[] { 30, 11, 21, 8, 8, 12 });
        private readonly Button start = NativeControls.Button("开始 / 继续练习", true);
        private readonly Button listening = NativeControls.Button("听力专项", true);
        private readonly Button restart = NativeControls.Button("重新练习");
        private readonly Button redo = NativeControls.Button("重做当前筛选", true);
        private readonly Button redoSelected = NativeControls.Button("重做选中");
        private readonly Button wrongDetails = NativeControls.Button("查看题目与解析");
        private readonly Button openHistory = NativeControls.Button("打开练习结果", true);
        private readonly Label status = NativeControls.Label("正在启动本地题库…");
        private readonly Button prepare = NativeControls.Button("下载题库组件", true);
        private readonly Button refresh = NativeControls.Button("刷新");
        private readonly Button export = NativeControls.Button("导出备份");
        private readonly Button import = NativeControls.Button("导入备份");
        private CancellationTokenSource preparation;
        private List<Dictionary<string, object>> wrongRows = new List<Dictionary<string, object>>();
        private bool ready, switchingExam, blocked;
        private int loadSequence;

        internal MainForm(Backend backend)
        {
            this.backend = backend;
            Text = "英语研习室 · CET Practice";
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(1080, 700);
            MinimumSize = new Size(750, 530);
            AutoScaleMode = AutoScaleMode.Font;
            Font = new Font("Segoe UI", 10);
            BackColor = NativeControls.Background;
            ForeColor = NativeControls.Ink;

            TableLayoutPanel layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(18, 12, 18, 12), RowCount = 4, ColumnCount = 1 };
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.Controls.Add(NativeControls.Label("英语研习室", true), 0, 0);

            FlowLayoutPanel top = NativeControls.Bar();
            Button vocabulary = NativeControls.Button("背单词", true);
            vocabulary.Click += (_, e) =>
            {
                try { using (var form = new VocabularyForm(backend.ProfileDirectory)) form.ShowDialog(this); }
                catch (Exception error) { NativeControls.ShowError(this, error); }
            };
            top.Controls.AddRange(new Control[] { NativeControls.Label("考试"), exam, vocabulary, prepare, refresh, export, import });
            layout.Controls.Add(top, 0, 1);
            layout.Controls.Add(tabs, 0, 2);
            layout.Controls.Add(status, 0, 3);
            Controls.Add(layout);

            papers.Name = "PaperList";
            papers.AccessibleName = "试卷库";
            papers.MultiSelect = false;
            wrong.Name = "WrongList";
            wrong.AccessibleName = "错题本";
            history.Name = "HistoryList";
            history.AccessibleName = "练习历史";
            history.MultiSelect = false;
            AddPage("试卷库", papers, listening, start, restart);
            AddPage("错题本", wrong, NativeControls.Label("题型"), wrongFilter, unresolved, redo, redoSelected, wrongDetails);
            AddPage("练习历史", history, openHistory);

            exam.Items.AddRange(new object[] { "英语四级 CET-4", "英语六级 CET-6", "考研英语" });
            exam.SelectedIndex = 1;
            ResetFilters();
            exam.SelectedIndexChanged += async (_, e) =>
            {
                if (!ready) return;
                ResetFilters();
                try { File.WriteAllText(Path.Combine(backend.ProfileDirectory, "desktop-exam.txt"), CurrentExam); }
                catch (IOException) { }
                await Reload();
            };
            tabs.SelectedIndexChanged += async (_, e) => await Reload();
            refresh.Click += async (_, e) => await Reload();
            export.Click += async (_, e) => await Execute(ExportBackup);
            import.Click += async (_, e) => await Execute(ImportBackup);
            start.Click += async (_, e) => await StartSelected(false);
            listening.Click += async (_, e) => await StartListening();
            restart.Click += async (_, e) => await StartSelected(true);
            papers.CellDoubleClick += async (_, e) => { if (e.RowIndex >= 0) await StartSelected(false); };
            wrongFilter.SelectedIndexChanged += (_, e) => FilterWrong();
            unresolved.CheckedChanged += (_, e) => FilterWrong();
            redo.Click += async (_, e) => await StartRedo(wrong.Rows.Cast<DataGridViewRow>());
            redoSelected.Click += async (_, e) => await StartRedo(wrong.SelectedRows.Cast<DataGridViewRow>().OrderBy(row => row.Index));
            wrongDetails.Click += async (_, e) => await ShowWrongDetails();
            wrong.CellDoubleClick += async (_, e) => { if (e.RowIndex >= 0) await ShowWrongDetails(); };
            openHistory.Click += async (_, e) => await ShowHistory();
            history.CellDoubleClick += async (_, e) => { if (e.RowIndex >= 0) await ShowHistory(); };
            papers.SelectionChanged += (_, e) => SetAvailable();
            history.SelectionChanged += (_, e) => SetAvailable();
            wrong.SelectionChanged += (_, e) => SetAvailable();
            exam.Enabled = tabs.Enabled = refresh.Enabled = export.Enabled = import.Enabled = false;
            prepare.Visible = !backend.HasRuntime;
            prepare.Click += async (_, e) =>
            {
                if (preparation != null) preparation.Cancel();
                else await InitializeStudy();
            };
            FormClosing += (_, e) => { if (preparation != null) preparation.Cancel(); };
            Shown += async (_, e) =>
            {
                if (backend.HasRuntime) await InitializeStudy();
                else status.Text = "可以直接背单词。首次做题请点击「下载题库组件」（约 44 MiB），听力按套下载。";
            };
        }

        private async Task InitializeStudy()
        {
            using (var task = new CancellationTokenSource())
            {
                preparation = task;
                prepare.Text = "取消下载";
                try
                {
                    await backend.PrepareRuntime(new Progress<string>(s => { if (!IsDisposed) status.Text = s; }), task.Token);
                    if (task.IsCancellationRequested || IsDisposed) return;
                    prepare.Enabled = false;
                    status.Text = "正在打开本地题库…";
                    await backend.Start();
                    if (IsDisposed) return;
                    string previous = Path.Combine(backend.ProfileDirectory, "desktop-exam.txt");
                    if (File.Exists(previous))
                    {
                        int remembered = Array.IndexOf(Exams, File.ReadAllText(previous).Trim());
                        if (remembered >= 0) exam.SelectedIndex = remembered;
                    }
                    ResetFilters();
                    ready = tabs.Enabled = exam.Enabled = refresh.Enabled = export.Enabled = import.Enabled = true;
                    prepare.Visible = false;
                    await Reload();
                }
                catch (OperationCanceledException)
                {
                    if (!IsDisposed) status.Text = "下载已取消。可以继续背单词，或稍后下载题库。";
                }
                catch (Exception ex)
                {
                    if (!IsDisposed) { status.Text = "题库未准备好，可点击按钮重试。"; NativeControls.ShowError(this, ex); }
                }
                finally
                {
                    preparation = null;
                    if (!IsDisposed && !ready)
                    {
                        prepare.Visible = prepare.Enabled = true;
                        prepare.Text = backend.HasRuntime ? "重试打开题库" : "下载题库组件";
                    }
                }
            }
        }

        private string CurrentExam { get { return Exams[Math.Max(0, exam.SelectedIndex)]; } }

        private void AddPage(string title, DataGridView grid, params Control[] tools)
        {
            TabPage page = new TabPage(title) { Padding = new Padding(11), BackColor = Color.White };
            TableLayoutPanel content = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 2 };
            content.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            content.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            FlowLayoutPanel actions = NativeControls.Bar();
            actions.Controls.AddRange(tools);
            content.Controls.Add(actions, 0, 0);
            content.Controls.Add(grid, 0, 1);
            page.Controls.Add(content);
            tabs.TabPages.Add(page);
        }

        private void ResetFilters()
        {
            switchingExam = true;
            wrongRows.Clear();
            wrong.Rows.Clear();
            wrongFilter.Items.Clear();
            wrongFilter.Items.AddRange(CurrentExam == "kaoyan"
                ? new object[] { "全部题型", "完形填空", "阅读理解", "新题型" }
                : new object[] { "全部题型", "听力", "阅读" });
            wrongFilter.SelectedIndex = 0;
            switchingExam = false;
        }

        private async Task Reload()
        {
            if (!ready || IsDisposed) return;
            int sequence = ++loadSequence;
            string selectedExam = CurrentExam;
            int tab = tabs.SelectedIndex;
            blocked = true;
            SetAvailable();
            status.Text = "正在读取本地记录…";
            try
            {
                if (tab == 0)
                {
                    var data = await backend.Get("/api/papers?exam=" + selectedExam);
                    if (!ActiveLoad(sequence)) return;
                    papers.Rows.Clear();
                    foreach (var paper in Data.Rows(data, "papers"))
                        Add(papers, paper, Data.Paper(paper), Data.Int(paper, "objective_total"),
                            AudioLabel(paper),
                            Data.Value(paper, "active_session_id") != null && Data.Text(paper, "status") == "in_progress"
                                ? "进行中 · 已答 " + Data.Int(paper, "active_answered")
                                : Data.Value(paper, "last_submitted_session_id") != null ? "已交卷" : "未开始");
                    status.Text = "共 " + papers.Rows.Count + " 套试卷 · 学习数据保存在本机";
                }
                else if (tab == 1)
                {
                    var data = await backend.Get("/api/review/wrong");
                    if (!ActiveLoad(sequence)) return;
                    wrongRows = Data.Rows(data, "wrong").Where(r => Data.Exam(r) == selectedExam).ToList();
                    FilterWrong();
                }
                else
                {
                    var data = await backend.Get("/api/history?limit=1000");
                    if (!ActiveLoad(sequence)) return;
                    history.Rows.Clear();
                    foreach (var row in Data.Rows(data, "history").Where(r => Data.Exam(r) == selectedExam))
                        Add(history, row, Data.Paper(row), HistoryMode(row),
                            Data.Text(row, "submitted_at"), Data.Int(row, "correct"), Data.Int(row, "wrong"),
                            Data.Value(row, "accuracy") == null ? "—" : Data.Number(row, "accuracy").ToString("P1"));
                    status.Text = "共 " + history.Rows.Count + " 份交卷记录";
                }
            }
            catch (Exception ex)
            {
                if (ActiveLoad(sequence)) { status.Text = "读取本地记录失败"; NativeControls.ShowError(this, ex); }
            }
            finally
            {
                if (ActiveLoad(sequence)) { blocked = false; SetAvailable(); }
            }
        }

        private bool ActiveLoad(int sequence) { return !IsDisposed && sequence == loadSequence; }

        private void FilterWrong()
        {
            if (switchingExam) return;
            string[] cats = CurrentExam == "kaoyan" ? new[] { "", "cloze", "reading1", "matching" } : new[] { "", "listening", "reading" };
            string category = cats[Math.Max(0, wrongFilter.SelectedIndex)];
            var selected = new HashSet<string>(wrong.SelectedRows.Cast<DataGridViewRow>()
                .Select(row => Data.Text(row.Tag as Dictionary<string, object>, "uid")));
            wrong.Rows.Clear();
            foreach (var row in wrongRows.Where(r => (!unresolved.Checked || !Data.Bool(r, "resolved"))
                && (category.Length == 0 || Data.WrongCategory(r) == category)))
            {
                string stem = Data.Fallback(Data.Text(row, "preview"), Data.Text(row, "stem"));
                if (String.IsNullOrWhiteSpace(stem)) stem = "第 " + Data.Int(row, "q_no") + " 题";
                Add(wrong, row, Data.Paper(row), Data.Section(row), Data.OneLine(stem),
                    (Data.Bool(row, "resolved") ? "已掌握" : "未掌握") + " · 错 " + Data.Int(row, "wrong_count") + " 次");
            }
            wrong.ClearSelection();
            foreach (DataGridViewRow row in wrong.Rows)
                row.Selected = selected.Contains(Data.Text(row.Tag as Dictionary<string, object>, "uid"));
            redo.Text = "重做当前筛选（" + wrong.Rows.Count + "）";
            if (tabs.SelectedIndex == 1)
                status.Text = wrong.Rows.Count == 0 ? (wrongRows.Count == 0 ? "交卷后，答错的题会自动收录" : "没有符合筛选条件的错题")
                    : "显示 " + wrong.Rows.Count + " 道错题 · 按住 Ctrl 可选多题";
            SetAvailable();
        }

        private static void Add(DataGridView grid, Dictionary<string, object> row, params object[] values)
        {
            grid.Rows[grid.Rows.Add(values)].Tag = row;
        }

        private static Dictionary<string, object> Selected(DataGridView grid)
        {
            return grid.SelectedRows.Count == 0 ? null : grid.SelectedRows[0].Tag as Dictionary<string, object>;
        }

        private void SetAvailable()
        {
            var paper = Selected(papers);
            start.Enabled = !blocked && paper != null;
            listening.Enabled = start.Enabled && AudioLabel(paper) != "—";
            start.Text = Data.Text(paper, "status") == "in_progress" ? "继续练习" : "开始练习";
            restart.Enabled = start.Enabled && (Data.Value(paper, "active_session_id") != null || Data.Value(paper, "last_submitted_session_id") != null);
            redo.Enabled = !blocked && wrong.Rows.Count > 0;
            redoSelected.Enabled = !blocked && wrong.SelectedRows.Count > 0;
            wrongDetails.Enabled = !blocked && wrong.SelectedRows.Count == 1;
            openHistory.Enabled = !blocked && Selected(history) != null;
        }

        private string AudioLabel(Dictionary<string, object> paper)
        {
            string path = Data.Text(paper, "audio_path");
            if (Data.Bool(paper, "has_audio") || backend.AudioPath(path) != null) return "可播放";
            return backend.CanFetchAudio(path) ? "按需下载" : "—";
        }

        private async Task Execute(Func<Task> operation)
        {
            if (!ready || blocked) return;
            blocked = true;
            SetAvailable();
            try { await operation(); }
            catch (Exception ex) { if (!IsDisposed) NativeControls.ShowError(this, ex); }
            finally { if (!IsDisposed) { blocked = false; SetAvailable(); } }
        }

        private Task StartSelected(bool fresh)
        {
            var paper = Selected(papers);
            if (paper == null) return Task.FromResult(0);
            return Execute(async () =>
            {
                if (fresh && MessageBox.Show(this, "开始一次新练习？原有作答记录会保留。", "重新练习",
                    MessageBoxButtons.OKCancel, MessageBoxIcon.Question) != DialogResult.OK) return;
                var response = await backend.Send("POST", "/api/sessions?paper_key=" +
                    Uri.EscapeDataString(Data.Text(paper, "paper_key")) + "&restart=" + (fresh ? "true" : "false"));
                await OpenSession(Data.Int(response, "session_id"));
            });
        }

        private Task StartRedo(IEnumerable<DataGridViewRow> rows)
        {
            string[] ids = rows.Select(r => Data.Text(r.Tag as Dictionary<string, object>, "uid")).Where(id => id.Length > 0).ToArray();
            if (ids.Length == 0) return Task.FromResult(0);
            return Execute(async () =>
            {
                var response = await backend.Send("POST", "/api/sessions/redo", new { uids = ids, mode = "wrong_redo" });
                await OpenSession(Data.Int(response, "session_id"));
            });
        }

        private static string HistoryMode(Dictionary<string, object> row)
        {
            string mode = Data.Text(row, "mode");
            return mode == "full" ? "整卷" : mode == "redo" ? "专项练习" : "错题重做";
        }

        private Task StartListening()
        {
            var paper = Selected(papers);
            string key = Data.Text(paper, "paper_key");
            if (AudioLabel(paper) == "—" || !Regex.IsMatch(key, @"\A[A-Za-z0-9-]+\z"))
                return Task.FromResult(0);
            return Execute(async () =>
            {
                string folder = Path.Combine(backend.ProfileDirectory, "listening");
                Directory.CreateDirectory(folder);
                string bookmark = Path.Combine(folder, key + ".txt");
                int previous;
                if (File.Exists(bookmark) && Int32.TryParse(File.ReadAllText(bookmark), out previous))
                {
                    Dictionary<string, object> existing = null;
                    try { existing = await backend.Get("/api/sessions/" + previous); }
                    catch (InvalidOperationException error)
                    {
                        if (!error.Message.StartsWith("404 · ", StringComparison.Ordinal)) throw;
                    }
                    var stored = Data.Map(existing, "session");
                    if (Data.Text(stored, "paper_key") == key && Data.Text(stored, "mode") == "redo"
                        && Data.Rows(existing, "questions").Any()
                        && Data.Rows(existing, "questions").All(q => Data.Text(q, "section") == "listening"))
                    {
                        DialogResult choice = Data.Text(stored, "submitted_at").Length == 0 ? DialogResult.No
                            : MessageBox.Show(this, "这套听力已有交卷记录。选择「是」开始新练习，选择「否」查看上次结果。",
                                "听力专项", MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2);
                        if (choice == DialogResult.Cancel) return;
                        if (choice == DialogResult.No) { await OpenSession(previous, existing); return; }
                    }
                }
                var detail = await backend.Get("/api/papers/" + Uri.EscapeDataString(key));
                string[] uids = Data.Rows(detail, "questions").Where(q => Data.Text(q, "section") == "listening")
                    .Select(q => Data.Text(q, "uid")).Where(uid => uid.Length > 0).ToArray();
                if (uids.Length == 0) throw new InvalidOperationException("这套试卷没有可练习的听力题。");
                var created = await backend.Send("POST", "/api/sessions/redo", new { uids, mode = "redo" });
                int id = Data.Int(created, "session_id");
                File.WriteAllText(bookmark, id.ToString(System.Globalization.CultureInfo.InvariantCulture));
                await OpenSession(id);
            });
        }

        private Task ShowHistory()
        {
            var record = Selected(history);
            return record == null ? Task.FromResult(0) : Execute(() => OpenSession(Data.Int(record, "id")));
        }

        private Task ShowWrongDetails()
        {
            var record = Selected(wrong);
            if (record == null) return Task.FromResult(0);
            return Execute(async () =>
            {
                var question = await backend.Get("/api/questions/" + Uri.EscapeDataString(Data.Text(record, "uid")));
                using (var details = new DetailForm(backend, question))
                    details.ShowDialog(this);
            });
        }

        private async Task OpenSession(int id, Dictionary<string, object> existing = null)
        {
            var data = existing ?? await backend.Get("/api/sessions/" + id);
            if (IsDisposed) return;
            using (var session = new SessionForm(backend, id, data))
                session.ShowDialog(this);
            await Reload();
        }

        private async Task ExportBackup()
        {
            using (SaveFileDialog dialog = new SaveFileDialog { Filter = "备份 JSON|*.json", FileName = "CET-Practice-" + DateTime.Now.ToString("yyyy-MM-dd") + ".json" })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                string data = await backend.Request("GET", "/api/backup/export");
                File.WriteAllText(dialog.FileName, data, new UTF8Encoding(false));
                status.Text = "已导出学习记录";
            }
        }

        private async Task ImportBackup()
        {
            using (OpenFileDialog dialog = new OpenFileDialog { Filter = "备份 JSON|*.json" })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                if (MessageBox.Show(this, "将备份合并到本机已有的学习记录？", "导入备份", MessageBoxButtons.OKCancel,
                    MessageBoxIcon.Question) != DialogResult.OK) return;
                var backup = backend.Parse(File.ReadAllText(dialog.FileName, Encoding.UTF8));
                await backend.Send("POST", "/api/backup/import?merge=true", new { data = backup });
                await Reload();
                status.Text = "已合并备份中的学习记录";
            }
        }
    }
}
