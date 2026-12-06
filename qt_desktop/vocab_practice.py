"""Keyboard input, masking, and scoring shared in behavior with web/vocab-core.js."""
from datetime import datetime, timedelta
import math
import re
import time
import unicodedata
from urllib.parse import urlencode

MASKS = {
    "hideAll": "全部隐藏",
    "hideVowel": "隐藏元音",
    "hideConsonant": "隐藏辅音",
    "randomHide": "随机隐藏一半",
}
WRONG_DELAY = 300
CORRECT_DELAY = 420
SRS_INTERVALS = (1, 3, 7, 14, 30)
SRS_RESET_ERRORS = 2
METRICS = ("keystrokes", "errors", "words", "rounds", "elapsed_ms")
ALPHABET = re.compile(r"[a-z]", re.IGNORECASE | re.ASCII)
ASCII_INPUT = re.compile(r"[ -~]+", re.ASCII)


def srs_forecast(cards, now_seconds=None):
    now = time.time() if now_seconds is None else float(now_seconds)
    base = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    days = [{"day": (base + timedelta(days=offset)).date().isoformat(), "count": 0} for offset in range(7)]
    tomorrow_sec = (base + timedelta(days=1)).timestamp()
    result = {"total": 0, "new": 0, "learning": 0, "familiar": 0, "mastered": 0, "due_today": 0, "next_7_days": days}
    for card in cards or ():
        result["total"] += 1
        stage = max(0, int(card.get("stage") or 0))
        if stage == 0:
            result["new"] += 1
        elif stage <= 2:
            result["learning"] += 1
        elif stage <= 4:
            result["familiar"] += 1
        else:
            result["mastered"] += 1
        due = float(card.get("due") or 0)
        if due < tomorrow_sec:
            result["due_today"] += 1
            days[0]["count"] += 1
        else:
            offset = (datetime.fromtimestamp(due).date() - base.date()).days
            if 1 <= offset < 7:
                days[offset]["count"] += 1
    return result


def speech_term(term):
    term = unicodedata.normalize("NFKC", term).translate(str.maketrans("’‘‐‑‒–—", "''-----"))
    term = re.sub(r"\([^()]*\)|\[[^\[\]]*\]", " ", term)
    parts = [re.sub(r"^[\W_]+|[\W_]+$", "", part.replace("&", " and "))
             for part in term.split("/")]
    return next((" ".join(part.split()) for part in parts if any(c.isalpha() for c in part)), "")


def pronunciation_url(term, accent):
    return "https://dict.youdao.com/dictvoice?" + urlencode({"audio": term, "type": 1 if accent == "uk" else 2})


def spelling_answer(term):
    decomposed = unicodedata.normalize("NFKD", speech_term(term))
    return " ".join(re.sub(r"[^A-Za-z0-9 '\-]", "", decomposed).split())


def _cloze_forms(word):
    if not re.fullmatch(r"[a-z]{2,}", word):
        return [word]
    plural = word + ("es" if re.search(r"(?:s|x|z|ch|sh|o)$", word) else "s")
    forms = {word, plural, word + "ed", word + "ing"}
    if re.search(r"[^aeiou]y$", word):
        forms = {word, word[:-1] + "ies", word[:-1] + "ied", word + "ing"}
    if word.endswith("e"):
        forms.discard(word + "ed")
        forms.add(word + "d")
        forms.add(word[:-1] + "ing")
    if re.search(r"[^aeiou][aeiou][bdgmnprt]$", word):
        forms.update((word + word[-1] + "ed", word + word[-1] + "ing"))
    return sorted(forms, key=lambda form: (-len(form), form))


