// Vocabulary data and keyboard practice. Keep the rules aligned with qt_desktop/vocab_practice.py.
(function (root) {
  "use strict";

  const CHAPTER_SIZE = 20;
  const MAX_WORDS = 30000;
  const MAX_DICT_BYTES = 12 * 1024 * 1024;
  const MASKS = {
    hideAll: "全部隐藏",
    hideVowel: "隐藏元音",
    hideConsonant: "隐藏辅音",
    randomHide: "随机隐藏一半",
  };
  const METRICS = ["keystrokes", "errors", "words", "rounds", "elapsed_ms"];
  const SRS_INTERVALS = [1, 3, 7, 14, 30];
  const SRS_RESET_ERRORS = 2;
  const WRONG_DELAY = 300;
  const CORRECT_DELAY = 420;
  const ALPHABET = /[a-z]/i;

  const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
  const validBookId = (value) => typeof value === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(value);
  const wordKey = (word) => word.trim().toLowerCase();

  function textField(value, limit) {
    if (typeof value !== "string") return "";
    return Array.from(value.trim().replace(/[\uD800-\uDFFF]/gu, "")).slice(0, limit).join("");
  }

  function normalizeWord(row, bookId) {
    if (!isObject(row)) return null;
    const term = [row.term, row.name, row.Term].find((value) => typeof value === "string" && value.trim());
    if (!term) return null;
    const clean = term.trim();
    if (Array.from(clean).length > 160 || !ALPHABET.test(clean) || /[\x00-\x1f\x7f-\x9f\uD800-\uDFFF]/u.test(clean)) return null;
    let meaning = row.meaning !== undefined ? row.meaning : row.Meaning !== undefined ? row.Meaning : row.trans;
    if (Array.isArray(meaning)) meaning = meaning.filter((part) => typeof part === "string" && part.trim()).map((part) => part.trim()).join("；");
    const entry = { term: clean, meaning: textField(meaning, 3000) };
    for (const key of ["usphone", "ukphone"]) {
      const value = textField(row[key], 160);
      if (value) entry[key] = value;
    }
    if (validBookId(bookId || row.book_id)) entry.book_id = bookId || row.book_id;
    return entry;
  }

  function dictionaryWords(raw, bookId) {
    const rows = isObject(raw) ? raw.vocabulary : raw;
    if (!Array.isArray(rows) || !rows.length || rows.length > MAX_WORDS) {
      throw new Error("词书应为含 1 至 30,000 条词汇的 JSON 数组。");
    }
    const words = rows.map((row) => normalizeWord(row, bookId)).filter(Boolean);
    if (!words.length) throw new Error("词书中没有可练习的英文词条，请检查 name 或 term 字段。");
    return words;
  }

  function chapterCount(words) {
    return Math.ceil(words.length / CHAPTER_SIZE);
  }

  function chapterWords(words, number) {
    const start = (number - 1) * CHAPTER_SIZE;
    return Number.isInteger(number) && number >= 1 && number <= chapterCount(words)
      ? words.slice(start, start + CHAPTER_SIZE) : [];
  }

  function sourceUrls(book, mirror) {
    const original = new URL(book.url);
    const filename = original.pathname.split("/").pop();
    if (!mirror) {
      const version = original.pathname.split("/")[3];
      return [book.url, "https://cdn.jsdelivr.net/gh/RealKai42/qwerty-learner@" + version + "/public/dicts/" + filename];
    }
    const url = new URL(mirror);
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password || url.hash || /\s/.test(mirror)) {
      throw new Error("镜像地址需为不含账号密码或锚点的 HTTP(S) URL。");
    }
    if (!/\.json$/i.test(url.pathname)) url.pathname = url.pathname.replace(/\/+$/, "") + "/" + filename;
    return [url.href];
  }

  function canonicalBook(words) {
    return JSON.stringify(words.map((row) => ["term", "meaning", "usphone", "ukphone"].map((key) => row[key] || "")));
  }

  function speechTerm(term) {
    const punctuation = { "’": "'", "‘": "'", "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-" };
    const cleaned = term.normalize("NFKC").replace(/[’‘‐‑‒–—]/g, (char) => punctuation[char])
      .replace(/\([^()]*\)|\[[^\[\]]*\]/g, " ");
    for (const part of cleaned.split("/")) {
      const spoken = part.replace(/&/g, " and ").replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "").replace(/\s+/g, " ");
      if (/\p{L}/u.test(spoken)) return spoken;
    }
    return "";
  }

  function pronunciationUrl(term, accent) {
    const query = new URLSearchParams({ audio: term, type: accent === "uk" ? "1" : "2" });
    return "https://dict.youdao.com/dictvoice?" + query.toString();
  }

  function spellingAnswer(term) {
    return speechTerm(term).normalize("NFKD").replace(/[^A-Za-z0-9 '\-]/g, "").replace(/ +/g, " ").trim();
  }

  function stableHash(text) {
    let value = 2166136261;
    for (const letter of text) value = Math.imul(value ^ letter.charCodeAt(0), 16777619) >>> 0;
    return value;
  }

  function maskedLetters(answer, mask) {
    if (mask === "hideAll") {
      return new Set(Array.from(answer, (char, index) => char === " " ? -1 : index).filter((index) => index >= 0));
    }
    const letters = Array.from(answer, (letter, index) => ALPHABET.test(letter) ? index : -1).filter((index) => index >= 0);
    if (mask === "randomHide") {
      const term = answer.toLowerCase();
      letters.sort((a, b) => stableHash(a + ":" + term) - stableHash(b + ":" + term) || a - b);
      return new Set(letters.slice(0, Math.ceil(letters.length / 2)));
    }
    if (mask === "hideVowel" || mask === "hideConsonant") {
      return new Set(letters.filter((index) => /[aeiou]/i.test(answer[index]) === (mask === "hideVowel")));
    }
    return new Set();
  }

  function emptyMetrics() {
    return { keystrokes: 0, errors: 0, words: 0, rounds: 0, elapsed_ms: 0 };
  }

  function score(metrics) {
    const correct = Math.max(0, metrics.keystrokes - metrics.errors);
    return {
      accuracy: metrics.keystrokes ? Math.round(100 * correct / metrics.keystrokes) : null,
      wpm: metrics.elapsed_ms ? Math.round(12000 * correct / metrics.elapsed_ms) : 0,
    };
  }

  function rateSpelling(card, known, now) {
    const stage = Math.min(4, Math.max(0, Math.trunc(Number(card.stage) || 0)));
    card.stage = known ? Math.min(stage + 1, 4) : 0;
    card.due = now + (known ? SRS_INTERVALS[stage] * 86400 : 600);
    card.reviewed_at = now;
    card.updated_at = now;
  }

  class SpellingRound {
    constructor(rows, ignoreCase = true, clock = () => performance.now()) {
      this.cards = rows.map((row) => ({ row, answer: spellingAnswer(row.term) }))
        .filter((target) => ALPHABET.test(target.answer));
      this.ignoreCase = ignoreCase;
      this.clock = clock;
      this.started = null;
      this.ended = null;
      this.paused = null;
      this.pauseTime = 0;
      this.index = 0;
      this.typed = "";
      this.badKey = "";
      this.phase = this.cards.length ? "typing" : "finished";
      this.mistakes = new Map();
      this.wordErrors = 0;
      this.skipped = 0;
      this.totals = emptyMetrics();
      this.reported = emptyMetrics();
    }

    get current() { return this.cards[this.index] ? this.cards[this.index].row : null; }
    get answer() { return this.cards[this.index] ? this.cards[this.index].answer : ""; }
    get wrongWords() { return Array.from(this.mistakes.keys(), (index) => this.cards[index].row); }
    get wrongDetails() {
      return Array.from(this.mistakes, ([index, letters]) => ({
        row: this.cards[index].row,
        count: Object.values(letters).reduce((sum, count) => sum + count, 0),
        letters,
      }));
    }

    input(key) {
      if (this.phase !== "typing" || !key) return { type: "ignored" };
      if (!/^[ -~]$/.test(key)) return { type: "ime" };
      if (this.started === null) this.started = this.clock();
      this.totals.keystrokes += 1;
      const expected = this.answer[this.typed.length];
      if (!(this.ignoreCase ? key.toLowerCase() === expected.toLowerCase() : key === expected)) {
        this.badKey = key;
        this.phase = "wrong";
        this.wordErrors += 1;
        const pair = expected + ">" + key;
        const letters = this.mistakes.get(this.index) || {};
        letters[pair] = (letters[pair] || 0) + 1;
        this.mistakes.set(this.index, letters);
        this.totals.errors += 1;
        return { type: "wrong", pair };
      }
      this.typed += key;
      if (this.typed.length === this.answer.length) {
        this.phase = "correct";
        this.totals.words += 1;
      }
      return { type: this.phase };
    }

    backspace() {
      if (this.phase === "typing") this.typed = this.typed.slice(0, -1);
    }

    retry() {
      if (this.phase === "wrong") {
        this.typed = this.badKey = "";
        this.phase = "typing";
      }
    }

    advance(skip = false) {
      if (this.phase === "finished" || (this.phase !== "correct" && !skip)) return;
      if (this.phase !== "correct") this.skipped += 1;
      this.index += 1;
      this.typed = this.badKey = "";
      this.wordErrors = 0;
      this.phase = this.index < this.cards.length ? "typing" : "finished";
      if (this.phase === "finished") {
        this.ended = this.clock();
        this.totals.rounds += 1;
      }
    }

    pause() {
      if (this.started !== null && this.ended === null && this.paused === null) this.paused = this.clock();
    }

    resume() {
      if (this.paused !== null) {
        this.pauseTime += this.clock() - this.paused;
        this.paused = null;
      }
    }

    metrics() {
      const end = this.ended !== null ? this.ended : this.paused !== null ? this.paused : this.clock();
      const elapsed = this.started === null ? 0 : end - this.started - this.pauseTime;
      return { ...this.totals, elapsed_ms: Math.max(0, Math.round(elapsed)) };
    }

    takeDelta() {
      const totals = this.metrics();
      const delta = emptyMetrics();
      METRICS.forEach((key) => { delta[key] = totals[key] - this.reported[key]; });
      this.reported = totals;
      return delta;
    }
  }

  root.VerbaVocabCore = {
    CHAPTER_SIZE, MAX_WORDS, MAX_DICT_BYTES, MASKS, METRICS, WRONG_DELAY, CORRECT_DELAY, SRS_RESET_ERRORS,
    isObject, validBookId, wordKey, textField, normalizeWord, dictionaryWords, chapterCount, chapterWords,
    sourceUrls, canonicalBook, speechTerm, pronunciationUrl, spellingAnswer, maskedLetters,
    emptyMetrics, score, rateSpelling, SpellingRound,
  };
})(typeof window !== "undefined" ? window : globalThis);
