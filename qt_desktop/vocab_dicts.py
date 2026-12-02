"""On-demand word-book catalog and bounded profile cache."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from runtime import ASSETS, profile_path, read_json, write_json

CHAPTER_SIZE = 20
MAX_DICT_BYTES = 12 * 1024 * 1024
MAX_WORDS = 30000
BOOK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", re.ASCII)
WORD_FIELDS = ("term", "meaning", "usphone", "ukphone")


def valid_book_id(value):
    return isinstance(value, str) and BOOK_ID.fullmatch(value) is not None


def text_field(value, limit):
    return re.sub(r"[\ud800-\udfff]", "", value.strip())[:limit] if isinstance(value, str) else ""


def word_key(term):
    return term.strip().lower()


def normalize_word(row, book_id=""):
    if not isinstance(row, dict):
        return None
    term = next((row[key].strip() for key in ("term", "name", "Term")
                 if isinstance(row.get(key), str) and row[key].strip()), "")
    if not 0 < len(term) <= 160 or not re.search(r"[A-Za-z]", term) or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", term):
        return None
    meaning = row.get("meaning", row.get("Meaning", row.get("trans", "")))
    if isinstance(meaning, list):
        meaning = "；".join(part.strip() for part in meaning if isinstance(part, str) and part.strip())
    entry = {"term": term, "meaning": text_field(meaning, 3000)}
    for key in ("usphone", "ukphone"):
        if value := text_field(row.get(key), 160):
            entry[key] = value
    book_id = book_id or row.get("book_id")
    if valid_book_id(book_id):
        entry["book_id"] = book_id
    return entry


def dictionary_words(raw, book_id=""):
    rows = raw.get("vocabulary") if isinstance(raw, dict) else raw
    if not isinstance(rows, list) or not 0 < len(rows) <= MAX_WORDS:
        raise ValueError("词书应为含 1 至 30,000 条词汇的 JSON 数组。")
    words = [entry for row in rows if (entry := normalize_word(row, book_id)) is not None]
    if not words:
        raise ValueError("词书中没有可练习的英文词条，请检查 name 或 term 字段。")
    return words


def chapter_count(words):
    return (len(words) + CHAPTER_SIZE - 1) // CHAPTER_SIZE


def chapter_words(words, number):
    start = (number - 1) * CHAPTER_SIZE
    return words[start : start + CHAPTER_SIZE] if 1 <= number <= chapter_count(words) else []


@lru_cache(maxsize=1)
def catalog():
    path = ASSETS / "dicts-catalog.json"
    if not path.is_file():
        path = ASSETS.parent.parent / "web" / path.name
    return read_json(path, [])


def source_urls(book, mirror=""):
    original = book["url"]
    if not mirror:
        version, filename = urlsplit(original).path.split("/")[3], urlsplit(original).path.rsplit("/", 1)[-1]
        return (original, f"https://cdn.jsdelivr.net/gh/RealKai42/qwerty-learner@{version}/public/dicts/{filename}")
    url = urlsplit(mirror)
    if (url.scheme not in {"https", "http"} or not url.hostname or url.username is not None
            or url.fragment or any(char.isspace() for char in mirror)):
        raise ValueError("镜像地址需为不含账号密码或锚点的 HTTP(S) URL。")
    if url.port == 0:
        raise ValueError("镜像端口无效。")
    path = url.path
    if not path.lower().endswith(".json"):
        path = path.rstrip("/") + "/" + original.rsplit("/", 1)[-1]
    return (url._replace(path=path).geturl(),)


def read_dictionary_bytes(data):
    if len(data) > MAX_DICT_BYTES:
        raise ValueError("词书文件超过 12 MiB。")
    return json.loads(data.decode("utf-8-sig"))


def local_book_id(words):
    fields = [[entry.get(key, "") for key in WORD_FIELDS] for entry in words]
    canonical = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "local-" + hashlib.sha256(canonical).hexdigest()


class DictionaryCache:
    def __init__(self, profile=None, opener=urlopen):
        self.root = (profile if profile is not None else profile_path()) / "dicts"
        self.opener = opener

    def path(self, book_id):
        if not valid_book_id(book_id):
            raise ValueError("词书编号无效。")
        return self.root / (book_id + ".json")

    def load(self, book_id):
        with self.path(book_id).open("rb") as source:
            raw = read_dictionary_bytes(source.read(MAX_DICT_BYTES + 1))
        return dictionary_words(raw, book_id)

    def available(self, book_id):
        return self.path(book_id).is_file()

    def open(self, book, mirror="", replace=False):
        book_id = book["id"]
        if not replace and self.available(book_id):
            try:
                return self.load(book_id)
            except (OSError, ValueError):
                if not book.get("url"):
                    raise ValueError("本地词书缓存无法读取，请再次导入原始 JSON。") from None
        if not book.get("url"):
            raise ValueError("本地词书需在此设备重新导入原始 JSON。")
        failures = []
        for url in source_urls(book, mirror):
            try:
                request = Request(url, headers={"Accept": "application/json", "User-Agent": "VerbaFolio"})
                with self.opener(request, timeout=12) as source:
                    raw = read_dictionary_bytes(source.read(MAX_DICT_BYTES + 1))
                words = dictionary_words(raw, book_id)
            except (OSError, ValueError) as error:
                failures.append(str(error))
                continue
            # Store validated fields so re-serialization stays bounded and interoperable.
            if len(json.dumps(words, ensure_ascii=False, indent=2).encode("utf-8")) > MAX_DICT_BYTES:
                raise ValueError("规范化后的词书超过 12 MiB。")
            write_json(self.path(book_id), words)
            return words
        raise ValueError(f"无法下载词书。请检查连接、镜像地址或导入本地 JSON。{failures[-1]}")

    def import_file(self, filename):
        path = Path(filename)
        with path.open("rb") as source:
            words = dictionary_words(read_dictionary_bytes(source.read(MAX_DICT_BYTES + 1)))
        book_id = local_book_id(words)
        for entry in words:
            entry["book_id"] = book_id
        if len(json.dumps(words, ensure_ascii=False, indent=2).encode("utf-8")) > MAX_DICT_BYTES:
            raise ValueError("规范化后的词书超过 12 MiB。")
        write_json(self.path(book_id), words)
        return {"id": book_id, "name": path.stem[:120], "length": len(words), "category": "本地词书"}, words