def cloze_parts(sentence, term):
    """Return alternating literal and matched spans, preserving the original text."""
    target = unicodedata.normalize("NFKC", term).translate(str.maketrans("’‘‐‑‒–—", "''-----"))
    words = re.split(r"[ \t\r\n\f\v]+", target.strip(" \t\r\n\f\v"))
    if not words[0]:
        return [sentence]
    patterns = []
    for index in dict.fromkeys((0, len(words) - 1)):
        tokens = []
        for position, word in enumerate(words):
            forms = _cloze_forms(word.lower()) if position == index and word.isascii() else [word]
            escaped = [re.sub(r"[A-Za-z]", lambda match: f"[{match[0].lower()}{match[0].upper()}]", re.escape(form))
                       .replace("'", "['’‘]").replace(r"\-", "[-‐‑‒–—]") for form in forms]
            tokens.append("(?:" + "|".join(escaped) + ")")
        patterns.append(r"[ \t\r\n\f\v]+".join(tokens))
    regex = r"(?<!\w)(" + "|".join(patterns) + r")(?!\w)"
    return re.split(regex, sentence)


def cloze_sentence(sentence, term):
    return "".join("________" if index % 2 else part for index, part in enumerate(cloze_parts(sentence, term)))


def _stable_hash(text):
    value = 2166136261
    for char in text:
        value = ((value ^ ord(char)) * 16777619) & 0xffffffff
    return value


