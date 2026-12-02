"""Mergeable, bounded metadata for vocabulary study. Dictionary and audio caches stay local."""
from datetime import date, timedelta
import json
import re
import time
from uuid import uuid4

from runtime import read_json, write_json
from vocab_dicts import MAX_WORDS, text_field, valid_book_id, word_key
from vocab_practice import MASKS, METRICS, score

PERSONAL_BOOK = "wordbook"
MAX_STUDY_BYTES = 2 * 1024 * 1024
MAX_COUNT = 1_000_000_000
MAX_TIMESTAMP = 4_102_444_800_000
MAX_BOOKS = 256
MAX_DAYS = 366
MAX_REPLICAS = 32
MAX_PAIRS = 64
REPLICA = re.compile(r"[a-z0-9-]{1,32}", re.ASCII)
LETTER_PAIR = re.compile(r"[ -~]>[ -~]", re.ASCII)
LOCAL_BOOK = re.compile(r"local-[0-9a-f]{64}", re.ASCII)
SETTINGS = {
    "accent": "us", "auto_read": False, "repeat_audio": False, "error_sound": False,
    "peek": True, "ignore_case": True, "shuffle": False, "mask": "hideAll", "active_book": "",
}


def milliseconds():
    return int(time.time() * 1000)


def _object(value, strict=False):
    if isinstance(value, dict):
        return value
    if strict:
        raise ValueError("拼写学习记录格式无效。")
    return {}


def _integer(value, limit=MAX_COUNT, strict=False):
    if type(value) is int and 0 <= value <= limit:
        return value
    if strict:
        raise ValueError("拼写学习记录中的数值无效。")
    return 0


def _entries(value, valid_key, limit, strict):
    source = _object(value, strict)
    keys = sorted(key for key in source if isinstance(key, str) and valid_key(key))
    if strict and (len(keys) != len(source) or len(keys) > limit):
        raise ValueError("拼写学习记录的索引无效或过多。")
    return ((key, source[key]) for key in keys[:limit])


def _valid_term(key):
    return 0 < len(key) <= 160 and key == word_key(key) and not re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", key)


def _valid_day(key):
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", key, re.ASCII):
        try:
            return date.fromisoformat(key).year >= 1970
        except ValueError:
            pass
    return False


def _valid_setting(key, value):
    if key == "accent":
        return isinstance(value, str) and value in {"us", "uk"}
    if key == "mask":
        return isinstance(value, str) and value in MASKS
    if key == "active_book":
        return value == "" or valid_book_id(value)
    return type(value) is bool


def letter_counts(value, strict=False):
    return {key: count for key, raw in _entries(value, LETTER_PAIR.fullmatch, MAX_PAIRS, strict)
            if (count := _integer(raw, strict=strict))}


def card_mistakes(row, strict=False):
    fields = {}
    if wrong := _integer(row.get("wrong_count", 0), strict=strict):
        fields["wrong_count"] = wrong
    if pairs := letter_counts(row.get("letter_mistakes", {}), strict):
        fields["letter_mistakes"] = pairs
    return fields


