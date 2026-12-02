const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.window = globalThis;
for (const file of ["vocab-core", "vocab-study", "vocab-audio", "sync"]) require("../web/" + file + ".js");
const core = VerbaVocabCore;
const study = VerbaVocabStudy;
const sync = VerbaSync;
const plain = (value) => JSON.parse(JSON.stringify(value));

test("catalog contains only fixed-version metadata for 12 books", () => {
  const books = JSON.parse(fs.readFileSync(path.join(__dirname, "../web/dicts-catalog.json")));
  assert.equal(books.length, 12);
  assert.equal(new Set(books.map((book) => book.id)).size, 12);
  assert.deepEqual(new Set(books.map((book) => book.category)), new Set(["国内考试", "国际考试", "进阶"]));
  for (const book of books) {
    assert.deepEqual(Object.keys(book).sort(), ["category", "description", "id", "length", "name", "url"]);
    assert.match(book.url, new RegExp("/[a-f0-9]{40}/public/dicts/" + book.id + "\\.json$"));
    assert.equal(core.sourceUrls(book, "https://dict.example/mirror")[0], "https://dict.example/mirror/" + book.id + ".json");
    assert.equal(core.sourceUrls(book, "https://dict.example/current.json?t=a")[0], "https://dict.example/current.json?t=a");
    assert.throws(() => core.sourceUrls(book, "file:///etc/passwd"));
    assert.throws(() => core.sourceUrls(book, "https://name:password@dict.example"));
  }
});

test("normalizes name/term, translations, both phonetics and 20-word chapter boundaries", () => {
  const raw = [
    { name: " echo ", trans: [" n. 回声 ", "", "v. 回响"], usphone: "ˈekoʊ", ukphone: "ˈekəʊ", book_id: "original" },
    { term: "Act", meaning: "行动", book_id: "custom" },
    { Term: "Archive", Meaning: "存档" },
    { name: "中文" }, null,
    ...Array.from({ length: 38 }, (_, i) => ({ name: "word" + i, trans: [] })),
  ];
  const list = core.dictionaryWords({ vocabulary: raw }, "CET4_T");
  assert.equal(list.length, 41);
  assert.deepEqual(list[0], { term: "echo", meaning: "n. 回声；v. 回响", usphone: "ˈekoʊ", ukphone: "ˈekəʊ", book_id: "CET4_T" });
  assert.equal(core.normalizeWord(raw[1]).book_id, "custom");
  assert.deepEqual([1, 2, 3, 4, 0].map((chapter) => core.chapterWords(list, chapter).length), [20, 20, 1, 0, 0]);
  assert.equal(core.chapterCount(list), 3);
  assert.throws(() => core.dictionaryWords([]));
  assert.throws(() => core.dictionaryWords([{ name: "词条" }]));
  assert.equal(core.canonicalBook(core.dictionaryWords([{ name: "echo", trans: ["回声"] }])), '[["echo","回声","",""]]');
});

test("four dictation masks hide the same positions across sessions", () => {
  const word = "A-be 2";
  assert.deepEqual([...core.maskedLetters(word, "hideAll")], [0, 1, 2, 3, 5]);
  assert.deepEqual([...core.maskedLetters(word, "hideVowel")], [0, 3]);
  assert.deepEqual([...core.maskedLetters(word, "hideConsonant")], [2]);
  const mask = [...core.maskedLetters(word, "randomHide")];
  assert.equal(mask.length, 2);
  assert.deepEqual([...core.maskedLetters(word.toLowerCase(), "randomHide")], mask);
  assert.deepEqual([...core.maskedLetters(word, "")], []);
});

test("cleaned pronunciations preserve phrases and select US/UK source", () => {
  assert.equal(core.speechTerm(" …rock & roll (n.) / rock’n’roll! "), "rock and roll");
  assert.equal(core.speechTerm("“can't”."), "can't");
  assert.equal(core.spellingAnswer("résumé [n.] / CV"), "resume");
  assert.equal(core.spellingAnswer("well–known"), "well-known");
  for (const [accent, type] of [["us", "2"], ["uk", "1"]]) {
    const url = new URL(core.pronunciationUrl("fish and chips", accent));
    assert.equal(url.hostname, "dict.youdao.com");
    assert.equal(url.searchParams.get("audio"), "fish and chips");
    assert.equal(url.searchParams.get("type"), type);
  }
});

test("error locks input, retries the whole word, excludes IME, and computes accurate metrics", () => {
  let now = 0;
  const round = new core.SpellingRound([{ term: "Be" }, { term: "sun" }], false, () => now);
  assert.equal(round.input("ｂ").type, "ime");
  assert.equal(round.input("拼").type, "ime");
  assert.deepEqual(round.input("b"), { type: "wrong", pair: "B>b" });
  assert.equal(round.input("B").type, "ignored");
  round.retry();
  assert.equal(round.input("B").type, "typing");
  assert.equal(round.input("r").pair, "e>r");
  assert.equal(round.typed, "B");
  round.retry();
  assert.equal(round.typed, "");
  assert.equal(round.input("B").type, "typing");
  assert.equal(round.input("e").type, "correct");
  now = 400;
  round.advance();
  round.pause();
  now = 2400;
  round.resume();
  now = 2800;
  round.advance(true);
  assert.deepEqual(round.metrics(), { keystrokes: 5, errors: 2, words: 1, rounds: 1, elapsed_ms: 800 });
  assert.deepEqual(core.score(round.metrics()), { accuracy: 60, wpm: 45 });
  assert.deepEqual(round.wrongDetails[0].letters, { "B>b": 1, "e>r": 1 });
  assert.equal(round.skipped, 1);
  assert.deepEqual(round.takeDelta(), round.metrics());
  assert.deepEqual(round.takeDelta(), core.emptyMetrics());
});

