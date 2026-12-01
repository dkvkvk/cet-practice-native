using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Speech.Synthesis;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace CetPractice.Desktop
{
    internal sealed class VocabularyWord
    {
        public VocabularyWord() { }
        public string Term { get; set; }
        public string Meaning { get; set; }
        public int Stage { get; set; }
        public long DueUtc { get; set; }
    }

    internal sealed class VocabularyStore
    {
        private readonly string file;
        private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        internal List<VocabularyWord> Words { get; private set; }

        internal VocabularyStore(string profile)
        {
            file = Path.Combine(profile, "vocabulary.json");
            if (File.Exists(file))
                Words = json.Deserialize<List<VocabularyWord>>(File.ReadAllText(file, Encoding.UTF8));
            else
            {
                Words = Starter.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)
                    .Select(line => line.Split('|')).Select(fields => new VocabularyWord {
                        Term = fields[0], Meaning = fields[1]
                    }).ToList();
            }
        }

        internal void Change(Action action)
        {
            string snapshot = json.Serialize(Words);
            string scratch = file + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                action();
                File.WriteAllText(scratch, json.Serialize(Words), new UTF8Encoding(false));
                if (File.Exists(file)) File.Replace(scratch, file, null);
                else File.Move(scratch, file);
            }
            catch
            {
                Words = json.Deserialize<List<VocabularyWord>>(snapshot);
                throw;
            }
            finally
            {
                if (File.Exists(scratch)) File.Delete(scratch);
            }
        }

        internal int Import(IEnumerable<string> lines)
        {
            int count = 0;
            Change(() =>
            {
                var known = new HashSet<string>(Words.Select(w => w.Term), StringComparer.OrdinalIgnoreCase);
                foreach (string line in lines)
                {
                    string[] values = line.Split(new[] { '\t' }, 2);
                    string term = values[0].Trim();
                    if (!ValidTerm(term) || !known.Add(term)) continue;
                    Words.Add(new VocabularyWord { Term = term, Meaning = values.Length < 2 ? "" : values[1].Trim() });
                    count++;
                }
            });
            return count;
        }

        internal static bool ValidTerm(string term)
        {
            return term.Length > 0 && term.Length <= 160 && term.Any(c => (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z'));
        }

        private const string Starter = @"accommodation|住宿；住处
advance|提前；预先；进展
announce|宣布；通知
appointment|预约；约会
approximately|大约
assignment|任务；作业
attend|出席；参加
available|可用的；有空的
budget|预算
campus|校园
cancel|取消
charge|收费；费用；负责
colleague|同事
commute|通勤
confirm|确认
consequence|后果；结果
convenient|方便的
deadline|截止日期
delay|延迟；耽搁
departure|出发；离开
discount|折扣
document|文件；记录
efficient|高效的
emergency|紧急情况
enroll|注册；报名
equipment|设备
estimate|估算；估计
exhibition|展览
expense|开支；费用
facility|设施
feedback|反馈
flexible|灵活的
guarantee|保证；担保
improve|改善；提高
interview|面试；访谈
lecture|讲座；授课
maintenance|维护；保养
negotiate|谈判；协商
notice|通知；注意到
opportunity|机会
overlook|忽略；俯瞰
participate|参加；参与
postpone|推迟
procedure|程序；步骤
qualify|具备资格；使合格
receipt|收据；收到
recommend|推荐；建议
refund|退款
relocate|迁移；搬迁
renew|续期；更新
requirement|要求；必要条件
reservation|预订；保留意见
schedule|日程；安排
shift|轮班；转移
significant|显著的；重要的
subscription|订阅
suggest|建议；表明
temporary|暂时的
transfer|转移；换乘；转账
volunteer|志愿者；自愿做
workshop|研讨班；工作坊";
    }

    internal sealed class VocabularyForm : Form
    {
        private static readonly int[] Intervals = { 1, 3, 7, 14, 30 };
        private readonly VocabularyStore store;
        private readonly Queue<string> queue = new Queue<string>();
        private readonly Label count = NativeControls.Label("");
        private readonly Label term = NativeControls.Label("", true);
        private readonly RichTextBox meaning = NativeControls.Reader();
        private readonly Button show = NativeControls.Button("显示释义", true);
        private readonly Button known = NativeControls.Button("认识");
        private readonly Button unknown = NativeControls.Button("不认识");
        private readonly Button skip = NativeControls.Button("跳过");
        private readonly Button listen = NativeControls.Button("朗读");
        private readonly DataGridView words = NativeControls.Grid(new[] { "单词或短语", "释义", "下次复习" }, new[] { 25, 52, 23 });
        private readonly TextBox inputTerm = new TextBox { AccessibleName = "单词或短语", Width = 170, MaxLength = 160 };
        private readonly TextBox inputMeaning = new TextBox { AccessibleName = "中文释义", Width = 310, MaxLength = 900 };
        private readonly Label libraryStatus = NativeControls.Label("");
        private VocabularyWord active;
        private SpeechSynthesizer voice;
        private int done, total;

        internal VocabularyForm(string profile)
        {
            store = new VocabularyStore(profile);
            Text = "背单词 · CET Practice";
            StartPosition = FormStartPosition.CenterParent;
            ClientSize = new Size(900, 568);
            MinimumSize = new Size(710, 440);
            Font = new Font("Segoe UI", 10);
            BackColor = NativeControls.Background;
            var tabs = new TabControl { Dock = DockStyle.Fill, Padding = new Point(16, 6) };
            tabs.TabPages.Add(Review());
            tabs.TabPages.Add(Library());
            Controls.Add(tabs);
            tabs.SelectedIndexChanged += (_, e) => { if (tabs.SelectedIndex == 1) FillLibrary(); };
            BeginReview(false);
            FormClosed += (_, e) => { if (voice != null) voice.Dispose(); };
        }

        private static TableLayoutPanel BuildLayout()
        {
            return new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, Padding = new Padding(18), BackColor = Color.White };
        }

        private TabPage Review()
        {
            var page = new TabPage("词卡复习");
            var body = BuildLayout();
            body.RowCount = 5;
            body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            var chooser = NativeControls.Bar();
            Button due = NativeControls.Button("复习到期");
            Button all = NativeControls.Button("复习全部");
            due.Click += (_, e) => BeginReview(false);
            all.Click += (_, e) => BeginReview(true);
            chooser.Controls.AddRange(new Control[] { due, all });
            term.AccessibleName = "当前单词";
            meaning.AccessibleName = "单词释义";
            var actions = NativeControls.Bar();
            actions.Controls.AddRange(new Control[] { listen, show, known, unknown, skip });
            show.Click += (_, e) => Reveal();
            known.Click += (_, e) => Rate(true);
            unknown.Click += (_, e) => Rate(false);
            skip.Click += (_, e) => Advance();
            listen.Click += (_, e) => Speak();
            body.Controls.Add(chooser, 0, 0);
            body.Controls.Add(count, 0, 1);
            body.Controls.Add(term, 0, 2);
            body.Controls.Add(meaning, 0, 3);
            body.Controls.Add(actions, 0, 4);
            page.Controls.Add(body);
            return page;
        }

        private TabPage Library()
        {
            var page = new TabPage("单词本");
            var body = BuildLayout();
            body.RowCount = 4;
            body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            var inputs = NativeControls.Bar();
            Button save = NativeControls.Button("添加 / 更新", true);
            inputs.Controls.AddRange(new Control[] { NativeControls.Label("单词或短语"), inputTerm,
                NativeControls.Label("中文释义"), inputMeaning, save });
            var actions = NativeControls.Bar();
            Button import = NativeControls.Button("导入 TXT / TSV");
            Button delete = NativeControls.Button("删除选中");
            actions.Controls.AddRange(new Control[] { import, delete });
            words.AccessibleName = "单词本列表";
            words.MultiSelect = false;
            words.CellDoubleClick += (_, e) =>
            {
                if (e.RowIndex < 0) return;
                var word = (VocabularyWord)words.Rows[e.RowIndex].Tag;
                inputTerm.Text = word.Term;
                inputMeaning.Text = word.Meaning;
                inputMeaning.Focus();
            };
            save.Click += (_, e) => Edit();
            delete.Click += (_, e) => Delete();
            import.Click += (_, e) => Import();
            body.Controls.Add(inputs, 0, 0);
            body.Controls.Add(actions, 0, 1);
            body.Controls.Add(words, 0, 2);
            body.Controls.Add(libraryStatus, 0, 3);
            page.Controls.Add(body);
            return page;
        }

        private void BeginReview(bool all)
        {
            queue.Clear();
            done = 0;
            long now = DateTime.UtcNow.Ticks;
            foreach (var word in store.Words.Where(w => all || w.DueUtc <= now).OrderBy(w => w.DueUtc))
                queue.Enqueue(word.Term);
            total = queue.Count;
            active = null;
            Advance();
        }

        private void Advance()
        {
            if (active != null) done++;
            active = null;
            while (queue.Count > 0 && active == null)
            {
                string item = queue.Dequeue();
                active = store.Words.FirstOrDefault(w => String.Equals(w.Term, item, StringComparison.OrdinalIgnoreCase));
                if (active == null) done++;
            }
            count.Text = "已复习 " + done + " / " + total;
            term.Text = active != null ? active.Term : total == 0 ? "目前没有到期单词" : "本轮复习完成";
            meaning.Text = active != null ? "" : "可打开单词本添加新词，或点击「复习全部」。";
            show.Enabled = listen.Enabled = skip.Enabled = active != null;
            known.Enabled = unknown.Enabled = false;
        }

        private void Reveal()
        {
            if (active == null) return;
            meaning.Text = Data.Fallback(active.Meaning, "这张词卡还没有释义，可在单词本中补充。");
            known.Enabled = unknown.Enabled = true;
        }

        private void Rate(bool recognized)
        {
            if (active == null) return;
            string current = active.Term;
            if (Try(() => store.Change(() =>
            {
                var entry = store.Words.First(w => String.Equals(w.Term, current, StringComparison.OrdinalIgnoreCase));
                if (recognized)
                {
                    int step = Math.Min(Math.Max(0, entry.Stage), Intervals.Length - 1);
                    entry.DueUtc = DateTime.UtcNow.AddDays(Intervals[step]).Ticks;
                    entry.Stage = Math.Min(step + 1, Intervals.Length - 1);
                }
                else
                {
                    entry.Stage = 0;
                    entry.DueUtc = DateTime.UtcNow.AddMinutes(10).Ticks;
                }
            }))) Advance();
        }

        private void Speak()
        {
            if (active == null) return;
            Try(() =>
            {
                if (voice == null)
                {
                    var candidate = new SpeechSynthesizer();
                    var english = candidate.GetInstalledVoices().FirstOrDefault(v => v.Enabled
                        && v.VoiceInfo.Culture.TwoLetterISOLanguageName == "en");
                    if (english == null)
                    {
                        candidate.Dispose();
                        throw new InvalidOperationException("Windows 未安装英文朗读语音，词卡仍可正常复习。");
                    }
                    candidate.SelectVoice(english.VoiceInfo.Name);
                    voice = candidate;
                }
                voice.SpeakAsyncCancelAll();
                voice.SpeakAsync(active.Term);
            });
        }

        private void FillLibrary()
        {
            words.Rows.Clear();
            foreach (var word in store.Words.OrderBy(w => w.Term, StringComparer.OrdinalIgnoreCase))
            {
                string due = word.DueUtc <= DateTime.UtcNow.Ticks ? "可复习"
                    : new DateTime(word.DueUtc, DateTimeKind.Utc).ToLocalTime().ToString("MM/dd HH:mm");
                words.Rows[words.Rows.Add(word.Term, word.Meaning, due)].Tag = word;
            }
            libraryStatus.Text = "共 " + store.Words.Count + " 词。双击单词可编辑释义。";
        }

        private void Edit()
        {
            string value = inputTerm.Text.Trim();
            if (!VocabularyStore.ValidTerm(value)) { libraryStatus.Text = "请输入英文单词或短语。"; return; }
            if (!Try(() => store.Change(() =>
            {
                var existing = store.Words.FirstOrDefault(w => String.Equals(w.Term, value, StringComparison.OrdinalIgnoreCase));
                if (existing == null)
                {
                    existing = new VocabularyWord { Term = value };
                    store.Words.Add(existing);
                }
                existing.Meaning = inputMeaning.Text.Trim();
            }))) return;
            inputTerm.Clear();
            inputMeaning.Clear();
            FillLibrary();
            libraryStatus.Text = "已保存 " + value + "。";
        }

        private void Delete()
        {
            if (words.SelectedRows.Count == 0) return;
            var selected = (VocabularyWord)words.SelectedRows[0].Tag;
            if (MessageBox.Show(this, "从单词本删除 " + selected.Term + "？", "单词本",
                MessageBoxButtons.OKCancel, MessageBoxIcon.Question) != DialogResult.OK) return;
            if (Try(() => store.Change(() => store.Words.Remove(selected))))
            {
                if (active == selected) Advance();
                FillLibrary();
            }
        }

        private void Import()
        {
            using (var file = new OpenFileDialog { Filter = "UTF-8 文本或 TSV|*.txt;*.tsv|所有文件|*.*",
                Title = "每行一个英文词，释义可用 Tab 分隔" })
            {
                if (file.ShowDialog(this) != DialogResult.OK) return;
                Try(() =>
                {
                    int added = store.Import(File.ReadLines(file.FileName, new UTF8Encoding(false, true)));
                    FillLibrary();
                    libraryStatus.Text = "已导入 " + added + " 个新词。重复词保留原记录。";
                });
            }
        }

        private bool Try(Action action)
        {
            try { action(); return true; }
            catch (Exception error) { NativeControls.ShowError(this, error); return false; }
        }
    }
}
