"""Read ESQ study packages and import their objective questions into SQLite."""
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile


MIB = 1024 * 1024
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}\Z")
LOCAL_ASSET = re.compile(r"esq-assets/[a-f0-9]{64}\.(?:jpg|png|webp|m4a|mp3|wav|ogg)\Z")
MEDIA = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "audio/mp4": "m4a",
         "audio/x-m4a": "m4a", "audio/mpeg": "mp3", "audio/wav": "wav", "audio/x-wav": "wav",
         "audio/ogg": "ogg"}
SECTIONS = {"reading": "reading1", "cloze": "cloze", "part_b": "matching", "listening": "listening",
            "word_bank": "cloze", "paragraph_matching": "matching", "matching": "matching"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def as_text(value, limit, label, optional=False):
    if value is None and optional:
        return ""
    require(isinstance(value, str) and len(value) <= limit, f"{label}格式无效或过长。")
    return value.strip()


def external_key(value):
    require(isinstance(value, str) and KEY.fullmatch(value), "ESQ 稳定标识无效。")
    return value


def stable_key(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True).encode("ascii")).hexdigest()


def file_name(value):
    require(isinstance(value, str) and len(value) <= 300, "ESQ 文件路径无效。")
    parts = value.rstrip("/").split("/")
    require(not any(part in {"", ".", ".."} for part in parts) and not re.search(r"[\\:\x00-\x1f]", value),
            "ESQ 包含不安全的文件路径。")
    return "/".join(parts)


def media_header(extension, data):
    if extension in {"wav", "webp"}:
        return data[:4] == b"RIFF" and data[8:12] == (b"WAVE" if extension == "wav" else b"WEBP")
    if extension == "mp3":
        return data.startswith(b"ID3") or len(data) > 1 and data[0] == 255 and data[1] & 0xE0 == 0xE0
    prefix = {"png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8\xff", "ogg": b"OggS"}
    return data[4:8] == b"ftyp" if extension == "m4a" else data.startswith(prefix[extension])


def inspect_zip(archive):
    entries = archive.infolist()
    require(len(entries) <= 1000, "ESQ 文件数量超过 1000。")
    paths = set()
    total = 0
    for item in entries:
        name = file_name(item.filename)
        require(name.casefold() not in paths and not stat.S_ISLNK(item.external_attr >> 16)
                and not item.flag_bits & 1 and item.compress_type in {ZIP_STORED, ZIP_DEFLATED},
                "ESQ 存在重复文件、链接、加密文件或不支持的压缩格式。")
        paths.add(name.casefold())
        if item.is_dir():
            continue
        extension = PurePosixPath(name).suffix.lower()
        require(extension in {".json", ".txt", ".md", ".png", ".jpg", ".jpeg", ".webp", ".m4a", ".mp3", ".wav", ".ogg"},
                "ESQ 含不支持的文件类型。")
        total += item.file_size
        require(total <= 300 * MIB and item.file_size <= (20 if extension == ".json" else 100) * MIB,
                "ESQ 解压后的资料超出导入上限。")
        require(item.file_size <= max(item.compress_size * 250, MIB), "ESQ 压缩比例超出导入上限。")


def json_entry(archive, path):
    normalized = file_name(path)
    require(normalized.endswith(".json"), "ESQ 索引必须指向 JSON 文件。")
    return json.loads(archive.read(normalized).decode("utf-8-sig"))


def declared_assets(archive):
    if "assets/index.json" not in archive.namelist():
        return {}
    raw = json_entry(archive, "assets/index.json")
    entries = raw.get("assets", []) if isinstance(raw, dict) else raw
    require(isinstance(entries, list), "ESQ 媒体索引格式无效。")
    assets = {}
    for entry in entries:
        asset_id = external_key(entry["assetId"])
        source = file_name(entry["path"])
        extension = MEDIA.get(entry.get("mediaType"))
        digest = entry.get("sha256", "").lower()
        size = entry.get("size", entry.get("bytes"))
        require(asset_id not in assets and source.startswith("assets/") and extension
                and re.fullmatch(r"[a-f0-9]{64}", digest) and type(size) is int and 0 < size <= 100 * MIB
                and archive.getinfo(source).file_size == size, "ESQ 媒体声明无效。")
        with archive.open(source) as stream:
            require(media_header(extension, stream.read(32)), "ESQ 媒体的文件头与声明不一致。")
        assets[asset_id] = (source, f"esq-assets/{digest}.{extension}", size, digest)
    return assets


