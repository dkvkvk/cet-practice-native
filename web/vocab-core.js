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

  function damerauDistance(a, b) {
    const size = a.length + b.length;
    const rows = [[size, ...Array(b.length + 1).fill(size)]];
    for (let i = 0; i <= a.length; i++) rows.push([size, i]);
    for (let j = 0; j <= b.length; j++) rows[1][j + 1] = j;
    const last = new Map();
    for (let i = 1; i <= a.length; i++) {
      let match = 0;
      for (let j = 1; j <= b.length; j++) {
        const priorI = last.get(b[j - 1]) || 0, priorJ = match;
        const cost = Number(a[i - 1] !== b[j - 1]);
        if (!cost) match = j;
        rows[i + 1][j + 1] = Math.min(rows[i][j] + cost, rows[i + 1][j] + 1, rows[i][j + 1] + 1,
          rows[priorI][priorJ] + (i - priorI - 1) + 1 + (j - priorJ - 1));
      }
      last.set(a[i - 1], i);
    }
    return rows[a.length + 1][b.length + 1];
  }

  function spellingDifference(expected, attempted, { ignoreCase = true, partial = false } = {}) {
    const same = (a, b) => ignoreCase ? a.toLowerCase() === b.toLowerCase() : a === b;
    const cells = Array.from({ length: expected.length + 1 }, () => []);
    for (let i = 0; i <= expected.length; i++) {
      for (let j = 0; j <= attempted.length; j++) {
        if (!i && !j) { cells[i][j] = { cost: 0 }; continue; }
        const options = [];
        if (i && j) {
          const equal = same(expected[i - 1], attempted[j - 1]);
          options.push([i - 1, j - 1, equal ? "match" : "replace", Number(!equal)]);
        }
        if (i > 1 && j > 1 && same(expected[i - 2], attempted[j - 1]) && same(expected[i - 1], attempted[j - 2])) {
          options.push([i - 2, j - 2, "swap", 1]);
        }
        if (i) options.push([i - 1, j, "missing", 1]);
        if (j) options.push([i, j - 1, "extra", 1]);
        cells[i][j] = options.reduce((best, [x, y, kind, cost]) => {
          const total = cells[x][y].cost + cost;
          return !best || total < best.cost ? { x, y, kind, cost: total } : best;
        }, null);
      }
    }
    let j = attempted.length;
    let i = partial ? Math.min(j, expected.length) : expected.length;
    if (partial) {
      for (const candidate of [i + 1, i - 1]) {
        if (cells[candidate]?.[j].cost < cells[i][j].cost) i = candidate;
      }
    }
    const result = [];
    while (i || j) {
      const { x, y, kind } = cells[i][j];
      result.push({ kind, expected: expected.slice(x, i), attempted: attempted.slice(y, j) });
      [i, j] = [x, y];
    }
    return result.reverse();
  }

  function asciiLetters(word) {
    let mask = 0;
    for (let i = 0; i < word.length; i++) mask |= 1 << (word.charCodeAt(i) - 97);
    return mask;
  }

  function moreLetters(mask, limit) {
    while (mask && limit-- > 0) mask &= mask - 1;
    return mask !== 0;
  }

  function shapeIndex(pool) {
    const lengths = new Map();
    for (const row of pool) {
      if (typeof row?.term !== "string") continue;
      const key = wordKey(row.term);
      if (!/^[a-z]+$/.test(key)) continue;
      if (!lengths.has(key.length)) lengths.set(key.length, []);
      lengths.get(key.length).push({ row, key, letters: asciiLetters(key) });
    }
    return lengths;
  }

  function similarWords(term, pool, limit = 5) {
    const key = wordKey(term);
    if (!/^[a-z]{3,}$/.test(key) || limit <= 0) return [];
    const maxDistance = key.length === 3 ? 1 : 2;
    const indexed = pool instanceof Map;
    const letters = indexed ? asciiLetters(key) : 0;
    const candidates = indexed ? Array.from({ length: maxDistance * 2 + 1 }, (_, index) =>
      pool.get(key.length - maxDistance + index) || []).flat() : pool;
    const ranked = new Map();
    for (const item of candidates) {
      const row = indexed ? item.row : item;
      if (typeof row?.term !== "string") continue;
      const candidate = indexed ? item.key : wordKey(row.term);
      if (candidate === key) continue;
      if (indexed) {
        // One edit can add or remove at most one distinct letter.
        if (moreLetters(letters & ~item.letters, maxDistance) || moreLetters(item.letters & ~letters, maxDistance)) continue;
      } else if (!/^[a-z]+$/.test(candidate) || Math.abs(candidate.length - key.length) > maxDistance) continue;
      const previous = ranked.get(candidate);
      if (previous) {
        if (!previous.row.meaning && row.meaning) previous.row = row;
        continue;
      }
      let prefix = 0, suffix = 0;
      while (prefix < Math.min(candidate.length, key.length) && candidate[prefix] === key[prefix]) prefix++;
      while (suffix < Math.min(candidate.length, key.length) - prefix && candidate.at(-1 - suffix) === key.at(-1 - suffix)) suffix++;
      const distance = damerauDistance(key.slice(prefix, key.length - suffix), candidate.slice(prefix, candidate.length - suffix));
      if (distance <= maxDistance) ranked.set(candidate, { row, distance, affinity: prefix * 2 + suffix });
    }
    return [...ranked].sort(([a, x], [b, y]) => x.distance - y.distance || y.affinity - x.affinity || (a < b ? -1 : 1))
      .slice(0, limit).map(([, item]) => item.row);
  }

  function textField(value, limit) {
    if (typeof value !== "string") return "";
    return Array.from(value.trim().replace(/[\uD800-\uDFFF]/gu, "")).slice(0, limit).join("");
  }

  function normalizeTags(values, strict = false) {
    const fail = () => { if (strict) throw new Error("标签须为 1–24 字符的文字，每词最多 12 个标签。"); };
    if (!Array.isArray(values)) { fail(); return []; }
    const tags = new Set();
    for (const value of values) {
      const tag = typeof value === "string" ? value.trim() : "";
      if (!tag || Array.from(tag).length > 24 || /[\x00-\x1f\x7f-\x9f\uD800-\uDFFF]/u.test(tag)) fail();
      else tags.add(tag);
    }
    if (tags.size > 12) fail();
    return [...tags].sort().slice(0, 12);
  }

  function mergeTags(left, right) {
    const a = normalizeTags(left.tags);
    const b = normalizeTags(right.tags);
    const time = (row) => Math.min(4102444800, Math.max(0, Number(row.updated_at) || 0));
    const leftAt = time(left), rightAt = time(right);
    if (leftAt !== rightAt) return leftAt > rightAt ? a : b;
    // Deterministic tie breaking, including explicit empty arrays.
    const index = a.findIndex((tag, i) => tag !== b[i]);
    return (index < 0 ? a.length >= b.length : b[index] === undefined || a[index] > b[index]) ? a : b;
  }

  function tagsFromInput(text) {
    const parts = text.match(/(?:\\[,，、\\]|[^,，、])+/g) || [];
    return normalizeTags(parts.map((tag) => tag.replace(/\\([,，、\\])/g, "$1").trim()).filter(Boolean), true);
  }

  function tagsToInput(tags) {
    return (tags || []).map((tag) => tag.replace(/[\\,，、]/g, "\\$&")).join("，");
  }

  function filterByTag(rows, tag) {
    return tag ? rows.filter((row) => (row.tags || []).includes(tag)) : rows;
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
    if (Object.hasOwn(row, "tags")) entry.tags = normalizeTags(row.tags);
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

  function parseWordList(text, extension = "tsv") {
    text = text.replace(/^\uFEFF/, "");
    if (extension === "json") {
      const raw = JSON.parse(text);
      dictionaryWords(raw);
      return isObject(raw) ? raw.vocabulary : raw;
    }
    const delimiter = extension === "csv" ? "," : "\t";
    const words = [];
    let cells = [], value = "", quoted = false;
    const finishRow = () => {
      const [term, meaning, usphone, ukphone] = [...cells, value];
      const header = !words.length && /^(term|name|word)$/i.test(term.trim()) &&
        /^(meaning|trans|definition)$/i.test((meaning || "").trim());
      if (term.trim() && !term.trimStart().startsWith("#") && !header) words.push({ term, meaning, usphone, ukphone });
      if (words.length > MAX_WORDS) throw new Error("词表最多可导入 30,000 条词汇。");
      cells = [];
      value = "";
    };
    for (let i = 0; i < text.length; i += 1) {
      const char = text[i];
      if (quoted) {
        if (char !== '"') value += char;
        else if (text[i + 1] === '"') { value += char; i += 1; }
        else quoted = false;
      } else if (char === '"' && !value) quoted = true;
      else if (char === delimiter) { cells.push(value); value = ""; }
      else if (char === "\r" || char === "\n") {
        finishRow();
        if (char === "\r" && text[i + 1] === "\n") i += 1;
      } else value += char;
    }
    if (quoted) throw new Error("词表中有未闭合的引号。");
    finishRow();
    return words;
  }

  function wordListTsv(rows) {
    const escape = (value = "") => /["\t\r\n]/.test(value) ? '"' + value.replace(/"/g, '""') + '"' : value;
    return rows.map((row) => [row.term, row.meaning, row.usphone, row.ukphone].map(escape).join("\t")).join("\r\n");
  }

  function chapterCount(words) {
    return Math.ceil(words.length / CHAPTER_SIZE);
  }

  function chapterWords(words, number) {
    const start = (number - 1) * CHAPTER_SIZE;
    return Number.isInteger(number) && number >= 1 && number <= chapterCount(words)
      ? words.slice(start, start + CHAPTER_SIZE) : [];
  }

  function parseMirror(value) {
    value = value.trim();
    if (!value) return { directory: "", single: "" };
    if (value.length > 2048) throw new Error("镜像地址过长。");
    try {
      const url = new URL(value);
      if (!["https:", "http:"].includes(url.protocol) || !/^https?:\/\//i.test(value) ||
          url.username || url.password || /[\s#\\]/.test(value) || url.port === "0") throw new Error();
      return /\.json\/*$/i.test(decodeURIComponent(url.pathname))
        ? { directory: "", single: url.href } : { directory: url.href, single: "" };
    } catch {
      throw new Error("镜像地址需为不含账号密码或锚点的 HTTP(S) URL。");
    }
  }

  function sourceUrls(book, mirror) {
    const original = new URL(book.url);
    const filename = original.pathname.split("/").pop();
    const { directory, single } = parseMirror(mirror || "");
    if (!directory && !single) {
      const version = original.pathname.split("/")[3];
      return [book.url, "https://cdn.jsdelivr.net/gh/RealKai42/qwerty-learner@" + version + "/public/dicts/" + filename];
    }
    if (single) return [single];
    const url = new URL(directory);
    url.pathname = url.pathname.replace(/\/+$/, "") + "/" + filename;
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

  function clozeForms(word) {
    if (!/^[a-z]{2,}$/.test(word)) return [word];
    const stem = word.slice(0, -1);
    const plural = word + (/(?:s|x|z|ch|sh|o)$/.test(word) ? "es" : "s");
    const forms = /[^aeiou]y$/.test(word)
      ? new Set([word, stem + "ies", stem + "ied", word + "ing"])
      : new Set([word, plural, word + "ed", word + "ing"]);
    if (word.endsWith("e")) {
      forms.delete(word + "ed");
      forms.add(word + "d");
      forms.add(stem + "ing");
    }
    if (/[^aeiou][aeiou][bdgmnprt]$/.test(word)) {
      forms.add(word + word.slice(-1) + "ed");
      forms.add(word + word.slice(-1) + "ing");
    }
    return Array.from(forms).sort((a, b) => b.length - a.length || (a < b ? -1 : Number(a > b)));
  }

  function clozeParts(sentence, term) {
    const target = term.normalize("NFKC").replace(/[’‘]/g, "'").replace(/[‐‑‒–—]/g, "-");
    const words = target.split(/[ \t\r\n\f\v]+/).filter(Boolean);
    if (!words.length) return [sentence];
    const patterns = Array.from(new Set([0, words.length - 1]), (index) => words.map((word, position) => {
      const forms = position === index && /^[\x00-\x7f]+$/.test(word) ? clozeForms(word.toLowerCase()) : [word];
      const escaped = forms.map((form) => form.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
        .replace(/[A-Za-z]/g, (letter) => "[" + letter.toLowerCase() + letter.toUpperCase() + "]")
        .replace(/'/g, "['’‘]").replace(/-/g, "[-‐‑‒–—]"));
      return "(?:" + escaped.join("|") + ")";
    }).join("[ \\t\\r\\n\\f\\v]+"));
    const boundary = "[\\p{L}\\p{N}_]";
    return sentence.split(new RegExp("(?<!" + boundary + ")(" + patterns.join("|") + ")(?!" + boundary + ")", "u"));
  }

  function clozeSentence(sentence, term) {
    return clozeParts(sentence, term).map((part, index) => index % 2 ? "________" : part).join("");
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

  function meaningChoices(card, pool, random = Math.random) {
    const normalize = (text) => (text || "").trim().replace(/\s+/g, " ").toLowerCase();
    const correct = (card.meaning || "").trim();
    if (!correct) return [];
    const seen = new Set([normalize(correct)]);
    const distractors = [];
    for (const word of pool) {
      const meaning = (word.meaning || "").trim();
      const key = normalize(meaning);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      distractors.push(meaning);
    }
    const draw = (items) => items.splice(Math.floor(random() * items.length), 1)[0];
    const combined = [correct];
    while (combined.length < 4 && distractors.length) combined.push(draw(distractors));
    return Array.from({ length: combined.length }, () => draw(combined));
  }

  function rateQuick(card, grade, now) {
    if (grade !== "fuzzy") return rateSpelling(card, grade === "known", now);
    card.due = now + 86400;
    card.reviewed_at = card.updated_at = now;
  }

  class SpellingRound {
    constructor(rows, ignoreCase = true, clock = () => performance.now(), loopTimes = 1, mastery = false) {
      this.cards = rows.map((row) => ({ row, answer: spellingAnswer(row.term) }))
        .filter((target) => ALPHABET.test(target.answer));
      this.ignoreCase = ignoreCase;
      this.clock = clock;
      this.loopTimes = [0, 1, 3, 5].includes(loopTimes) ? loopTimes : 1;
      this.loopCount = 1;
      this.mastery = mastery;
      this.cleanStreak = 0;
      this.attemptStartErrors = 0;
      this.started = null;
      this.ended = null;
      this.paused = null;
      this.pauseTime = 0;
      this.index = 0;
      this.typed = "";
      this.badKey = "";
      this.phase = this.cards.length ? "typing" : "finished";
      this.mistakes = new Map();
      this.completed = new Set();
      this.wordErrors = 0;
      this.skipped = 0;
      this.totals = emptyMetrics();
      this.reported = emptyMetrics();
    }

    get current() { return this.cards[this.index] ? this.cards[this.index].row : null; }
    get prevCard() { return this.index > 0 && this.index <= this.cards.length ? this.cards[this.index - 1].row : null; }
    get nextCard() { return this.index + 1 < this.cards.length ? this.cards[this.index + 1].row : null; }
    get answer() { return this.cards[this.index] ? this.cards[this.index].answer : ""; }
    get wrongWords() { return Array.from(this.mistakes.keys(), (index) => this.cards[index].row); }
    get wrongDetails() {
      return Array.from(this.mistakes, ([index, letters]) => ({
        row: this.cards[index].row,
        count: Object.values(letters).reduce((sum, count) => sum + count, 0),
        letters,
      }));
    }

    input(text) {
      if (this.phase !== "typing" || !text) return { type: "ignored" };
      if (/[^\x00-\x7f]/.test(text)) return { type: "ime" };
      if (/[^ -~]/.test(text)) return { type: "ignored" };
      this.resume();
      if (this.started === null) this.started = this.clock();
      for (const key of text) {
        const outcome = this.inputKey(key);
        if (outcome.type !== "typing") return outcome;
      }
      return { type: "typing" };
    }

    inputKey(key) {
      this.totals.keystrokes += 1;
      const expected = this.answer[this.typed.length];
      if (!(this.ignoreCase ? key.toLowerCase() === expected.toLowerCase() : key === expected)) {
        this.badKey = key;
        this.phase = "wrong";
        this.wordErrors += 1;
        this.cleanStreak = 0;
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
        if (this.mastery) {
          this.cleanStreak = this.wordErrors === this.attemptStartErrors ? this.cleanStreak + 1 : 0;
        }
        this.completed.add(this.index);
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

    setLoopTimes(times) {
      if ([0, 1, 3, 5].includes(times)) {
        this.loopTimes = times;
        if (times && this.loopCount > times) this.loopCount = times;
      }
    }

    jump(index) {
      if (!this.cards.length || index < 0 || index >= this.cards.length) return false;
      this.index = index;
      this.loopCount = 1;
      this.typed = this.badKey = "";
      this.wordErrors = this.cleanStreak = this.attemptStartErrors = 0;
      this.ended = null;
      this.phase = "typing";
      return true;
    }

    advance(skip = false) {
      if (this.phase === "finished" || (this.phase !== "correct" && !skip)) return;
      const repeat = this.mastery ? this.cleanStreak < 2 : this.loopTimes === 0 || this.loopCount < this.loopTimes;
      if (!skip && this.phase === "correct" && repeat) {
        this.loopCount += 1;
        this.attemptStartErrors = this.wordErrors;
        this.typed = this.badKey = "";
        this.phase = "typing";
        return;
      }
      if (this.phase !== "correct" || (this.mastery && this.cleanStreak < 2)) this.skipped += 1;
      this.index += 1;
      this.loopCount = 1;
      this.typed = this.badKey = "";
      this.wordErrors = this.cleanStreak = this.attemptStartErrors = 0;
      this.phase = this.index < this.cards.length ? "typing" : "finished";
      if (this.phase === "finished") {
        this.ended = this.paused === null ? this.clock() : this.paused;
        this.paused = null;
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

  function reviewDays(nowSeconds) {
    const date = new Date(nowSeconds * 1000);
    date.setHours(0, 0, 0, 0);
    return Array.from({ length: 8 }, () => {
      const day = [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"),
        String(date.getDate()).padStart(2, "0")].join("-");
      const start = date.getTime() / 1000;
      date.setDate(date.getDate() + 1);
      return { day, start };
    });
  }

  function reviewStage(card) {
    const stage = Math.max(0, Math.floor(Number(card?.stage) || 0));
    return stage === 0 ? "new" : stage <= 2 ? "learning" : stage <= 4 ? "familiar" : "mastered";
  }

  function reviewQueue(cards, { day, stage, tag } = {}, nowSeconds = Date.now() / 1000) {
    const days = reviewDays(nowSeconds);
    const offset = day ? days.findIndex((entry) => entry.day === day) : 0;
    if (offset < 0 || offset >= 7) return [];
    const start = offset ? days[offset].start : -Infinity;
    const end = days[offset + 1].start;
    return (cards || []).filter((card) => {
      const due = Number(card?.due) || 0;
      if (stage && reviewStage(card) !== stage || tag && !card.tags?.includes(tag)) return false;
      if (day) return due >= start && due < end;
      return stage ? true : due <= nowSeconds;
    }).sort((a, b) => (Number(a.due) || 0) - (Number(b.due) || 0));
  }

  function srsForecast(cards, nowSeconds = Date.now() / 1000) {
    const boundaries = reviewDays(nowSeconds);
    const days = boundaries.slice(0, 7).map(({ day }) => ({ day, count: 0 }));
    const result = { total: 0, new: 0, learning: 0, familiar: 0, mastered: 0, due_today: 0, next_7_days: days };
    for (const card of cards || []) {
      result.total += 1;
      result[reviewStage(card)] += 1;
      const due = Number(card?.due) || 0;
      const offset = boundaries.findIndex(({ start }, index) => index > 0 && due < start) - 1;
      if (offset >= 0) days[offset].count += 1;
    }
    result.due_today = days[0].count;
    return result;
  }

  root.VerbaVocabCore = {
    shapeIndex, similarWords, meaningChoices, rateQuick, srsForecast, reviewQueue, CHAPTER_SIZE, MAX_WORDS, MAX_DICT_BYTES, MASKS, METRICS, WRONG_DELAY, CORRECT_DELAY, SRS_RESET_ERRORS,
    isObject, validBookId, wordKey, textField, normalizeTags, mergeTags, tagsFromInput, tagsToInput, filterByTag, normalizeWord, dictionaryWords, parseWordList, wordListTsv,
    chapterCount, chapterWords, parseMirror, sourceUrls, canonicalBook, speechTerm, pronunciationUrl, spellingAnswer, maskedLetters,
    clozeParts, clozeSentence, spellingDifference, emptyMetrics, score, rateSpelling, SpellingRound,
  };
})(typeof window !== "undefined" ? window : globalThis);