test("SRS matches the desktop intervals and resets after repeated errors", () => {
  const card = { stage: 0, due: 0 };
  for (const [i, days] of [1, 3, 7, 14, 30].entries()) {
    core.rateSpelling(card, true, 100);
    assert.equal(card.stage, Math.min(i + 1, 4));
    assert.equal(card.due, 100 + days * 86400);
  }
  core.rateSpelling(card, false, 100);
  assert.equal(card.stage, 0);
  assert.equal(card.due, 700);
});

test("merges chapter LWW, learned union and additive yet idempotent counters", () => {
  const a = study.normalize({});
  const b = study.normalize({});
  const card = { term: "Echo" };
  const day = "2026-12-03";
  study.setChapter(a, "CET4_T", 2, 100);
  study.setChapter(b, "CET4_T", 5, 200);
  study.setSetting(a, "mask", "randomHide", 100);
  study.setSetting(b, "accent", "uk", 100);
  study.record(a, "desktop", "CET4_T", card, true, "c>x", { keystrokes: 4, errors: 1, words: 1, elapsed_ms: 600 }, day);
  study.record(b, "web", "CET4_T", { term: "other" }, true, "", { keystrokes: 5, words: 1, elapsed_ms: 800 }, day);
  study.record(b, "web", "CET4_T", card, false, "c>x", { keystrokes: 2, errors: 1 }, day);
  const merged = study.merge(a, b);
  assert.deepEqual(plain(merged), plain(study.merge(b, a)));
  assert.deepEqual(plain(merged), plain(study.merge(merged, merged)));
  assert.equal(merged.book_progress.CET4_T.chapter, 5);
  assert.deepEqual(merged.book_progress.CET4_T.learned, ["echo", "other"]);
  assert.deepEqual(study.wordMistakes(merged, "CET4_T", "echo"), { wrong_count: 2, letter_mistakes: { "c>x": 2 } });
  assert.deepEqual(study.dailySummary(merged, 1, new Date(2026, 11, 3, 12)),
    { keystrokes: 11, errors: 2, words: 2, rounds: 0, elapsed_ms: 1400, accuracy: 82, wpm: 77 });
});

test("cross-client merge retains old cards, phone metadata, contexts, and only the study metadata", () => {
  const context = { uid: "x", paper_key: "key", title: "真题", sentence: "An echo." };
  const desktop = { format: sync.LAN_FORMAT, study: { sessions: [] }, vocabulary: [
    { term: "echo", meaning: "回声", stage: 4, due: 8000, updated_at: 10, contexts: [context] },
  ] };
  const p = study.normalize({});
  study.record(p, "web", "wordbook", { term: "echo" }, false, "c>x", { keystrokes: 2, errors: 1 }, "2026-12-03");
  const web = { format: sync.SYNC_FORMAT, snapshot: { vocabulary: [
    { term: "ECHO", usphone: "ekoʊ", ukphone: "ekəʊ", book_id: "CET4_T", updated_at: 1 },
  ] }, vocab_study: { ...p, dictionary_cache: ["discard me"] } };
  const merged = sync.mergeState(desktop, {}, web);
  assert.equal(merged.snapshot.study.sessions.length, 0);
  assert.equal(merged.snapshot.vocabulary.length, 1);
  assert.equal(merged.snapshot.vocabulary[0].stage, 4);
  assert.equal(merged.snapshot.vocabulary[0].book_id, "CET4_T");
  assert.equal(merged.snapshot.vocabulary[0].usphone, "ekoʊ");
  assert.equal(merged.snapshot.vocabulary[0].contexts[0].sentence, context.sentence);
  assert.equal(merged.snapshot.vocabulary[0].wrong_count, 1);
  assert.equal(merged.snapshot.vocabulary[0].letter_mistakes["c>x"], 1);
  const payload = sync.buildPayload(merged.snapshot, merged.web_records, "qa");
  assert.equal(payload.format, "verba-folio-sync-1");
  assert.ok(!JSON.stringify(payload).includes("dictionary_cache"));
  assert.deepEqual(plain(sync.mergeState(merged.snapshot, {}, payload)), plain(merged));
  assert.ok(sync.mergeState(merged.snapshot, {}, desktop).snapshot.vocab_study);
  assert.throws(() => sync.mergeState(desktop, {}, { vocab_study: { daily_stats: { "2026-12-03": { web: { errors: 2 } } } } }));
  assert.throws(() => study.normalize({ book_progress: { "../a": {} } }, true));
  assert.throws(() => study.checkSyncStudy({ invalid: "x".repeat(2 * 1024 * 1024) }));
});

test("pronunciation falls back to the selected local voice and ignores late media callbacks", async () => {
  const utterances = [];
  const players = [];
  const platform = {
    Audio: class {
      constructor() { players.push(this); }
      play() { return Promise.reject(new Error("offline")); }
      pause() {}
      removeAttribute() {}
      load() {}
    },
    SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
    speechSynthesis: {
      getVoices: () => [{ lang: "en-US", localService: true }, { lang: "en-GB", localService: true }],
      speak: (voice) => utterances.push(voice),
      cancel() {},
    },
  };
  const audio = new VerbaPronunciation(() => assert.fail("available fallback reported an error"), platform);
  audio.speak("old word", "us");
  audio.speak(" new / old ", "uk", true);
  await Promise.resolve();
  assert.equal(players.length, 2);
  assert.equal(players[1].loop, true);
  assert.equal(new URL(players[1].src).searchParams.get("type"), "1");
  assert.equal(utterances.length, 1);
  assert.equal(utterances[0].text, "new");
  assert.equal(utterances[0].voice.lang, "en-GB");
  audio.stop();
});