def content_blocks(blocks, assets, images, tracks, transcripts):
    require(isinstance(blocks, list) and len(blocks) <= 1000, "ESQ 正文区块格式无效。")
    lines = []
    for block in blocks:
        kind = block.get("type")
        if kind in {"paragraph", "quote"}:
            lines.append(as_text(block["text"], 50000, "正文"))
        elif kind == "table":
            rows = block["rows"]
            require(isinstance(rows, list) and len(rows) <= 200, "ESQ 表格格式无效。")
            lines.append(as_text(block.get("caption"), 1000, "表格标题", True))
            for row in rows:
                require(isinstance(row, list) and 0 < len(row) <= 50, "ESQ 表格列数无效。")
                lines.append("  |  ".join(as_text(cell, 5000, "表格单元格") for cell in row))
        elif kind in {"image", "audio"}:
            _, asset, _, _ = assets[external_key(block["assetId"])]
            image = asset.endswith((".png", ".jpg", ".webp"))
            require(image == (kind == "image"), "ESQ 媒体类型与引用位置不一致。")
            if image:
                images.append(asset)
                lines.append(as_text(block.get("caption") or block.get("alt"), 1000, "题图说明", True))
            else:
                tracks.append(asset)
                transcript = as_text(block.get("transcript"), 50000, "听力原文", True)
                if transcript:
                    transcripts.append(transcript)
        elif kind != "separator":
            raise ValueError("ESQ 存在不支持的正文区块。")
    return "\n\n".join(filter(None, lines))


def choice_rows(items, assets, images, tracks, transcripts):
    require(isinstance(items, list) and 2 <= len(items) <= 26, "题目的选项数量不正确。")
    options = []
    seen = set()
    for item in items:
        key = item["key"]
        require(isinstance(key, str) and re.fullmatch("[A-Z]", key) and key not in seen,
                "ESQ 存在无效或重复的选项标号。")
        seen.add(key)
        text = as_text(item.get("content"), 20000, "选项", True)
        more = content_blocks(item.get("contentBlocks", []), assets, images, tracks, transcripts)
        options.append({"key": key, "text": " ".join(filter(None, (text, more)))})
    return options, seen


def parse_paper(reference, archive, package_id, assets):
    data = json_entry(archive, reference["path"])
    original_key = external_key(data["paperKey"])
    year = data["year"]
    require(original_key == reference["paperKey"] and year == reference["year"]
            and type(year) is int and 1900 <= year <= 2200, "ESQ 试卷与索引不一致。")
    key = "esq-" + stable_key(package_id, original_key)
    answer_file = json_entry(archive, reference["answerPath"])
    answers = answer_file["answers"]
    require(answer_file["paperKey"] == original_key and isinstance(answers, dict), "ESQ 答案文件与试卷不一致。")
    units = data["units"]
    require(isinstance(units, list) and 0 < len(units) <= 100, "ESQ 篇目数量不正确。")
    title = as_text(data["title"], 200, "试卷名称")
    all_units, questions, seen_units, original_questions, positions = [], [], set(), set(), set()
    for unit in units:
        unit_key = external_key(unit["unitKey"])
        section = SECTIONS.get(unit.get("type"))
        require(section and unit_key not in seen_units, "ESQ 含未知或重复的篇目。")
        seen_units.add(unit_key)
        group = stable_key(unit_key)
        images, tracks, transcripts = [], [], []
        passage = content_blocks(unit["passage"]["blocks"], assets, images, tracks, transcripts)
        group_questions = unit["questions"]
        require(isinstance(group_questions, list) and 0 < len(group_questions) <= 200, "ESQ 篇目题数不正确。")
        for question in group_questions:
            external = external_key(question["questionKey"])
            number = question["number"]
            require(question["type"] == "single_choice" and external not in original_questions
                    and type(number) is int and 1 <= number <= 9999 and (section, number) not in positions,
                    "ESQ 含不支持的题型、重复标识或重复题号。")
            original_questions.add(external)
            positions.add((section, number))
            stem = as_text(question.get("stem"), 20000, "题干", True)
            stem_blocks = content_blocks(question.get("stemBlocks", []), assets, images, tracks, transcripts)
            candidates = unit.get("candidates")
            options, choices = choice_rows(question.get("options") or candidates, assets, images, tracks, transcripts)
            answer = answers.get(external)
            correct = answer.get("correctOption") if isinstance(answer, dict) else None
            require(isinstance(correct, str) and correct in choices, f"第 {number} 题缺少有效的标准答案。")
            explanation = as_text(answer.get("explanation"), 50000, "解析", True)
            qtype = "match" if section == "matching" else "blank" if section == "cloze" and candidates else "mcq"
            questions.append((f"{key}:{stable_key(external)}", section, number, len(questions), qtype, group,
                              "\n\n".join(filter(None, (stem, stem_blocks))), json.dumps(options, ensure_ascii=False),
                              correct, explanation))
        title_line = as_text(unit.get("title"), 200, "篇目名称", True)
        directions = as_text(unit.get("instructions"), 20000, "篇目说明", True)
        payload = {"passage": passage, "images": list(dict.fromkeys(images)), "audio_tracks": list(dict.fromkeys(tracks)),
                   "transcript": "\n\n".join(transcripts)}
        all_units.append((section, group, "\n".join(filter(None, (title_line, directions))), payload))
    require(original_questions == answers.keys(), "ESQ 含没有对应题目的答案。")
    month = data.get("examMonth", reference.get("examMonth", 0))
    number = data.get("setNumber", reference.get("setNumber", 1))
    require(type(month) is int and 0 <= month <= 12 and type(number) is int and 1 <= number <= 9999, "ESQ 卷别信息无效。")
    return {"key": key, "year": year, "month": month, "number": number, "title": title or original_key,
            "units": all_units, "questions": questions}


