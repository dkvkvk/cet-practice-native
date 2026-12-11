"""Convert the v1.5.0 SQLite release into a static Pages catalog."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
from urllib.request import Request, urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
EXAMS = {"cet4": "四级", "cet6": "六级", "kaoyan": "考研英语"}
SECTIONS = {"listening": "听力", "cloze": "选词填空 / 完形", "matching": "匹配", "reading1": "阅读",
            "reading2": "阅读", "writing": "写作", "translation": "翻译"}
CET_ORDER = ("writing", "listening", "cloze", "matching", "reading1", "reading2", "translation")
KAOYAN_ORDER = ("cloze", "reading1", "reading2", "matching", "translation", "writing")


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def image_paths(content, images):
    names = []
    for item in content.get("source_images") or []:
        download = item.get("download") if isinstance(item, dict) else None
        if download and download.get("file"):
            names.append(PurePosixPath(download["file"].replace("\\", "/")).name)
    for item in [content.get("source_image"), *(content.get("images") or [])]:
        source = (item.get("src") or item.get("path")) if isinstance(item, dict) else item
        if isinstance(source, str):
            names.append(PurePosixPath(source).name)
    return [f"./content/images/{name}" for name in dict.fromkeys(names) if name in images]


def material_text(content, with_word_bank=True):
    parts = [content.get("title"), content.get("passage"), content.get("passage2")]
    parts.extend(f"{item.get('label', '')} {item.get('text', '')}".strip() if isinstance(item, dict) else item
                 for item in content.get("paragraphs") or [])
    if with_word_bank:
        parts.extend(f"{item['key']}. {item.get('text', '')}" for item in content.get("word_bank") or [])
    for slot in content.get("given_chain") or content.get("chain_structure") or []:
        if isinstance(slot, dict):
            parts.append(str(slot.get("given") or f"〔{slot.get('question')}〕"))
        else:
            parts.append(f"〔{slot}〕" if isinstance(slot, int) else str(slot))
    return "\n\n".join(dict.fromkeys(part for part in parts if isinstance(part, str) and part.strip()))


def section_id(exam, section, group):
    return f"{section}-{group}" if exam == "kaoyan" and section.startswith("reading") and group else section


def section_title(exam, section, group=""):
    if section == "cloze":
        return "完形填空" if exam == "kaoyan" else "选词填空"
    if section == "matching":
        return "阅读新题型" if exam == "kaoyan" else "长篇匹配"
    if section.startswith("reading"):
        number = group.rsplit("_", 1)[-1] if exam == "kaoyan" and group else section[-1]
        return f"仔细阅读 {number}"
    return SECTIONS.get(section, section)


def utf16_length(text):
    return len(text.encode("utf-16-le")) // 2


def convert(row, questions, materials, image_names, tracks, shared_audio):
    key, exam, year, month, number = (row[field] for field in ("paper_key", "exam_type", "year", "month", "set_no"))
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", key) or exam not in EXAMS:
        raise ValueError(f"Unexpected paper identifier: {key}")
    title = (f"{year} 年考研英语{'一' if number == 1 else '二'}" if exam == "kaoyan"
             else f"{year} 年 {month} 月{EXAMS[exam]} · 第 {number} 套")
    listening_file = row["audio_path"]
    if not listening_file:
        shared = json.loads(row["shared_sources_json"] or "{}").get("listening") or {}
        slug = shared.get("source_slug")
        if slug:
            listening_file = shared_audio.get((exam, slug))
    if listening_file and listening_file not in tracks:
        raise ValueError(f"Missing recording for {key}: {listening_file}")
    paper = {"paper_key": key, "exam": exam, "title": title, "section": "full",
             "listening_file": listening_file or "", "questions": [], "tasks": [], "passage": "", "images": []}
    sections = {}
    passages = defaultdict(list)
    transcripts = []
    for section, group, directions, content in materials:
        if section == "listening":
            transcripts.extend(line["en"] for item in content.get("groups", []) for line in item.get("lines", [])
                               if line.get("en"))
        elif section not in ("writing", "translation"):
            text = "\n\n".join(part for part in (directions, material_text(content)) if part)
            if text:
                if paper["passage"]:
                    paper["passage"] += "\n\n"
                paper["passage"] += f"{SECTIONS.get(section, section)}\n\n"
                start = utf16_length(paper["passage"])
                paper["passage"] += text
                figures = image_paths(content, image_names)
                passage = [start, start + utf16_length(text), figures]
                if section == "cloze" and content.get("word_bank"):
                    display = "\n\n".join(part for part in (directions, material_text(content, False)) if part)
                    if text.startswith(display + "\n\n"):
                        passage.append(start + utf16_length(display))
                passages[section_id(exam, section, group)].append(passage)
            else:
                figures = image_paths(content, image_names)
                if figures:
                    offset = utf16_length(paper["passage"])
                    passages[section_id(exam, section, group)].append([offset, offset, figures])
            paper["images"].extend(figures)
    paper["transcript"] = "\n".join(transcripts)
    for q in questions:
        section = q["section"]
        groups = [material for material in materials if material[0] == section]
        _, _, directions, content = next((item for item in groups if item[1] == q["group_key"]),
                                         groups[0] if len(groups) == 1 else (section, "", "", {}))
        group = q["group_key"]
        part = section_id(exam, section, group)
        label = section_title(exam, section, group)
        sections.setdefault(part, {"id": part, "type": section, "title": label, "passages": passages[part]})
        identity = {"uid": q["uid"], "q_no": q["q_no"], "section_id": part}
        if q["qtype"] in ("essay", "translation"):
            task_prompt = q["stem"] or content.get("prompt") or directions or material_text(content)
            if not task_prompt:
                task_prompt = SECTIONS[section]
            paper["tasks"].append({**identity, "type": section, "prompt": task_prompt,
                                   "reference": q["answer"] or content.get("model_essay")
                                   or content.get("reference_translation") or q["analysis_text"] or "",
                                   "images": image_paths(content, image_names)})
            continue
        options = json.loads(q["options_json"] or "[]")
        if not options:
            options = content.get("word_bank") or content.get("shared_options") or [
                {"key": p.get("label", "").strip("[]"), "text": "对应段落"}
                for p in content.get("paragraphs", []) if isinstance(p, dict) and p.get("label")]
        labels = [f"{o['key']}. {o.get('text') or ''}" for o in options
                  if isinstance(o, dict) and re.fullmatch("[A-Z]", str(o.get("key", "")))]
        if not labels or not any(label[0] == q["answer"] for label in labels):
            raise ValueError(f"Missing usable options for {q['uid']}")
        paper["questions"].append({**identity, "section": section, "section_title": label, "qtype": q["qtype"],
                                   "stem": q["stem"] or ("请听录音后作答。" if section == "listening" else "请阅读材料后作答。"),
                                   "options": labels, "answer": q["answer"], "explanation": q["analysis_text"] or ""})
    order = KAOYAN_ORDER if exam == "kaoyan" else CET_ORDER
    paper["sections"] = sorted(sections.values(), key=lambda item: (
        order.index(item["type"]) if item["type"] in order else len(order), item["id"]))
    return paper


def build(archive, output, upstream):
    (output / "papers").mkdir(parents=True, exist_ok=True)
    (output / "images").mkdir(exist_ok=True)
    tracks = json.loads((ROOT / "native/ListeningCatalog.json").read_text(encoding="utf-8-sig"))
    image_names = set()
    prefix = "CET-Practice/_internal/" if upstream else ""
    with ZipFile(archive, **({"metadata_encoding": "gbk"} if upstream else {})) as source:
        for entry in source.infolist():
            image_prefix = prefix + ("frontend/dist/" if upstream else "") + "kaoyan-assets/"
            if not entry.is_dir() and entry.filename.startswith(image_prefix):
                name = entry.filename[len(image_prefix):]
                if not re.fullmatch(r"[\w.-]+\.(?:png|jpe?g|gif|webp)", name, re.ASCII | re.IGNORECASE):
                    raise ValueError(f"Unexpected image path: {entry.filename}")
                with source.open(entry) as data, (output / "images" / name).open("wb") as dest:
                    shutil.copyfileobj(data, dest)
                image_names.add(name)
        with sqlite3.connect(":memory:") as db:
            db.deserialize(source.read(prefix + "seed/cet6.db"))
            db.row_factory = sqlite3.Row
            papers = db.execute("SELECT * FROM papers ORDER BY year DESC, month DESC, set_no").fetchall()
            shared = {(row["exam_type"], re.sub(r"^cet4-", "", row["paper_key"])): row["audio_path"] for row in papers}
            questions = defaultdict(list)
            for row in db.execute("SELECT * FROM questions ORDER BY section_order, q_index, id"):
                questions[row["paper_id"]].append(row)
            materials = defaultdict(list)
            query = "SELECT paper_id,section,group_key,directions,content_json FROM section_materials ORDER BY section,group_key"
            for paper_id, section, group, directions, raw in db.execute(query):
                materials[paper_id].append((section, group, directions, json.loads(raw or "{}")))
            index = []
            for row in papers:
                paper = convert(row, questions[row["id"]], materials[row["id"]], image_names, tracks, shared)
                if not (paper["questions"] or paper["tasks"]):
                    raise ValueError(f"Empty paper: {paper['paper_key']}")
                write_json(output / "papers" / (paper["paper_key"] + ".json"), paper)
                index.append({key: paper[key] for key in ("paper_key", "title", "exam")} |
                             {"count": len(paper["questions"]) + len(paper["tasks"])})
    if {row["exam"] for row in index} != set(EXAMS) or not image_names:
        raise ValueError("The bank must include all three exams and their images")
    write_json(output / "papers-index.json", index)
    print(f"Built {len(index)} papers, {sum(row['count'] for row in index)} questions and {len(image_names)} images")


def build_dicts(web):
    catalog = json.loads((web / "dicts-catalog.json").read_text(encoding="utf-8"))
    output = web / "content/dicts"
    output.mkdir(parents=True, exist_ok=True)
    max_bytes = 12 * 1024 * 1024

    def download(book):
        match = re.fullmatch(
            r"https://raw\.githubusercontent\.com/RealKai42/qwerty-learner/([a-f0-9]{40})/public/dicts/([\w-]+\.json)",
            book["url"], re.ASCII,
        )
        if not match or match[2] != book["id"] + ".json":
            raise ValueError(f"Unexpected dictionary source: {book['id']}")
        mirror = f"https://cdn.jsdelivr.net/gh/RealKai42/qwerty-learner@{match[1]}/public/dicts/{match[2]}"
        for url in (book["url"], mirror):
            try:
                with urlopen(Request(url, headers={"User-Agent": "VerbaFolio-Pages"}), timeout=30) as response:
                    raw = response.read(max_bytes + 1)
                rows = json.loads(raw.decode("utf-8-sig"))
                if len(raw) > max_bytes or not isinstance(rows, list) or len(rows) != book["length"]:
                    raise ValueError("Unexpected dictionary size or entry count")
                (output / match[2]).write_bytes(raw)
                return
            except (OSError, ValueError) as error:
                print(f"{book['id']} at {url}: {error}", flush=True)
        raise ValueError(f"Dictionary unavailable: {book['id']}")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(download, catalog))
    print(f"Built {len(catalog)} dictionaries")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--web", type=Path, default=ROOT / "web")
    parser.add_argument("--same-origin-audio", action="store_true")
    parser.add_argument("--include-dicts", action="store_true")
    parser.add_argument("--upstream-app-zip", action="store_true", help="Test using an original Windows app archive")
    args = parser.parse_args()
    build(args.archive, args.web / "content", args.upstream_app_zip)
    if args.include_dicts:
        build_dicts(args.web)
    (args.web / "assets-config.js").write_text(
        "window.VerbaAssetsConfig = { papers: true, listening: " +
        json.dumps("same-origin" if args.same_origin_audio else "release") +
        ", dicts: " + json.dumps(args.include_dicts) + ', paperRevision: "sections-1" };\n', encoding="utf-8")


if __name__ == "__main__":
    main()
