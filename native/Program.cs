using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace CetPractice.Desktop
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            string profile = Environment.GetEnvironmentVariable("CET_PRACTICE_USER_DIR");
            if (String.IsNullOrWhiteSpace(profile))
                profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CET-Practice-Desktop");
            profile = Path.GetFullPath(profile);
            Directory.CreateDirectory(profile);
            string name;
            using (SHA256 hash = SHA256.Create())
                name = @"Local\CET-Practice-Desktop-" + Convert.ToBase64String(hash.ComputeHash(Encoding.UTF8.GetBytes(profile.ToUpperInvariant()))).Replace('/', '_');
            bool firstInstance;
            using (Mutex mutex = new Mutex(true, name, out firstInstance))
            {
                if (!firstInstance)
                {
                    MessageBox.Show("英语研习室已打开。请切换到现有窗口。", "英语研习室", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }
                try
                {
                    using (Backend backend = new Backend(AppDomain.CurrentDomain.BaseDirectory, profile))
                    using (MainForm window = new MainForm(backend))
                    using (var icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath))
                    {
                        window.Icon = icon;
                        Application.Run(window);
                    }
                }
                finally { mutex.ReleaseMutex(); }
            }
        }
    }
}
