using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace CetPractice.Desktop
{
    internal static class MaterialText
    {
        internal static Dictionary<string, object> Pick(Dictionary<string, object> session, Dictionary<string, object> question)
        {
            var paper = Data.Map(Data.Map(session, "sections_by_paper"), Data.Text(question, "paper_key"));
            var section = Data.Map(paper ?? Data.Map(session, "sections"), Data.Text(question, "section"));
            if (section == null) return null;
            return Data.Map(section, Data.Text(question, "group_key")) ?? Data.Map(section, "main")
                ?? section.Values.OfType<Dictionary<string, object>>().FirstOrDefault();
        }

        internal static string Format(Dictionary<string, object> material, bool showReferences)
        {
            if (material == null) return "本题没有附加材料。";
            var content = Data.Map(material, "content");
            StringBuilder text = new StringBuilder();
            Append(text, Data.Text(content, "title"));
            Append(text, Data.Text(material, "directions"));
            Append(text, Data.Text(content, "prompt"));
            Append(text, Data.Text(content, "passage"));
            Append(text, Data.Text(content, "passage2"));
            foreach (object entry in Data.Items(content, "paragraphs"))
            {
                var paragraph = entry as Dictionary<string, object>;
                Append(text, paragraph == null ? entry as string : (Data.Text(paragraph, "label") + " " + Data.Text(paragraph, "text")).Trim());
            }
            List<Dictionary<string, object>> groups = Data.Rows(content, "groups").ToList();
            if (groups.Count > 0 && !showReferences) Append(text, "录音原文与译文在交卷后提供。");
            foreach (var group in groups)
            {
                Append(text, "第 " + Data.Text(group, "from") + "–" + Data.Text(group, "to") + " 题");
                if (!showReferences) continue;
                foreach (var line in Data.Rows(group, "lines"))
                {
                    string speaker = Data.Text(line, "speaker");
                    Append(text, (speaker.Length == 0 ? "" : speaker + " · ") + Data.Text(line, "en"));
                    Append(text, Data.Text(line, "cn"));
                }
            }
            var words = Data.Rows(content, "word_bank").ToArray();
            if (words.Length > 0)
            {
                Append(text, "词库");
                foreach (var word in words) Append(text, Data.Text(word, "key") + " · " + Data.Text(word, "text"));
            }
            if (showReferences)
            {
                var translation = Data.Map(material, "translation");
                Reference(text, "参考译文", Data.Fallback(Data.Text(content, "reference_translation"), Data.Text(translation, "passage_translation")));
                Reference(text, "参考范文", Data.Text(content, "model_essay"));
                Reference(text, "范文译文", Data.Text(content, "model_essay_cn"));
                foreach (string line in Data.Items(content, "reference_paragraphs").OfType<string>()) Append(text, line);
            }
            return text.Length == 0 ? "本题没有附加文字材料。" : Regex.Replace(text.ToString().TrimEnd(), @"__\((\d+)\)__", "〔$1〕");
        }

        internal static string Image(Backend backend, Dictionary<string, object> material)
        {
            object image = Data.Items(Data.Map(material, "content"), "images").FirstOrDefault();
            if (image == null) return null;
            string value = image as string ?? Data.Fallback(Data.Text(image as Dictionary<string, object>, "src"), Data.Text(image as Dictionary<string, object>, "path"));
            return value.TrimStart('/').StartsWith("kaoyan-assets/", StringComparison.Ordinal) ? backend.ImagePath(value) : null;
        }

        internal static string Stem(Dictionary<string, object> question)
        {
            return Data.Fallback(Data.Text(question, "stem"), Data.Text(question, "section") == "listening"
                ? "请播放对应试卷的听力，选择本题答案。" : "请查看左侧材料后作答。");
        }

        internal static List<KeyValuePair<string, string>> Options(Dictionary<string, object> question, Dictionary<string, object> material)
        {
            var options = Data.Rows(question, "options").Select(o => new KeyValuePair<string, string>(Data.Text(o, "key"), Data.Text(o, "text"))).ToList();
            if (options.Count > 0) return options;
            var content = Data.Map(material, "content");
            if (Data.Text(question, "qtype") == "blank")
                return Data.Rows(content, "word_bank").Select(o => new KeyValuePair<string, string>(Data.Text(o, "key"), Data.Text(o, "text"))).ToList();
            if (Data.Text(question, "qtype") == "match")
                return Data.Rows(content, "paragraphs").Select(p => new KeyValuePair<string, string>(Data.Text(p, "label").Trim('[', ']'), "对应段落")).ToList();
            return options;
        }

        internal static string Details(Dictionary<string, object> question, Dictionary<string, object> material)
        {
            StringBuilder text = new StringBuilder();
            Append(text, Stem(question));
            foreach (var option in Options(question, material)) Append(text, option.Key + " · " + option.Value);
            Reference(text, "参考答案", Data.Text(question, "answer"));
            Reference(text, "解析", Data.Text(question, "analysis_text"));
            if (material != null) Reference(text, "材料", Format(material, true));
            return text.ToString();
        }

        private static void Append(StringBuilder output, string text)
        {
            if (!String.IsNullOrWhiteSpace(text)) output.AppendLine(text.Trim()).AppendLine();
        }

        private static void Reference(StringBuilder output, string label, string text)
        {
            if (!String.IsNullOrWhiteSpace(text)) Append(output, label + "\n" + text);
        }
    }
}