@dataclass
class ESQPackage:
    path: Path
    title: str
    version: str
    assets: dict
    papers: list
    fingerprint: tuple

    @classmethod
    def read(cls, path):
        path = Path(path)
        details = path.stat()
        require(details.st_size <= 100 * MIB, "这个 ESQ 超过 100 MiB。")
        try:
            with ZipFile(path) as archive:
                inspect_zip(archive)
                manifest = json_entry(archive, "manifest.json")
                require(manifest.get("format") == "esq" and manifest.get("schemaVersion") in {"1.0", "1.1"},
                        "请选择 ESQ 1.0 或 1.1 题库。")
                package_id = external_key(manifest["packageId"])
                title = as_text(manifest["title"], 200, "题库名称")
                version = as_text(manifest.get("contentVersion"), 80, "题库版本")
                references = manifest["papers"]
                require(isinstance(references, list) and 0 < len(references) <= 100, "ESQ 试卷数量不正确。")
                assets = declared_assets(archive)
                papers = [parse_paper(ref, archive, package_id, assets) for ref in references]
                require(len({paper["key"] for paper in papers}) == len(papers), "ESQ 含重复试卷。")
        except (BadZipFile, KeyError, AttributeError, TypeError, UnicodeError) as error:
            raise ValueError("ESQ 压缩包或索引结构不完整，无法导入。") from error
        return cls(path, title, version, assets, papers, (details.st_size, details.st_mtime_ns))

    @property
    def question_count(self):
        return sum(len(paper["questions"]) for paper in self.papers)

    def install(self, db, media_root, stop):
        details = self.path.stat()
        require((details.st_size, details.st_mtime_ns) == self.fingerprint, "预览后 ESQ 文件已变化，请重新选择。")
        media_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=media_root, prefix=".esq-") as staging, ZipFile(self.path) as archive:
            staged = {}
            for source_name, target_name, expected_size, checksum in self.assets.values():
                digest = hashlib.sha256()
                temp = Path(staging) / Path(target_name).name
                size = 0
                with archive.open(source_name) as source, temp.open("wb") as out:
                    for block in iter(lambda: source.read(65536), b""):
                        require(not stop.is_set(), "导入已取消。")
                        size += len(block)
                        require(size <= expected_size, "ESQ 媒体大小与索引不一致。")
                        digest.update(block)
                        out.write(block)
                require(size == expected_size and digest.hexdigest() == checksum, "ESQ 媒体没有通过 SHA-256 校验。")
                staged[target_name] = temp
            require(not stop.is_set(), "导入已取消。")
            added = 0
            created = []
            with closing(db.connect()) as conn:
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    for paper in self.papers:
                        require(not stop.is_set(), "导入已取消。")
                        added += self._insert_paper(conn, paper)
                    if added:
                        for name, temp in staged.items():
                            target = media_root / name
                            target.parent.mkdir(parents=True, exist_ok=True)
                            if not target.exists():
                                created.append(target)
                            temp.replace(target)
                    conn.commit()
                except Exception:
                    for target in created:
                        target.unlink(missing_ok=True)
                    raise
        return added, len(self.papers) - added

    def _insert_paper(self, conn, paper):
        key = paper["key"]
        if conn.execute("SELECT 1 FROM papers WHERE paper_key=?", (key,)).fetchone():
            return 0
        sections = {item[0] for item in paper["units"]}
        audio = next((track for _, _, _, material in paper["units"] for track in material["audio_tracks"]), None)
        pid = conn.execute(
            "INSERT INTO papers(paper_key,year,month,set_no,has_listening,has_cloze,has_matching,has_reading1,"
            "audio_path,import_version,exam_type,custom_title,custom_bank) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (key, paper["year"], paper["month"], paper["number"], *[int(s in sections) for s in
                ("listening", "cloze", "matching", "reading1")], audio, self.version, "esq", paper["title"], self.title),
        ).lastrowid
        conn.executemany(
            "INSERT INTO section_materials(paper_id,section,group_key,directions,content_json) VALUES(?,?,?,?,?)",
            [(pid, section, group, directions, json.dumps(content, ensure_ascii=False))
             for section, group, directions, content in paper["units"]],
        )
        conn.executemany(
            "INSERT INTO questions(paper_id,paper_key,uid,section,q_no,q_index,qtype,group_key,stem,options_json,"
            "answer,analysis_text,answer_source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(pid, key, *question, self.title) for question in paper["questions"]],
        )
        return 1