def masked_letters(answer, mask):
    if mask == "hideAll":
        return {index for index, char in enumerate(answer) if char != " "}
    letters = {index for index, char in enumerate(answer) if ALPHABET.fullmatch(char)}
    if mask == "randomHide":
        return set(sorted(letters, key=lambda index: (_stable_hash(f"{index}:{answer.lower()}"), index))[
            : (len(letters) + 1) // 2])
    if mask in {"hideVowel", "hideConsonant"}:
        return {index for index in letters if (answer[index].lower() in "aeiou") == (mask == "hideVowel")}
    return set()


def meaning_choices(card, pool, rng=None):
    from random import sample, shuffle
    select = rng.sample if rng else sample
    reorder = rng.shuffle if rng else shuffle
    correct = (card.get("meaning") or "").strip()
    if not correct:
        return []
    seen = {" ".join(correct.split()).lower()}
    others = []
    for row in pool:
        meaning = (row.get("meaning") or "").strip()
        key = " ".join(meaning.split()).lower()
        if key and key not in seen:
            seen.add(key)
            others.append(meaning)
    answer = [correct, *select(others, min(3, len(others)))]
    reorder(answer)
    return answer


def quick_schedule(card, grade, now):
    stage = card.get("stage", 0)
    if grade == "known":
        return {"stage": min(stage + 1, 4), "due": now + SRS_INTERVALS[stage] * 86400}
    if grade == "fuzzy":
        return {"stage": stage, "due": now + 86400}
    return {"stage": 0, "due": now + 600}


def score(metrics):
    keys, errors, elapsed = (metrics[key] for key in ("keystrokes", "errors", "elapsed_ms"))
    correct = max(0, keys - errors)
    return {
        "accuracy": math.floor(100 * correct / keys + 0.5) if keys else None,
        "wpm": math.floor(12000 * correct / elapsed + 0.5) if elapsed else 0,
    }


class SpellingRound:
    def __init__(self, rows, ignore_case=True, clock=time.monotonic, loop_times=1, *, mastery=False):
        targets = [(row, spelling_answer(row["term"])) for row in rows]
        self.cards = [(row, answer) for row, answer in targets if ALPHABET.search(answer)]
        self.ignore_case = ignore_case
        self.clock = clock
        self.loop_times = loop_times if loop_times in (0, 1, 3, 5) else 1
        self.loop_count = 1
        self.mastery = mastery
        self.clean_streak = self.attempt_start_errors = 0
        self.started = None
        self.ended = None
        self.paused = None
        self.pause_time = 0
        self.index = 0
        self.typed = ""
        self.bad_key = ""
        self.phase = "typing" if self.cards else "finished"
        self.mistakes = {}
        self.completed = set()
        self.word_errors = 0
        self.skipped = 0
        self.totals = dict.fromkeys(METRICS, 0)
        self.reported = self.totals.copy()

    @property
    def current(self):
        return self.cards[self.index][0] if self.index < len(self.cards) else None

    @property
    def prev_card(self):
        return self.cards[self.index - 1][0] if 0 < self.index <= len(self.cards) else None

    @property
    def next_card(self):
        return self.cards[self.index + 1][0] if self.index + 1 < len(self.cards) else None

    @property
    def answer(self):
        return self.cards[self.index][1] if self.index < len(self.cards) else ""

    @property
    def wrong_words(self):
        return [self.cards[index][0] for index in self.mistakes]

    @property
    def wrong_details(self):
        return [(self.cards[index][0], sum(pairs.values()), pairs) for index, pairs in self.mistakes.items()]

    def input(self, text):
        if self.phase != "typing" or not text:
            return "ignored", ""
        if not text.isascii():
            return "ime", ""
        if not ASCII_INPUT.fullmatch(text):
            return "ignored", ""
        self.resume()
        if self.started is None:
            self.started = self.clock()
        for key in text:
            outcome, pair = self._input_key(key)
            if outcome != "typing":
                return outcome, pair
        return "typing", ""

    def _input_key(self, key):
        self.totals["keystrokes"] += 1
        expected = self.answer[len(self.typed)]
        match = key.lower() == expected.lower() if self.ignore_case else key == expected
        if not match:
            self.bad_key = key
            self.phase = "wrong"
            self.word_errors += 1
            self.clean_streak = 0
            pair = f"{expected}>{key}"
            pairs = self.mistakes.setdefault(self.index, {})
            pairs[pair] = pairs.get(pair, 0) + 1
            self.totals["errors"] += 1
            return "wrong", pair
        self.typed += key
        if len(self.typed) == len(self.answer):
            self.phase = "correct"
            if self.mastery:
                self.clean_streak = self.clean_streak + 1 if self.word_errors == self.attempt_start_errors else 0
            self.completed.add(self.index)
            self.totals["words"] += 1
        return self.phase, ""

    def backspace(self):
        if self.phase == "typing":
            self.typed = self.typed[:-1]

    def retry(self):
        if self.phase == "wrong":
            self.typed = self.bad_key = ""
            self.phase = "typing"

    def set_loop_times(self, times):
        if times in (0, 1, 3, 5):
            self.loop_times = times
            if times and self.loop_count > times:
                self.loop_count = times

    def jump(self, index):
        if not self.cards or index < 0 or index >= len(self.cards):
            return False
        self.index = index
        self.loop_count = 1
        self.typed = self.bad_key = ""
        self.word_errors = self.clean_streak = self.attempt_start_errors = 0
        self.ended = None
        self.phase = "typing"
        return True

    def advance(self, skip=False):
        if self.phase == "finished" or (self.phase != "correct" and not skip):
            return
        repeat = self.clean_streak < 2 if self.mastery else self.loop_times == 0 or self.loop_count < self.loop_times
        if not skip and self.phase == "correct" and repeat:
            self.loop_count += 1
            self.attempt_start_errors = self.word_errors
            self.typed = self.bad_key = ""
            self.phase = "typing"
            return
        self.skipped += self.phase != "correct" or (self.mastery and self.clean_streak < 2)
        self.index += 1
        self.loop_count = 1
        self.typed = self.bad_key = ""
        self.word_errors = self.clean_streak = self.attempt_start_errors = 0
        self.phase = "typing" if self.index < len(self.cards) else "finished"
        if self.phase == "finished":
            self.ended = self.paused if self.paused is not None else self.clock()
            self.paused = None
            self.totals["rounds"] += 1

    def pause(self):
        if self.started is not None and self.ended is None and self.paused is None:
            self.paused = self.clock()

    def resume(self):
        if self.paused is not None:
            self.pause_time += self.clock() - self.paused
            self.paused = None

    def metrics(self):
        end = self.ended if self.ended is not None else self.paused if self.paused is not None else self.clock()
        elapsed = end - self.started - self.pause_time if self.started is not None else 0
        return dict(self.totals, elapsed_ms=max(0, math.floor(elapsed * 1000 + 0.5)))

    def take_delta(self):
        totals = self.metrics()
        delta = {key: totals[key] - self.reported[key] for key in METRICS}
        self.reported = totals
        return delta
