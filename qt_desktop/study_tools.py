"""File formats shared with the Web study tools."""
import json
import re
from urllib.parse import urlsplit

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
        sections.append("\n\n".join(filter(None, ("## " + word, phones, meaning,
            "> " + sentence if sentence else "", "来源：" + source if source else "", status))))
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
    rows = raw.get("questions")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 200:
        fail("questions", "请输入 1–200 道单选题。")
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
            text = string(choice, f"{field}.options[{i}]", 3000)
            choices.append(letter + ". " + re.sub(r"^" + letter + r"[.)、]\s*", "", text))
        answer = row.get("answer")
        if not any(choice[0] == answer for choice in choices):
            fail(field + ".answer", "请输入对应的大写选项字母。")
        questions.append({"uid": f"{key}:{number}", "q_no": number, "stem": string(row.get("stem"), field + ".stem", 8000),
                          "options": choices, "answer": answer, "explanation": string(row.get("explanation"), field + ".explanation", 8000, True)})
    return {"id": paper_id, "paper_key": key, "exam": level, "level": level, "title": title, "section": "reading",
            "passages": passages, "passage": "\n\n".join("\n".join(filter(None, (part["title"], part["text"]))) for part in passages),
            "questions": questions, "audio_url": audio_url, "transcript": transcript, "custom": True}
