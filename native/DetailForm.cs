using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;

namespace CetPractice.Desktop
{
    internal sealed class DetailForm : Form
    {
        internal DetailForm(Backend backend, Dictionary<string, object> question)
        {
            Text = "题目与解析 · " + Data.Paper(question);
            StartPosition = FormStartPosition.CenterParent;
            ClientSize = new Size(720, 600);
            MinimumSize = new Size(520, 420);
            Font = new Font("Segoe UI", 10);
            var materials = Data.Rows(question, "materials").ToList();
            var material = materials.FirstOrDefault(row => Data.Text(row, "group_key") == Data.Text(question, "group_key"))
                ?? materials.FirstOrDefault();
            TableLayoutPanel layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(12), ColumnCount = 1, RowCount = 4 };
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 80));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.Controls.Add(NativeControls.Label(Data.Section(question) + " · 第 " + Data.Int(question, "q_no") + " 题", true), 0, 0);
            RichTextBox reader = NativeControls.Reader();
            reader.Text = MaterialText.Details(question, material);
            layout.Controls.Add(reader, 0, 1);
            TextBox note = new TextBox { Dock = DockStyle.Fill, Multiline = true, MaxLength = 10000, ScrollBars = ScrollBars.Vertical,
                AccessibleName = "个人笔记", Text = Data.Text(question, "note") };
            layout.Controls.Add(note, 0, 2);
            FlowLayoutPanel bar = NativeControls.Bar();
            Button save = NativeControls.Button("保存笔记", true);
            bool favorite = Data.Bool(question, "favorite");
            Button star = NativeControls.Button(favorite ? "取消收藏" : "收藏题目");
            Button done = NativeControls.Button("关闭");
            string uid = Uri.EscapeDataString(Data.Text(question, "uid"));
            save.Click += async (_, e) =>
            {
                save.Enabled = false;
                try
                {
                    await backend.Send("PUT", "/api/notes/" + uid, new { text = note.Text });
                    if (!IsDisposed) save.Text = "笔记已保存";
                }
                catch (Exception ex) { if (!IsDisposed) NativeControls.ShowError(this, ex); }
                finally { if (!IsDisposed) save.Enabled = true; }
            };
            note.TextChanged += (_, e) => save.Text = "保存笔记";
            star.Click += async (_, e) =>
            {
                star.Enabled = false;
                try
                {
                    await backend.Send(favorite ? "DELETE" : "POST", "/api/favorites/" + uid);
                    favorite = !favorite;
                    if (!IsDisposed) star.Text = favorite ? "取消收藏" : "收藏题目";
                }
                catch (Exception ex) { if (!IsDisposed) NativeControls.ShowError(this, ex); }
                finally { if (!IsDisposed) star.Enabled = true; }
            };
            done.Click += (_, e) => Close();
            bar.Controls.AddRange(new Control[] { NativeControls.Label("个人笔记"), save, star, done });
            layout.Controls.Add(bar, 0, 3);
            Controls.Add(layout);
        }
    }
}
