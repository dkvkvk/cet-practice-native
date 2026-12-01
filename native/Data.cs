using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.RegularExpressions;

namespace CetPractice.Desktop
{
    internal static class Data
    {
        internal static object Value(IDictionary<string, object> row, string key)
        {
            object value;
            return row != null && row.TryGetValue(key, out value) ? value : null;
        }

        internal static Dictionary<string, object> Map(IDictionary<string, object> row, string key)
        {
            return Value(row, key) as Dictionary<string, object>;
        }

        internal static IEnumerable<object> Items(IDictionary<string, object> row, string key)
        {
            IEnumerable items = Value(row, key) as IList;
            return items == null ? Enumerable.Empty<object>() : items.Cast<object>();
        }

        internal static IEnumerable<Dictionary<string, object>> Rows(IDictionary<string, object> row, string key)
        {
            return Items(row, key).OfType<Dictionary<string, object>>();
        }

        internal static string Text(IDictionary<string, object> row, string key)
        {
            return Convert.ToString(Value(row, key), CultureInfo.InvariantCulture) ?? String.Empty;
        }

        internal static int Int(IDictionary<string, object> row, string key)
        {
            return Convert.ToInt32(Value(row, key), CultureInfo.InvariantCulture);
        }

        internal static long Long(IDictionary<string, object> row, string key)
        {
            return Convert.ToInt64(Value(row, key), CultureInfo.InvariantCulture);
        }

        internal static double Number(IDictionary<string, object> row, string key)
        {
            return Convert.ToDouble(Value(row, key), CultureInfo.InvariantCulture);
        }

        internal static bool Bool(IDictionary<string, object> row, string key)
        {
            return Value(row, key) is bool && (bool)Value(row, key);
        }

        internal static string Exam(IDictionary<string, object> row)
        {
            string exam = Text(row, "exam_type");
            if (exam.Length > 0) return exam;
            string key = Text(row, "paper_key");
            if (key.StartsWith("cet4-", StringComparison.Ordinal)) return "cet4";
            return key.Contains("-kaoyan-") ? "kaoyan" : "cet6";
        }

        internal static string Paper(IDictionary<string, object> row)
        {
            return Paper(Text(row, "paper_key"));
        }

        internal static string Paper(string key)
        {
            Match kaoyan = Regex.Match(key, @"^(\d{4})-kaoyan-(1|2|historical)$");
            if (kaoyan.Success)
            {
                string type = kaoyan.Groups[2].Value;
                return kaoyan.Groups[1].Value + " 年考研英语（" + (type == "1" ? "一" : type == "2" ? "二" : "统考") + "）";
            }
            Match cet = Regex.Match(key, @"^(?:cet4-)?(\d{4})-(\d{1,2})-(\d+)$");
            return cet.Success ? String.Format("{0} 年 {1} 月 · 第 {2} 套", cet.Groups[1], cet.Groups[2], cet.Groups[3]) : key;
        }

        internal static string Section(IDictionary<string, object> row)
        {
            string label = Text(row, "section_cn");
            return label.Length == 0 ? Text(row, "section") : label;
        }

        internal static string WrongCategory(IDictionary<string, object> row)
        {
            string section = Text(row, "section");
            switch (section)
            {
                case "cloze": case "matching": case "reading1": case "reading2":
                    return Exam(row) == "kaoyan" ? section : "reading";
                default: return section;
            }
        }

        internal static string OneLine(string text) { return Regex.Replace(text, @"\s+", " ").Trim(); }

        internal static string Fallback(string value, string fallback)
        {
            return String.IsNullOrWhiteSpace(value) ? fallback : value;
        }
    }
}