def _normalize_book(raw, strict):
    raw = _object(raw, strict)
    entry = {}
    if "chapter" in raw:
        chapter = _integer(raw["chapter"], MAX_WORDS // 20, strict)
        if strict and not chapter:
            raise ValueError("词书章节编号无效。")
        entry.update(chapter=chapter or 1, chapter_at=_integer(raw.get("chapter_at", 0), MAX_TIMESTAMP, strict))
    if "local" in raw:
        local = _object(raw["local"], strict)
        name = text_field(local.get("name"), 120)
        length = _integer(local.get("length"), MAX_WORDS, strict)
        if name and length:
            entry["local"] = {"name": name, "length": length, "at": _integer(local.get("at", 0), MAX_TIMESTAMP, strict)}
        elif strict:
            raise ValueError("本地词书目录信息无效。")
    learned = raw.get("learned", [])
    if not isinstance(learned, list):
        if strict:
            raise ValueError("已学词记录格式无效。")
        learned = []
    valid = [key for key in learned[:MAX_WORDS] if isinstance(key, str) and _valid_term(key)]
    if strict and len(valid) != len(learned):
        raise ValueError("已学词记录格式无效或过多。")
    if valid:
        entry["learned"] = sorted(set(valid))
    wrong = {}
    for term, records in _entries(raw.get("wrong", {}), _valid_term, MAX_WORDS, strict):
        replicas = {}
        for device, value in _entries(records, REPLICA.fullmatch, MAX_REPLICAS, strict):
            value = _object(value, strict)
            count = _integer(value.get("count", 0), strict=strict)
            letters = letter_counts(value.get("letters", {}), strict)
            if count or letters:
                replicas[device] = {"count": count, **({"letters": letters} if letters else {})}
        if replicas:
            wrong[term] = replicas
    if wrong:
        entry["wrong"] = wrong
    return entry


def normalize_study(raw, strict=False):
    raw = _object(raw, strict)
    books = {}
    for key, value in _entries(raw.get("book_progress", {}), valid_book_id, MAX_BOOKS, strict):
        book = _normalize_book(value, strict)
        if "local" in book and not LOCAL_BOOK.fullmatch(key):
            if strict:
                raise ValueError("本地词书编号无效。")
            book.pop("local")
        if book:
            books[key] = book
    daily = {}
    day_source = _object(raw.get("daily_stats", {}), strict)
    if strict and (len(day_source) > MAX_DAYS or any(not isinstance(key, str) or not _valid_day(key) for key in day_source)):
        raise ValueError("每日拼写记录的日期无效或过多。")
    days = sorted(key for key in day_source if isinstance(key, str) and _valid_day(key))[-MAX_DAYS:]
    for day in days:
        replicas = {}
        for device, metrics in _entries(day_source[day], REPLICA.fullmatch, MAX_REPLICAS, strict):
            metrics = _object(metrics, strict)
            counts = {key: _integer(metrics.get(key, 0), strict=strict) for key in METRICS}
            if counts["errors"] > counts["keystrokes"]:
                if strict:
                    raise ValueError("错误按键数不能超过总按键数。")
                counts["errors"] = counts["keystrokes"]
            if any(counts.values()):
                replicas[device] = {key: value for key, value in counts.items() if value}
        if replicas:
            daily[day] = replicas
    settings = {}
    for key, raw_entry in _entries(raw.get("settings", {}), SETTINGS.__contains__, len(SETTINGS), False):
        entry = _object(raw_entry, strict)
        value, stamp = entry.get("value"), _integer(entry.get("at", 0), MAX_TIMESTAMP, strict)
        if _valid_setting(key, value):
            settings[key] = {"value": value, "at": stamp}
        elif strict:
            raise ValueError("拼写练习设置无效。")
    if strict:
        _object(raw.get("settings", {}), True)
    return {"book_progress": books, "daily_stats": daily, "settings": settings}


def check_sync_study(study):
    size = len(json.dumps(study, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    if size > MAX_STUDY_BYTES:
        raise ValueError("拼写学习记录超过 2 MiB，请先导出文件备份。")


def _max_counts(a, b, limit):
    return {key: max(a.get(key, 0), b.get(key, 0)) for key in sorted(a.keys() | b.keys())[:limit]}


def merge_card_mistakes(a, b):
    a, b = card_mistakes(a), card_mistakes(b)
    count = max(a.get("wrong_count", 0), b.get("wrong_count", 0))
    pairs = _max_counts(a.get("letter_mistakes", {}), b.get("letter_mistakes", {}), MAX_PAIRS)
    return {**({"wrong_count": count} if count else {}), **({"letter_mistakes": pairs} if pairs else {})}


def _merge_replicas(a, b, merge):
    return {key: merge(a.get(key, {}), b.get(key, {}))
            for key in sorted(a.keys() | b.keys())[:MAX_REPLICAS]}


def _merge_error(a, b):
    result = {"count": max(a.get("count", 0), b.get("count", 0))}
    if letters := _max_counts(a.get("letters", {}), b.get("letters", {}), MAX_PAIRS):
        result["letters"] = letters
    return result


def _merge_book(a, b):
    result = {}
    latest = max((a, b), key=lambda row: (row.get("chapter_at", 0), row.get("chapter", 0)))
    if "chapter" in latest:
        result.update(chapter=latest["chapter"], chapter_at=latest["chapter_at"])
    local = max((row["local"] for row in (a, b) if "local" in row),
                key=lambda row: (row["at"], row["name"], row["length"]), default=None)
    if local:
        result["local"] = local
    if learned := sorted(set(a.get("learned", ())) | set(b.get("learned", ())))[:MAX_WORDS]:
        result["learned"] = learned
    aw, bw = a.get("wrong", {}), b.get("wrong", {})
    if keys := sorted(aw.keys() | bw.keys())[:MAX_WORDS]:
        result["wrong"] = {key: _merge_replicas(aw.get(key, {}), bw.get(key, {}), _merge_error) for key in keys}
    return result


def merge_study(left, right):
    a, b = normalize_study(left), normalize_study(right)
    ab, bb = a["book_progress"], b["book_progress"]
    ad, bd = a["daily_stats"], b["daily_stats"]
    aset, bset = a["settings"], b["settings"]
    return {
        "book_progress": {key: _merge_book(ab.get(key, {}), bb.get(key, {}))
                          for key in sorted(ab.keys() | bb.keys())[:MAX_BOOKS]},
        "daily_stats": {day: _merge_replicas(ad.get(day, {}), bd.get(day, {}),
                                            lambda x, y: _max_counts(x, y, len(METRICS)))
                        for day in sorted(ad.keys() | bd.keys())[-MAX_DAYS:]},
        "settings": {key: max((source[key] for source in (aset, bset) if key in source),
                              key=lambda entry: (entry["at"], entry["value"]))
                     for key in sorted(aset.keys() | bset.keys())},
    }


def word_mistakes(study, book_id, term):
    errors = study["book_progress"].get(book_id, {}).get("wrong", {}).get(word_key(term), {})
    wrong_count, pairs = 0, {}
    for row in errors.values():
        wrong_count += row["count"]
        for key, value in row.get("letters", {}).items():
            pairs[key] = pairs.get(key, 0) + value
    return {"wrong_count": min(MAX_COUNT, wrong_count), "letter_mistakes": {
        key: min(MAX_COUNT, pairs[key]) for key in sorted(pairs)[:MAX_PAIRS]}}


def project_word(study, row):
    return dict(row, **merge_card_mistakes(row, word_mistakes(study, PERSONAL_BOOK, row["term"])))


def daily_summary(study, days=7, today=None):
    today = today or date.today()
    start = (today - timedelta(days=days - 1)).isoformat()
    finish = today.isoformat()
    metrics = dict.fromkeys(METRICS, 0)
    for day, replicas in study["daily_stats"].items():
        if start <= day <= finish:
            for counters in replicas.values():
                for key in METRICS:
                    metrics[key] += counters.get(key, 0)
    return dict(metrics, **score(metrics))


class VocabStudy:
    def __init__(self, profile):
        self.path = profile / "vocab_progress.json"
        raw = _object(read_json(self.path, {}))
        device = raw.get("device", "")
        self.device = device if isinstance(device, str) and REPLICA.fullmatch(device) else uuid4().hex[:16]
        self.mirror = text_field(raw.get("mirror"), 2048)
        self.data = normalize_study(raw)

    def commit(self, data, mirror=None):
        mirror = self.mirror if mirror is None else mirror
        write_json(self.path, dict(data, device=self.device, mirror=mirror))
        self.data, self.mirror = data, mirror

    def setting(self, key):
        return self.data["settings"].get(key, {}).get("value", SETTINGS[key])

    def set_setting(self, key, value):
        self.set_settings({key: value})

    def set_settings(self, values):
        settings = self.data["settings"].copy()
        for key, value in values.items():
            if self.setting(key) != value and _valid_setting(key, value):
                previous = settings.get(key, {}).get("at", 0)
                settings[key] = {"value": value, "at": max(milliseconds(), previous + 1)}
        if settings != self.data["settings"]:
            self.commit(dict(self.data, settings=settings))

    def book(self, book_id):
        return self.data["book_progress"].get(book_id, {})

    def _book_change(self, book_id, row):
        books = dict(self.data["book_progress"], **{book_id: row})
        return dict(self.data, book_progress=books)

    def set_chapter(self, book_id, chapter):
        book = self.book(book_id)
        if book.get("chapter", 1) != chapter:
            entry = dict(book, chapter=chapter, chapter_at=max(milliseconds(), book.get("chapter_at", 0) + 1))
            self.commit(self._book_change(book_id, entry))

    def register_local(self, info):
        book = self.book(info["id"])
        old = book.get("local", {})
        name = info["name"] or "本地词书"
        if old.get("name") != name or old.get("length") != info["length"]:
            self.commit(self._book_change(info["id"], dict(book, local={
                "name": name, "length": info["length"], "at": max(milliseconds(), old.get("at", 0) + 1),
            })))

    def record(self, book_id, row=None, learned=False, pair="", delta=None):
        fresh = self.data
        if row and (pair or (learned and book_id != PERSONAL_BOOK)):
            book = self.book(book_id).copy()
            key = word_key(row["term"])
            if learned and book_id != PERSONAL_BOOK:
                book["learned"] = sorted(set(book.get("learned", ())) | {key})
            if pair:
                wrong = book.get("wrong", {}).copy()
                replicas = wrong.get(key, {}).copy()
                if not replicas and book_id == PERSONAL_BOOK:
                    old = card_mistakes(row)
                    if old:
                        replicas["legacy"] = {"count": old.get("wrong_count", 0), "letters": old.get("letter_mistakes", {})}
                ours = replicas.get(self.device, {})
                letters = dict(ours.get("letters", {}))
                letters[pair] = min(MAX_COUNT, letters.get(pair, 0) + 1)
                replicas[self.device] = {"count": min(MAX_COUNT, ours.get("count", 0) + 1),
                                         "letters": {key: letters[key] for key in sorted(letters)[:MAX_PAIRS]}}
                wrong[key] = replicas
                book["wrong"] = wrong
            fresh = self._book_change(book_id, book)
        if delta and any(delta.values()):
            daily = self.data["daily_stats"].copy()
            today = date.today().isoformat()
            replicas = daily.get(today, {}).copy()
            ours = replicas.get(self.device, {})
            metrics = {key: min(MAX_COUNT, ours.get(key, 0) + delta.get(key, 0)) for key in METRICS}
            replicas[self.device] = {key: value for key, value in metrics.items() if value}
            daily[today] = replicas
            fresh = dict(fresh, daily_stats={key: daily[key] for key in sorted(daily)[-MAX_DAYS:]})
        if fresh != self.data:
            self.commit(fresh)
