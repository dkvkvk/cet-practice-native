"""File formats shared with the Web study tools."""
import json
import re
from urllib.parse import urlsplit

from vocab_dicts import normalize_tags, TEXT_EDGES
from vocab_practice import cloze_sentence


def plain(value):
    return re.sub(r"[\t\r\n]+", " ", str(value if value is not None else "")).strip()


def markdown(value):
    text = plain(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\`*_{}\[\]()#+!|~])", r"\\\1", text)


def word_fields(row, paper_key):
    contexts = row.get("contexts", [])
    source = next((entry for entry in contexts if entry["paper_key"] == paper_key), contexts[0] if contexts else {})
    phones = " ".join(f"{label} /{row[key]}/" for label, key in (("US", "usphone"), ("UK", "ukphone")) if row.get(key))
    tags = "verba-folio mastered" if row.get("cleared") else "verba-folio mistakes" if row.get("wrong_count") else "verba-folio"
    tags = " ".join([tags, *("".join("_" if char in TEXT_EDGES else char for char in tag) for tag in normalize_tags(row.get("tags")))])
    return (row["term"], phones, row.get("meaning"), cloze_sentence(source["sentence"], row["term"]) if source else "",
            source.get("title") or source.get("paper_key"), tags)


def word_export(rows, format_name, paper_key=""):
    if format_name == "tsv":
        header = ("Word", "Phonetic", "Meaning", "ClozeSentence", "SourcePaper", "Tags")
        return "\n".join("\t".join(map(plain, fields)) for fields in [header, *(word_fields(row, paper_key) for row in rows)]) + "\n"
    sections = []
    for row in rows:
        word, phones, meaning, sentence, source, _ = map(markdown, word_fields(row, paper_key))
        wrong_count = row.get("wrong_count", 0)
        status = f"错 {wrong_count} 次" + (" · 已攻克" if row.get("cleared") else "") if wrong_count else ""
        tags = "、".join(map(markdown, normalize_tags(row.get("tags"))))
        sections.append("\n\n".join(filter(None, ("## " + word, phones, meaning,
            "> " + sentence if sentence else "", "来源：" + source if source else "", "标签：" + tags if tags else "", status))))
    return "# 素笺研习 · 词汇速记单\n\n" + "\n\n".join(sections) + "\n"


def mistake_export(rows):
    sections = []
    for row in rows:
        options = (option if isinstance(option, str) else f"{option.get('key', '')}. {option.get('text', '')}"
                   for option in row.get("options") or [] if isinstance(option, (str, dict)))
        sections.append("\n\n".join(filter(None, (
            f"## {markdown(row.get('paper_title') or row['paper_key'])} · 第 {row['q_no']} 题",
            markdown(row.get("stem")), *("- " + markdown(option) for option in options),
            "答案：" + markdown(row["answer"]) if row.get("answer") else "",
            markdown(row.get("explanation") or row.get("analysis_text")),
        ))))
    return "# 素笺研习 · 错题整理稿\n\n" + "\n\n".join(sections) + "\n"


def read_json_document(path, max_bytes):
    try:
        with path.open("rb") as stream:
            raw = stream.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ValueError(f"文件超过 {max_bytes // (1024 * 1024)} MiB。")
        def reject_constant(_):
            raise ValueError("JSON 含无效的数字。")
        return json.loads(raw.decode("utf-8-sig"), parse_constant=reject_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("文件不是有效的 UTF-8 JSON。") from error


RUBRICS = {
    "writing": ("切题并完成题目要求", "结构清晰，段落有衔接", "表达准确，用词自然", "已检查拼写与语法"),
    "translation": ("关键信息齐全", "句间逻辑和语气准确", "译文自然流畅", "已检查遗漏和歧义"),
}


def task_rubric(task):
    return task.get("rubric") or RUBRICS[task["type"]]


def word_counts(value):
    words = re.findall(r"[A-Za-z0-9]+(?:['’‐-][A-Za-z0-9]+)*", value)
    return {"words": len(words), "characters": len(re.sub(
        r"[\x09-\x0d \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]", "", value))}


def composition_export(paper, task, record):
    def literal(value):
        return "\n".join("> " + markdown(line) for line in re.split(r"\r?\n", (value or "").strip()))
    title = "翻译" if task["type"] == "translation" else "写作"
    checks = "\n".join(f"- [{'x' if index in record['rubric_checks'] else ' '}] {markdown(item)}"
                       for index, item in enumerate(task_rubric(task)))
    return "\n\n".join(filter(None, (
        f"# 素笺研习 · {title}习作", f"{markdown(paper['title'])} · 第 {task['q_no']} 题",
        "## 题目\n\n" + literal(task["prompt"]), "## 我的作答\n\n" + literal(record["draft"]),
        "## 自查\n\n" + checks,
        "## 参考范文 / 译文\n\n" + literal(task["reference"]) if task.get("reference") else "",
        "## AI 精批\n\n" + literal(record["ai_feedback"]) if record.get("ai_feedback") else "",
    ))) + "\n"


def normalize_paper(raw):
    def fail(field, rule):
        raise ValueError(f"{field}：{rule}")

    def string(value, field, limit, optional=False):
        if optional and value in (None, ""):
            return ""
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
            fail(field, f"请输入不超过 {limit} 字符的文本。")
        return value.strip()

    if not isinstance(raw, dict):
        fail("试卷", "应为 JSON 对象。")
    raw_id = raw.get("id", raw.get("paper_key"))
    if not isinstance(raw_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", raw_id):
        fail("id", "使用 1–64 位英文字母、数字、下划线或连字符。")
    paper_id = raw_id.lower()
    title = string(raw.get("title"), "title", 160)
    level = raw.get("level", raw.get("exam"))
    if level not in ("cet4", "cet6", "kaoyan"):
        fail("level", "请选择 cet4、cet6 或 kaoyan。")
    parts = raw.get("passages", [raw["passage"]] if "passage" in raw else [])
    if not isinstance(parts, list) or len(parts) > 50:
        fail("passages", "应为最多 50 篇的列表。")
    passages = []
    for index, part in enumerate(parts):
        field = f"passages[{index}]"
        if isinstance(part, str):
            passages.append({"title": "", "text": string(part, field, 40000)})
        elif isinstance(part, dict):
            passages.append({"title": string(part.get("title"), field + ".title", 160, True),
                             "text": string(part.get("text"), field + ".text", 40000)})
        else:
            fail(field, "应为字符串或篇目对象。")
    audio_url = string(raw.get("audio_url"), "audio_url", 2048, True)
    if audio_url:
        try:
            url = urlsplit(audio_url)
            valid = bool(re.match(r"^https://[^\s/]+", audio_url, re.I) and url.hostname and url.username is None and url.password is None)
        except ValueError:
            valid = False
        if not valid:
            fail("audio_url", "请输入不含账号密码的 HTTPS 链接。")
    transcript = string(raw.get("transcript"), "transcript", 40000, True)
    key = "custom-" + paper_id
    rows, task_rows = raw.get("questions", []), raw.get("tasks", [])
    if not isinstance(rows, list) or len(rows) > 200:
        fail("questions", "请输入最多 200 道单选题。")
    if not isinstance(task_rows, list) or len(task_rows) > 50:
        fail("tasks", "请输入最多 50 道主观题。")
    if not rows and not task_rows:
        fail("questions", "请至少提供一道题目。")
    numbers, questions = set(), []
    for index, row in enumerate(rows):
        field = f"questions[{index}]"
        if not isinstance(row, dict):
            fail(field, "应为题目对象。")
        number = row.get("q_no", index + 1)
        if type(number) is not int or not 1 <= number <= 9999 or number in numbers:
            fail(field + ".q_no", "请输入不重复的 1–9999 整数。")
        numbers.add(number)
        options = row.get("options")
        if not isinstance(options, list) or not 2 <= len(options) <= 8:
            fail(field + ".options", "请输入 2–8 项选项。")
        choices = []
        for i, choice in enumerate(options):
            letter = chr(65 + i)
            if isinstance(choice, str):
                choice = re.sub(r"^" + letter + r"[.)、]\s*", "", choice.strip())
            choices.append(letter + ". " + string(choice, f"{field}.options[{i}]", 3000))
        answer = row.get("answer")
        if not any(choice[0] == answer for choice in choices):
            fail(field + ".answer", "请输入对应的大写选项字母。")
        questions.append({"uid": f"{key}:{number}", "q_no": number, "stem": string(row.get("stem"), field + ".stem", 8000),
                          "options": choices, "answer": answer, "explanation": string(row.get("explanation"), field + ".explanation", 8000, True)})
    def bounded_integer(value, upper):
        return type(value) in (int, float) and 1 <= value <= upper and int(value) == value

    tasks = []
    uids = {row["uid"] for row in questions}
    for index, row in enumerate(task_rows):
        field = f"tasks[{index}]"
        if not isinstance(row, dict):
            fail(field, "应为题目对象。")
        number, kind = row.get("q_no"), row.get("type")
        if not bounded_integer(number, 9999) or number in numbers:
            fail(field + ".q_no", "请输入不重复的 1–9999 整数。")
        number = int(number)
        numbers.add(number)
        if kind not in ("writing", "translation"):
            fail(field + ".type", "请选择 writing 或 translation。")
        uid = row.get("uid", f"{key}:{number}")
        if not isinstance(uid, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}", uid) or uid in uids:
            fail(field + ".uid", "请输入不重复的题目标识。")
        uids.add(uid)
        task = {"uid": uid, "q_no": number, "type": kind, "prompt": string(row.get("prompt"), field + ".prompt", 8000)}
        for name, upper in (("min_words", 5000), ("max_words", 5000), ("time_limit_minutes", 180)):
            if name not in row:
                continue
            value = row[name]
            if not bounded_integer(value, upper):
                fail(field + "." + name, f"请输入 1–{upper} 整数。")
            task[name] = int(value)
        if task.get("min_words", 0) > task.get("max_words", 5000):
            fail(field + ".max_words", "不得小于最少词数。")
        if "reference" in row:
            task["reference"] = string(row["reference"], field + ".reference", 16000, row["reference"] is not None)
        if "rubric" in row:
            if not isinstance(row["rubric"], list) or len(row["rubric"]) > 20:
                fail(field + ".rubric", "请输入最多 20 项评分要点。")
            task["rubric"] = [string(item, f"{field}.rubric[{i}]", 300) for i, item in enumerate(row["rubric"])]
        tasks.append(task)
    return {"id": paper_id, "paper_key": key, "exam": level, "level": level, "title": title, "section": "reading",
            "passages": passages, "passage": "\n\n".join("\n".join(filter(None, (part["title"], part["text"]))) for part in passages),
            "questions": questions, **({"tasks": tasks} if tasks else {}), "audio_url": audio_url, "transcript": transcript, "custom": True}


def parse_paper_text(text, meta):
    if not isinstance(text, str):
        raise ValueError("请粘贴试卷文本。")
    questions, passage, transcript = [], [], []
    section, row, field = passage, None, None
    for raw in re.split(r"\r\n?|\n", text.removeprefix("\ufeff")):
        line = raw.strip()
        heading = re.fullmatch(r"(阅读短文|短文|Passage|Reading|听力原文|Listening Transcript|Transcript|题目|Questions)(?:\s*[:：]\s*(.*))?", line, re.I)
        question = re.fullmatch(r"(?:\(([0-9]+)\)|([0-9]+)[.)])\s*(.+)", line)
        option = re.fullmatch(r"([A-H])[.)、]\s*(.*)", line, re.I)
        answer = re.fullmatch(r"(?:答案|Answer)\s*[:：]\s*([A-H])\s*[.。]?", line, re.I)
        explanation = re.fullmatch(r"(?:解析|Explanation)\s*[:：]\s*(.*)", line, re.I)
        if heading:
            name, content = heading.group(1).lower(), heading.group(2)
            section = transcript if name in ("听力原文", "listening transcript", "transcript") else None if name in ("题目", "questions") else passage
            if content and section is not None:
                section.append(content)
            row = None
        elif question:
            row = {"q_no": int(question.group(1) or question.group(2)), "stem": question.group(3), "options": [], "explanation": ""}
            questions.append(row)
            field = "stem"
        elif row is not None and option:
            if option.group(1).upper() != chr(65 + len(row["options"])):
                raise ValueError(f"第 {row['q_no']} 题的选项须按 A、B、C… 顺序排列。")
            row["options"].append(option.group(2))
            field = "option"
        elif row is not None and answer:
            row["answer"], field = answer.group(1).upper(), None
        elif row is not None and re.match(r"(?:答案|Answer)\s*[:：]", line, re.I):
            raise ValueError(f"第 {row['q_no']} 题的答案须为一个选项字母。")
        elif row is not None and explanation:
            row["explanation"], field = explanation.group(1), "explanation"
        elif row is None and section is not None:
            section.append(line)
        elif row is not None and line and field == "option":
            row["options"][-1] += " " + line
        elif row is not None and line and field:
            row[field] = "\n".join(filter(None, (row[field], line)))
    passage_text = "\n".join(passage).strip()
    return normalize_paper({**meta, "passages": [passage_text] if passage_text else [],
                            "transcript": "\n".join(transcript).strip(), "questions": questions})


REPORT_LABELS = {"words": "词汇练习量", "reviews": "复习次数", "goal_days": "目标达标天数",
                 "focus_minutes": "专注分钟数", "resolved_questions": "错题攻克数", "compositions": "写译完成篇数"}


def report_change(delta):
    return f"↑ +{delta}" if delta > 0 else f"↓ {delta}" if delta < 0 else "持平"


def period_report_markdown(report, title=None):
    current, previous, delta = (report[key] for key in ("current", "previous", "delta"))
    title = title if title is not None else "本周复盘" if report["days"] == 7 else "本月复盘"
    lines = [f"# 素笺研习 · {markdown(title)}", "",
             f"本期 {markdown(current['start'])} 至 {markdown(current['end'])}",
             f"上期 {markdown(previous['start'])} 至 {markdown(previous['end'])}", "",
             "| 指标 | 本期 | 上期 | 环比 |", "| --- | ---: | ---: | --- |"]
    lines.extend(f"| {label} | {current[key]} | {previous[key]} | {report_change(delta[key])} |" for key, label in REPORT_LABELS.items())
    lines.extend(("", "## 本期易错字母", ""))
    lines.extend(f"- {markdown(letter)} · {count} 次 · {report_change(change)}"
                 for (letter, count), (_, change) in zip(current["top_letters"], delta["top_letters"]))
    if not current["top_letters"]:
        lines.append("暂无记录。")
    return "\n".join(lines) + "\n"
