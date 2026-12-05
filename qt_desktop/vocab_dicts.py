"""On-demand word-book catalog and bounded profile cache."""
from functools import lru_cache
import csv
import hashlib
from io import StringIO
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

from runtime import ASSETS, profile_path, read_json, write_json

CHAPTER_SIZE = 20
MAX_DICT_BYTES = 12 * 1024 * 1024
MAX_WORDS = 30000
BOOK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", re.ASCII)
WORD_FIELDS = ("term", "meaning", "usphone", "ukphone")
# Match String.trim() so both clients hash the same normalized local dictionary.
TEXT_EDGES = ("\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
              "\u2028\u2029\u202f\u205f\u3000\ufeff")


def valid_book_id(value):
    return isinstance(value, str) and BOOK_ID.fullmatch(value) is not None


def text_field(value, limit):
    return re.sub(r"[\ud800-\udfff]", "", value.strip(TEXT_EDGES))[:limit] if isinstance(value, str) else ""


def word_key(term):
    return term.strip().lower()



def _damerau_distance(a, b):
    size = len(a) + len(b)
    rows = [[size] * (len(b) + 2), [size, *range(len(b) + 1)]]
    rows.extend([size, i, *([0] * len(b))] for i in range(1, len(a) + 1))
    last = {}
    for i, left in enumerate(a, 1):
        match = 0
        for j, right in enumerate(b, 1):
            prior_i, prior_j = last.get(right, 0), match
            cost = int(left != right)
            if not cost:
                match = j
            rows[i + 1][j + 1] = min(rows[i][j] + cost, rows[i + 1][j] + 1, rows[i][j + 1] + 1,
                                      rows[prior_i][prior_j] + (i - prior_i - 1) + 1 + (j - prior_j - 1))
        last[left] = i
    return rows[len(a) + 1][len(b) + 1]


def similar_words(term, pool, limit=5):
    key = word_key(term)
    if not re.fullmatch(r"[a-z]{3,}", key) or limit <= 0:
        return []
    max_distance = 1 if len(key) == 3 else 2
    ranked = {}
    for row in pool:
        candidate = word_key(row["term"])
        if candidate == key or abs(len(candidate) - len(key)) > max_distance or not re.fullmatch(r"[a-z]+", candidate):
            continue
        if candidate in ranked:
            distance, affinity, current = ranked[candidate]
            if not current.get("meaning") and row.get("meaning"):
                ranked[candidate] = distance, affinity, row
            continue
        prefix = suffix = 0
        end = min(len(candidate), len(key))
        while prefix < end and candidate[prefix] == key[prefix]:
            prefix += 1
        while suffix < end - prefix and candidate[-1 - suffix] == key[-1 - suffix]:
            suffix += 1
        distance = _damerau_distance(key[prefix:len(key) - suffix], candidate[prefix:len(candidate) - suffix])
        if distance <= max_distance:
            ranked[candidate] = distance, -(prefix * 2 + suffix), row
    return [ranked[key][2] for key in sorted(ranked, key=lambda item: (*ranked[item][:2], item))[:limit]]


def normalize_tags(values, *, strict=False):
    def fail():
        if strict:
            raise ValueError("标签须为 1–24 字符的文字，每词最多 12 个标签。")

    if not isinstance(values, list):
        fail()
        return []
    tags = set()
    for value in values:
        tag = value.strip(TEXT_EDGES) if isinstance(value, str) else ""
        if not 0 < len(tag) <= 24 or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", tag):
            fail()
        else:
            tags.add(tag)
    if len(tags) > 12:
        fail()
    return sorted(tags, key=lambda tag: tag.encode("utf-16-be"))[:12]


def tags_from_input(text):
    parts = re.findall(r"(?:\\[,，、\\]|[^,，、])+", text)
    tags = [re.sub(r"\\([,，、\\])", r"\1", part).strip(TEXT_EDGES) for part in parts]
    return normalize_tags([tag for tag in tags if tag], strict=True)


def tags_to_input(tags):
    return "，".join(re.sub(r"([\\,，、])", r"\\\1", tag) for tag in tags)


def tag_rank(tags):
    return tuple(tag.encode("utf-16-be") for tag in normalize_tags(tags))


def normalize_word(row, book_id=""):
    if not isinstance(row, dict):
        return None
    term = next((term for key in ("term", "name", "Term") if isinstance(row.get(key), str)
                 and (term := row[key].strip(TEXT_EDGES))), "")
    if not 0 < len(term) <= 160 or not re.search(r"[A-Za-z]", term) or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", term):
        return None
    meaning = row.get("meaning", row.get("Meaning", row.get("trans", "")))
    if isinstance(meaning, list):
        meaning = "；".join(clean for part in meaning if isinstance(part, str) and (clean := part.strip(TEXT_EDGES)))
    entry = {"term": term, "meaning": text_field(meaning, 3000)}
    for key in ("usphone", "ukphone"):
        if value := text_field(row.get(key), 160):
            entry[key] = value
    if "tags" in row:
        entry["tags"] = normalize_tags(row["tags"])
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


def delimited_words(text, delimiter="\t"):
    rows = csv.reader(StringIO(text.lstrip("\ufeff")), delimiter=delimiter)
    words = []
    for row in rows:
        if not row or not row[0].strip() or row[0].lstrip().startswith("#"):
            continue
        if (not words and len(row) > 1 and row[0].strip().lower() in {"term", "name", "word"}
                and row[1].strip().lower() in {"meaning", "trans", "definition"}):
            continue
        words.append(dict(zip(WORD_FIELDS, row)))
        if len(words) > MAX_WORDS:
            raise ValueError("词表最多可导入 30,000 条词汇。")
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


def parse_mirror(value):
    value = value.strip()
    if not value:
        return "", ""
    if len(value) > 2048:
        raise ValueError("镜像地址过长。")
    url = urlsplit(value)
    if (url.scheme not in {"https", "http"} or not url.hostname or url.username is not None
            or "#" in value or "\\" in value or any(char.isspace() for char in value)):
        raise ValueError("镜像地址需为不含账号密码或锚点的 HTTP(S) URL。")
    if url.port == 0:
        raise ValueError("镜像端口无效。")
    if unquote(url.path).rstrip("/").lower().endswith(".json"):
        return "", url.geturl()
    return url.geturl(), ""


def saved_mirror(value):
    try:
        return parse_mirror(text_field(value, 2049))[0]
    except ValueError:
        return ""


def source_urls(book, mirror=""):
    original = book["url"]
    if not mirror:
        version, filename = urlsplit(original).path.split("/")[3], urlsplit(original).path.rsplit("/", 1)[-1]
        return (original, f"https://cdn.jsdelivr.net/gh/RealKai42/qwerty-learner@{version}/public/dicts/{filename}")
    directory, single = parse_mirror(mirror)
    if single:
        return (single,)
    url = urlsplit(directory)
    path = url.path.rstrip("/") + "/" + original.rsplit("/", 1)[-1]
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
        directory, single = parse_mirror(mirror)
        if not (replace or single) and self.available(book_id):
            try:
                return self.load(book_id)
            except (OSError, ValueError):
                if not book.get("url"):
                    raise ValueError("本地词书缓存无法读取，请再次导入原始 JSON。") from None
        if not book.get("url"):
            raise ValueError("本地词书需在此设备重新导入原始 JSON。")
        failures = []
        for url in source_urls(book, single or directory):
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
