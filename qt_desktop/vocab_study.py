"""Mergeable, bounded metadata for vocabulary study. Dictionary and audio caches stay local."""
from collections import Counter
from datetime import date, datetime, timedelta
import json
import re
import time
from uuid import uuid4

from runtime import read_json, write_json
from vocab_dicts import MAX_WORDS, parse_mirror, saved_mirror, text_field, valid_book_id, word_key
from vocab_practice import MASKS, METRICS, score

PERSONAL_BOOK = "wordbook"
MAX_STUDY_BYTES = 2 * 1024 * 1024
MAX_COUNT = 1_000_000_000
MAX_TIMESTAMP = 4_102_444_800_000
MAX_BOOKS = 256
MAX_DAYS = 366
MAX_REPLICAS = 32
ARCHIVED = "archived"
MAX_PAIRS = 64
REPLICA = re.compile(r"[a-z0-9-]{1,32}", re.ASCII)
LETTER_PAIR = re.compile(r"[ -~]>[ -~]", re.ASCII)
LOCAL_BOOK = re.compile(r"local-[0-9a-f]{64}", re.ASCII)
DAILY_METRICS = (*METRICS, "reviews", "focus_minutes")
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DAILY_COUNTERS = (*DAILY_METRICS, *("missed_" + letter for letter in LETTERS))
SETTINGS = {
    "accent": "us", "auto_read": False, "repeat_audio": False, "key_sound": True, "error_sound": False,
    "peek": True, "ignore_case": True, "shuffle": False, "mask": "hideAll", "active_book": "",
    "dictation_show_phonetics": False, "loop_times": 1,
    "key_sound_style": "mechanical", "key_sound_volume": 70,
    "dictation_cloze": True, "daily_goal": 20, "theme_mode": "system", "reading_scale": "normal",
    "exam_target": "cet6", "exam_date": "", "ambient_sound": "off", "ambient_volume": 35,
    "focus_minutes": 25, "break_minutes": 5, "focus_auto_stop_ambient": True,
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
    if strict and (len(keys) != len(source) or (limit is not None and len(keys) > limit)):
        raise ValueError("拼写学习记录的索引无效或过多。")
    return ((key, source[key]) for key in keys[:limit])


def _valid_term(key):
    return 0 < len(key) <= 160 and key == word_key(key) and not re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", key)


def valid_exam_date(key):
    if isinstance(key, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", key, re.ASCII):
        try:
            date.fromisoformat(key)
            return True
        except ValueError:
            pass
    return False


def _valid_day(key):
    return key >= "1970-01-01" and valid_exam_date(key)


def _valid_setting(key, value):
    if key == "accent":
        return isinstance(value, str) and value in {"us", "uk"}
    if key == "mask":
        return isinstance(value, str) and value in MASKS
    if key == "active_book":
        return value == "" or valid_book_id(value)
    if key == "loop_times":
        return type(value) is int and value in {0, 1, 3, 5}
    if key == "key_sound_style":
        return isinstance(value, str) and value in {"soft", "mechanical"}
    if key == "key_sound_volume":
        return type(value) is int and 0 <= value <= 100
    if key in ("focus_minutes", "break_minutes"):
        low, high = (5, 120) if key == "focus_minutes" else (1, 30)
        return type(value) in (int, float) and low <= value <= high and int(value) == value
    if key == "daily_goal":
        return type(value) is int and 5 <= value <= 200
    if key == "exam_target":
        return value in ("cet4", "cet6", "kaoyan1", "kaoyan2")
    if key == "exam_date":
        return value == "" or valid_exam_date(value)
    if key == "ambient_sound":
        return value in ("off", "rain", "brown", "wind", "cafe")
    if key == "ambient_volume":
        return type(value) in (int, float) and 0 <= value <= 100 and int(value) == value
    if key == "reading_scale":
        return value in ("compact", "normal", "large")
    if key == "theme_mode":
        return isinstance(value, str) and value in {"system", "light", "dark"}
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


def _counters(raw, word, strict):
    row = _object(raw, strict)
    if word:
        count = _integer(row.get("count", 0), strict=strict)
        letters = letter_counts(row.get("letters", {}), strict)
        return {"count": count, **({"letters": letters} if letters else {})} if count or letters else {}
    counts = {key: _integer(row.get(key, 0), strict=strict) for key in DAILY_COUNTERS}
    if counts["errors"] > counts["keystrokes"]:
        if strict:
            raise ValueError("错误按键数不能超过总按键数。")
        counts["errors"] = counts["keystrokes"]
    return {key: value for key, value in counts.items() if value}


def _normalize_replicas(raw, word, strict):
    flat = {}
    for key, value in _entries(raw, REPLICA.fullmatch, None, strict):
        counts = _counters(value, word, strict)
        if key == ARCHIVED and isinstance(value, dict) and "members" in value:
            members = {member: entry for member, row in _entries(value["members"], REPLICA.fullmatch, None, strict)
                       if (entry := _counters(row, word, strict))}
            for member, entry in members.items():
                flat[member] = _max_counter(flat.get(member, {}), entry, word)
            if not members and counts:
                flat[key] = counts
        elif counts:
            flat[key] = _max_counter(flat.get(key, {}), counts, word)
    return _compact_replicas(flat, word)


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
        if replicas := _normalize_replicas(records, True, strict):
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
        if replicas := _normalize_replicas(day_source[day], False, strict):
            daily[day] = replicas
    settings = {}
    for key, raw_entry in _entries(raw.get("settings", {}), SETTINGS.__contains__, len(SETTINGS), False):
        entry = _object(raw_entry, strict)
        value, stamp = entry.get("value"), _integer(entry.get("at", 0), MAX_TIMESTAMP, strict)
        if _valid_setting(key, value):
            settings[key] = {"value": int(value) if key in ("ambient_volume", "focus_minutes", "break_minutes") else value, "at": stamp}
        elif strict:
            raise ValueError("拼写练习设置无效。")
    if strict:
        _object(raw.get("settings", {}), True)
    cleared = {}
    for term, raw_entry in _entries(raw.get("cleared", {}), _valid_term, MAX_WORDS, strict):
        entry = _object(raw_entry, strict)
        stamp = _integer(entry.get("at"), MAX_TIMESTAMP, strict)
        if stamp and type(entry.get("value")) is bool:
            cleared[term] = {"value": entry["value"], "at": stamp}
        elif strict:
            raise ValueError("错词攻克记录无效。")
    result = {"book_progress": books, "daily_stats": daily, "settings": settings}
    if cleared:
        result["cleared"] = cleared
    return result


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


def _max_counter(a, b, word):
    if word:
        count = max(a.get("count", 0), b.get("count", 0))
        letters = _max_counts(a.get("letters", {}), b.get("letters", {}), MAX_PAIRS)
        return {"count": count, **({"letters": letters} if letters else {})}
    return _max_counts(a, b, len(DAILY_COUNTERS))


def _sum_counters(rows, word):
    counts, letters = Counter(), Counter()
    for row in rows:
        if word:
            counts["count"] += row["count"]
            letters.update(row.get("letters", {}))
        else:
            counts.update(row)
    if letters:
        counts["letters"] = letters
    return dict(counts)


def _bounded_totals(rows, word):
    counts = _sum_counters(rows, word)
    letters = counts.pop("letters", {})
    bucket = {key: min(MAX_COUNT, value) for key, value in counts.items()}
    if letters:
        bucket["letters"] = {key: min(MAX_COUNT, letters[key]) for key in sorted(letters)[:MAX_PAIRS]}
    return bucket


def _compact_replicas(flat, word):
    if len(flat) <= MAX_REPLICAS and ARCHIVED not in flat:
        return flat
    devices = sorted(flat.keys() - {ARCHIVED})
    active = {key: flat[key] for key in devices[:MAX_REPLICAS - 1]}
    members = {key: flat[key] for key in devices[MAX_REPLICAS - 1:]}
    if ARCHIVED in flat:
        members[ARCHIVED] = flat[ARCHIVED]
    bucket = _bounded_totals(members.values(), word)
    if set(members) != {ARCHIVED}:
        # Older clients can read the totals. Keep individual counters for idempotent merges with stale snapshots.
        bucket["members"] = members
    return dict(active, archived=bucket)


def _unfold_replicas(replicas, other=None, word=False):
    flat = {key: row for key, row in replicas.items() if key != ARCHIVED}
    bucket = replicas.get(ARCHIVED)
    if not bucket:
        return flat
    if members := bucket.get("members"):
        flat.update(members)
    elif other and other.get("members"):
        # A v2.6 client can echo the aggregate after stripping members. Only keep any excess as unattributed.
        known = _sum_counters(other["members"].values(), word)
        extra = {key: value - known.get(key, 0) for key, value in bucket.items()
                 if key != "letters" and value > known.get(key, 0)}
        if word:
            extra.setdefault("count", 0)
            extra["letters"] = {key: value - known.get("letters", {}).get(key, 0)
                                for key, value in bucket.get("letters", {}).items()
                                if value > known.get("letters", {}).get(key, 0)}
        elif extra.get("errors", 0) > extra.get("keystrokes", 0):
            extra["keystrokes"] = extra["errors"]
        if any(extra.values()):
            baseline = other["members"].get(ARCHIVED)
            flat[ARCHIVED] = _bounded_totals([baseline, extra] if baseline else [extra], word)
    else:
        flat[ARCHIVED] = bucket
    return flat


def _merge_replicas(a, b, word=False):
    left = _unfold_replicas(a, b.get(ARCHIVED), word)
    right = _unfold_replicas(b, a.get(ARCHIVED), word)
    return _compact_replicas({key: _max_counter(left.get(key, {}), right.get(key, {}), word)
                              for key in sorted(left.keys() | right.keys())}, word)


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
        result["wrong"] = {key: _merge_replicas(aw.get(key, {}), bw.get(key, {}), True) for key in keys}
    return result


def merge_study(left, right):
    a, b = normalize_study(left), normalize_study(right)
    ab, bb = a["book_progress"], b["book_progress"]
    ad, bd = a["daily_stats"], b["daily_stats"]
    aset, bset = a["settings"], b["settings"]
    ac, bc = a.get("cleared", {}), b.get("cleared", {})
    cleared_terms = ac.keys() | bc.keys()
    if len(cleared_terms) > MAX_WORDS:
        raise ValueError("错词攻克记录已达上限。")
    # Retain both cleared and restored values so an older backup cannot undo either action.
    cleared = {term: max((source[term] for source in (ac, bc) if term in source),
                         key=lambda entry: (entry["at"], entry["value"]))
               for term in sorted(cleared_terms)}
    return {
        "book_progress": {key: _merge_book(ab.get(key, {}), bb.get(key, {}))
                          for key in sorted(ab.keys() | bb.keys())[:MAX_BOOKS]},
        "daily_stats": {day: _merge_replicas(ad.get(day, {}), bd.get(day, {}))
                        for day in sorted(ad.keys() | bd.keys())[-MAX_DAYS:]},
        "settings": {key: max((source[key] for source in (aset, bset) if key in source),
                              key=lambda entry: (entry["at"], entry["value"]))
                     for key in sorted(aset.keys() | bset.keys())},
        **({"cleared": cleared} if cleared else {}),
    }


def word_mistakes(study, book_id, term):
    errors = study["book_progress"].get(book_id, {}).get("wrong", {}).get(word_key(term), {})
    totals = _sum_counters(_unfold_replicas(errors).values(), True)
    wrong_count, pairs = totals.get("count", 0), totals.get("letters", {})
    return {"wrong_count": min(MAX_COUNT, wrong_count), "letter_mistakes": {
        key: min(MAX_COUNT, pairs[key]) for key in sorted(pairs)[:MAX_PAIRS]}}


def project_word(study, row):
    return dict(row, **merge_card_mistakes(row, word_mistakes(study, PERSONAL_BOOK, row["term"])))


def daily_summary(study, days=7, today=None):
    today = today or date.today()
    start = (today - timedelta(days=days - 1)).isoformat()
    finish = today.isoformat()
    metrics = dict.fromkeys(DAILY_METRICS, 0)
    for day, replicas in study["daily_stats"].items():
        if start <= day <= finish:
            for counters in _unfold_replicas(replicas).values():
                for key in DAILY_METRICS:
                    metrics[key] += counters.get(key, 0)
    return dict(metrics, **score(metrics))


def study_streak(study, today=None):
    today = today or date.today()
    if today < date(1970, 1, 1):
        return 0

    def active(day):
        replicas = study["daily_stats"].get(day.isoformat(), {})
        return any(row.get("keystrokes") or row.get("words") or row.get("reviews")
                   for row in _unfold_replicas(replicas).values())

    one_day = timedelta(days=1)
    day = today if active(today) else today - one_day
    streak = 0
    while active(day):
        streak += 1
        day -= one_day
    return streak


def goal_calendar(study, days, today=None):
    today = today or date.today()
    goal = study["settings"].get("daily_goal", {}).get("value", SETTINGS["daily_goal"])
    entries = []
    attained = active = longest = consecutive = current = 0
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        totals = _sum_counters(_unfold_replicas(study["daily_stats"].get(day.isoformat(), {})).values(), False)
        words = totals.get("words", 0) + totals.get("reviews", 0)
        status = "met" if words >= goal else "active" if words or totals.get("keystrokes") or totals.get("reviews") else "none"
        active += status != "none"
        if offset == 0:
            current = consecutive
        consecutive = consecutive + 1 if status == "met" else 0
        attained += status == "met"
        longest = max(longest, consecutive)
        entries.append({"day": day.isoformat(), "words": words, "status": status})
    return {"entries": entries, "goal": goal, "attained": attained, "active": active,
            "rate": (200 * attained + days) // (2 * days) if days else 0, "current": consecutive or current,
            "longest": longest}


REPORT_METRICS = ("words", "reviews", "goal_days", "focus_minutes", "resolved_questions", "compositions")


def period_report(study, days=7, today=None, *, mastery=(), compositions=()):
    if days not in (7, 30):
        raise ValueError("请选择近 7 天或近 30 天。")
    today = today or date.today()

    def day_for(stamp):
        if not stamp:
            return ""
        try:
            if isinstance(stamp, str):
                dt = datetime.fromisoformat(stamp)
                return (dt.astimezone() if dt.tzinfo else dt).date().isoformat()
            return datetime.fromtimestamp(stamp).date().isoformat()
        except (ValueError, OverflowError, OSError):
            return ""

    def latest(rows, key, rank):
        result = {}
        for row in rows:
            identifier = key(row)
            previous = result.get(identifier)
            if previous is None or rank(row) > rank(previous):
                result[identifier] = row
        return result.values()

    resolutions = latest(mastery, lambda row: row["uid"], lambda row: (row["updated_at"], row["resolved"]))
    submitted = latest(compositions, lambda row: (row["paper_key"], row["uid"]), lambda row: row.get("completed_at") or 0)

    def collect(end_offset):
        start = (today + timedelta(days=end_offset - days + 1)).isoformat()
        end = (today + timedelta(days=end_offset)).isoformat()
        output = dict.fromkeys(REPORT_METRICS, 0)
        missed = Counter()
        goal = study["settings"].get("daily_goal", {}).get("value", SETTINGS["daily_goal"])
        for day, replicas in study["daily_stats"].items():
            if not start <= day <= end:
                continue
            counts = _sum_counters(_unfold_replicas(replicas).values(), False)
            for metric in ("words", "reviews", "focus_minutes"):
                output[metric] += counts.get(metric, 0)
            output["goal_days"] += counts.get("words", 0) + counts.get("reviews", 0) >= goal
            for letter in LETTERS:
                if count := counts.get("missed_" + letter):
                    missed[letter] += count
        output["resolved_questions"] = sum(bool(row["resolved"] and start <= day_for(row["updated_at"]) <= end)
                                           for row in resolutions)
        output["compositions"] = sum(start <= day_for(row.get("completed_at")) <= end for row in submitted)
        top_letters = [list(item) for item in sorted(missed.items(), key=lambda item: (-item[1], item[0]))[:5]]
        return {"start": start, "end": end, **output, "top_letters": top_letters}, missed

    current, _ = collect(0)
    previous, missed_before = collect(-days)
    delta = {key: current[key] - previous[key] for key in REPORT_METRICS}
    delta["top_letters"] = [[letter, count - missed_before[letter]] for letter, count in current["top_letters"]]
    return {"days": days, "current": current, "previous": previous, "delta": delta}


def spelling_days(study, days, today=None):
    today = today or date.today()
    dates = [today - timedelta(days=offset) for offset in range(days - 1, -1, -1)]
    return [(day, sum(row.get("keystrokes", 0) for row in
                      _unfold_replicas(study["daily_stats"].get(day.isoformat(), {})).values())) for day in dates]


def all_missed_letters(study):
    counts = Counter()
    for book in study["book_progress"].values():
        for replicas in book.get("wrong", {}).values():
            for row in _unfold_replicas(replicas).values():
                for pair, hits in row.get("letters", {}).items():
                    if pair[0].isascii() and pair[0].isalpha():
                        counts[pair[0].upper()] += hits
    return dict(counts)


def top_missed_letters(study, limit=5):
    return sorted(all_missed_letters(study).items(), key=lambda item: (-item[1], item[0]))[:limit]


def error_word_order(row):
    # UTF-16 code unit order matches the Web client's term tie-breaker.
    return row["cleared"], -row["wrong_count"], word_key(row["term"]).encode("utf-16-be", errors="surrogatepass")


def error_words(study, personal_rows=(), loaded_books=None):
    loaded = loaded_books or {}
    meta_by_key = {}
    for rows in loaded.values():
        for row in rows:
            key = word_key(row["term"])
            if key not in meta_by_key or (not meta_by_key[key].get("meaning") and row.get("meaning")):
                meta_by_key[key] = row
    entries = {}
    for row in personal_rows:
        projected = project_word(study, row)
        key = word_key(projected["term"])
        meta_by_key[key] = projected
        if projected.get("wrong_count", 0) > 0:
            entries[key] = dict(projected)
    for book_id, book in study["book_progress"].items():
        book_rows = {word_key(r["term"]): r for r in loaded.get(book_id, ())}
        for term_key in book.get("wrong", {}):
            mistakes = word_mistakes(study, book_id, term_key)
            if not mistakes["wrong_count"]:
                continue
            base = book_rows.get(term_key) or meta_by_key.get(term_key) or {"term": term_key, "meaning": ""}
            if term_key not in entries:
                entries[term_key] = dict(base, **mistakes)
            elif book_id != PERSONAL_BOOK:
                existing = entries[term_key]
                merged_letters = dict(existing.get("letter_mistakes", {}))
                for pair, hits in mistakes["letter_mistakes"].items():
                    merged_letters[pair] = min(MAX_COUNT, merged_letters.get(pair, 0) + hits)
                existing["wrong_count"] = min(MAX_COUNT, existing.get("wrong_count", 0) + mistakes["wrong_count"])
                existing["letter_mistakes"] = {k: merged_letters[k] for k in sorted(merged_letters)[:MAX_PAIRS]}
    cleared = study.get("cleared", {})
    for term, row in entries.items():
        row["cleared"] = cleared.get(term, {}).get("value", False)
    return sorted(entries.values(), key=error_word_order)


def _set_cleared(study, term, value):
    key = word_key(term)
    cleared = study.get("cleared", {})
    previous = cleared.get(key, {})
    if not _valid_term(key) or type(value) is not bool or previous.get("value", False) == value:
        return study
    if not previous and len(cleared) >= MAX_WORDS:
        raise ValueError("错词攻克记录已达上限。")
    stamp = min(MAX_TIMESTAMP, max(milliseconds(), previous.get("at", 0) + 1))
    return dict(study, cleared={**cleared, key: {"value": value, "at": stamp}})


class VocabStudy:
    def __init__(self, profile):
        self.path = profile / "vocab_progress.json"
        raw = _object(read_json(self.path, {}))
        device = raw.get("device", "")
        self.device = device if isinstance(device, str) and device != ARCHIVED and REPLICA.fullmatch(device) else uuid4().hex[:16]
        self.mirror = saved_mirror(raw.get("mirror"))
        self.data = normalize_study(raw)
        if raw.get("mirror", "") != self.mirror:
            try:
                self.commit(self.data)
            except OSError:
                pass

    def commit(self, data, mirror=None):
        if mirror is None:
            mirror = self.mirror
        else:
            directory, single = parse_mirror(mirror)
            mirror = self.mirror if single else directory
        write_json(self.path, dict(data, device=self.device, mirror=mirror))
        self.data, self.mirror = data, mirror

    def setting(self, key):
        return self.data["settings"].get(key, {}).get("value", SETTINGS[key])

    def set_setting(self, key, value):
        self.set_settings({key: value})

    def set_cleared(self, term, value):
        fresh = _set_cleared(self.data, term, value)
        if fresh is not self.data:
            self.commit(fresh)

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

    def record(self, book_id, row=None, learned=False, pair="", delta=None, *, mastered=False, missed=False):
        fresh = self.data
        if row and (pair or missed or (learned and book_id != PERSONAL_BOOK)):
            book = self.book(book_id).copy()
            key = word_key(row["term"])
            if learned and book_id != PERSONAL_BOOK:
                book["learned"] = sorted(set(book.get("learned", ())) | {key})
            if pair or missed:
                wrong = book.get("wrong", {}).copy()
                replicas = _unfold_replicas(wrong.get(key, {}))
                if not replicas and book_id == PERSONAL_BOOK:
                    old = card_mistakes(row)
                    if old:
                        replicas["legacy"] = {"count": old.get("wrong_count", 0), "letters": old.get("letter_mistakes", {})}
                ours = replicas.get(self.device, {})
                letters = dict(ours.get("letters", {}))
                if pair:
                    letters[pair] = min(MAX_COUNT, letters.get(pair, 0) + 1)
                replicas[self.device] = {"count": min(MAX_COUNT, ours.get("count", 0) + 1),
                                         "letters": {key: letters[key] for key in sorted(letters)[:MAX_PAIRS]}}
                wrong[key] = _compact_replicas(replicas, True)
                book["wrong"] = wrong
            fresh = self._book_change(book_id, book)
        missed_letter = "missed_" + pair[0].upper() if pair and pair[0].upper() in LETTERS else ""
        delta = delta or {}
        if missed_letter or any(delta.values()):
            daily = self.data["daily_stats"].copy()
            today = date.today().isoformat()
            replicas = _unfold_replicas(daily.get(today, {}))
            ours = replicas.get(self.device, {})
            metrics = {key: min(MAX_COUNT, ours.get(key, 0) + delta.get(key, 0) + (key == missed_letter))
                       for key in DAILY_COUNTERS}
            replicas[self.device] = {key: value for key, value in metrics.items() if value}
            daily[today] = _compact_replicas(replicas, False)
            fresh = dict(fresh, daily_stats={key: daily[key] for key in sorted(daily)[-MAX_DAYS:]})
        if row and (mastered or missed):
            fresh = _set_cleared(fresh, row["term"], mastered and not missed)
        if fresh != self.data:
            self.commit(fresh)
