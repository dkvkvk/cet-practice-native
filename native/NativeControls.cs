using System;
using System.Drawing;
using System.Windows.Forms;

namespace CetPractice.Desktop
{
    internal static class NativeControls
    {
        internal static readonly Color Ink = Color.FromArgb(31, 43, 59);
        internal static readonly Color Muted = Color.FromArgb(78, 96, 114);
        internal static readonly Color Accent = Color.FromArgb(22, 91, 92);
        internal static readonly Color Background = Color.FromArgb(243, 247, 247);
        internal static readonly Color Border = Color.FromArgb(216, 225, 230);

        internal static Button Button(string text, bool primary = false)
        {
            Button button = new Button { Text = text, AutoSize = true, Padding = new Padding(9, 3, 9, 3),
                Margin = new Padding(0, 2, 7, 2), MinimumSize = new Size(0, 32), UseVisualStyleBackColor = !primary };
            if (primary)
            {
                button.BackColor = Accent;
                button.ForeColor = Color.White;
                button.FlatStyle = FlatStyle.Flat;
                button.FlatAppearance.BorderSize = 0;
            }
            return button;
        }

        internal static Label Label(string text, bool heading = false)
        {
            Label label = new Label { Text = text, AutoSize = true, ForeColor = heading ? Ink : Muted,
                Margin = new Padding(0, 7, 12, 7) };
            if (heading) label.Font = new Font("Segoe UI", 19, FontStyle.Bold);
            return label;
        }

        internal static FlowLayoutPanel Bar()
        {
            return new FlowLayoutPanel { AutoSize = true, Dock = DockStyle.Fill, WrapContents = true,
                FlowDirection = FlowDirection.LeftToRight, Padding = new Padding(0, 4, 0, 7), Margin = new Padding(0) };
        }

        internal static DataGridView Grid(string[] columns, int[] weights)
        {
            DataGridView grid = new DataGridView
            {
                Dock = DockStyle.Fill, ReadOnly = true, AllowUserToAddRows = false, AllowUserToDeleteRows = false,
                AllowUserToResizeRows = false, RowHeadersVisible = false, AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill,
                SelectionMode = DataGridViewSelectionMode.FullRowSelect, BackgroundColor = Color.White, BorderStyle = BorderStyle.FixedSingle,
                CellBorderStyle = DataGridViewCellBorderStyle.SingleHorizontal, GridColor = Border, EnableHeadersVisualStyles = false
            };
            grid.ColumnHeadersDefaultCellStyle.BackColor = Background;
            grid.ColumnHeadersDefaultCellStyle.ForeColor = Accent;
            grid.ColumnHeadersHeight = 36;
            grid.RowTemplate.Height = 34;
            grid.DefaultCellStyle.Padding = new Padding(5, 0, 5, 0);
            grid.DefaultCellStyle.SelectionBackColor = Color.FromArgb(213, 234, 233);
            grid.DefaultCellStyle.SelectionForeColor = Ink;
            for (int i = 0; i < columns.Length; i++)
                grid.Columns.Add(new DataGridViewTextBoxColumn { Name = "c" + i, HeaderText = columns[i],
                    FillWeight = weights[i], SortMode = DataGridViewColumnSortMode.NotSortable });
            return grid;
        }

        internal static RichTextBox Reader()
        {
            return new RichTextBox { Dock = DockStyle.Fill, ReadOnly = true, DetectUrls = false,
                BorderStyle = BorderStyle.FixedSingle, BackColor = Color.White, ForeColor = Ink,
                WordWrap = true, Font = new Font("Segoe UI", 11), ScrollBars = RichTextBoxScrollBars.Vertical };
        }

        internal static void ShowError(IWin32Window owner, Exception error)
        {
            MessageBox.Show(owner, error.Message, "英语研习室", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