class JsonPaperPackage(ESQPackage):
    """Install the shared JSON format or UTF-8 text through the existing custom paper tables."""
    @classmethod
    def read(cls, path, *, level="cet6"):
        from study_tools import normalize_paper, parse_paper_text, read_json_document

        path = Path(path)
        if path.suffix.lower() == ".txt":
            with path.open("rb") as stream:
                raw = stream.read(4 * MIB + 1)
            require(len(raw) <= 4 * MIB, "试卷文件超过 4 MiB。")
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeError as error:
                raise ValueError("试卷文本须使用 UTF-8。") from error
            data = parse_paper_text(text, {"id": "text-" + hashlib.sha256(raw).hexdigest()[:24],
                                           "title": path.stem[:160], "level": level})
        else:
            data = normalize_paper(read_json_document(path, 4 * MIB))
        passage = data["passage"]
        if data["transcript"]:
            passage = "\n\n".join(filter(None, (passage, "听力原文", data["transcript"])))
        material = {"passage": passage, "transcript": data["transcript"], "audio_url": data["audio_url"], "audio_tracks": []}
        rows = []
        for index, question in enumerate(data["questions"]):
            choices = [{"key": text[0], "text": text[3:]} for text in question["options"]]
            rows.append((question["uid"], "reading1", question["q_no"], index, "mcq", "main", question["stem"],
                         json.dumps(choices, ensure_ascii=False), question["answer"], question["explanation"]))
        units = [("reading1", "main", "", material)] if rows or passage or data["audio_url"] else []
        for task in data.get("tasks", []):
            kind = task["type"]
            qtype = "essay" if kind == "writing" else "translation"
            group = f"task-{task['q_no']}"
            uid = f"{data['paper_key']}:{task['q_no']}"
            content = {"prompt": task["prompt"], "audio_tracks": [], "workshop_task": task, "workshop_level": data["level"]}
            units.append((kind, group, "", content))
            rows.append((uid, kind, task["q_no"], len(rows), qtype, group, task["prompt"], "[]", None, ""))
        paper = {"key": data["paper_key"], "year": 0, "month": 0, "number": 1, "title": data["title"],
                 "units": units, "questions": rows}
        return cls(path, "自定义试卷 · " + data["level"].upper(), "JSON", {}, [paper], ())

    def install(self, db, media_root, stop):
        require(not stop.is_set(), "导入已取消。")
        with closing(db.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            added = self._insert_paper(conn, self.papers[0])
        return added, 1 - added
