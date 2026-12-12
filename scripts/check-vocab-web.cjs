const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash, webcrypto } = require("node:crypto");

global.window = globalThis;
for (const file of ["vocab-core", "study-tools", "paper-builder", "assistant", "vocab-study", "vocab-audio", "ambient-audio", "focus-timer", "highlights", "sync", "dicts-store", "listening", "vocab-library", "vocab-quick", "vocab-sheets", "vocab-books", "vocab-typing", "vocab-page"]) require("../web/" + file + ".js");
const core = VerbaVocabCore;
const study = VerbaVocabStudy;
const sync = VerbaSync;
const dicts = VerbaDicts;
const page = VerbaVocabPage;
const tools = VerbaStudyTools;
const plain = (value) => JSON.parse(JSON.stringify(value));

test("local backups are strict, accept legacy Qt files and merge native runs and Web review states", () => {
  const native = (uid, id) => ({ format: "cet6-backup", version: 1, sessions: [{ id, paper_key: "p", session_key: uid }],
    wrong_book: [{ uid, session_id: id, wrong_count: 1, resolved: 0 }], favorites: [], notes: [], text_marks: [], manual_fixes: [] });
  const payload = (uid) => sync.buildPayload({ study: native(uid, 1), vocabulary: [{ term: uid }] },
    { mastery: [{ uid: "q", resolved: uid === "one", updated_at: uid === "one" ? 3 : 5 }] }, "");
  const left = sync.parseBackup(JSON.stringify(payload("one")));
  const right = sync.parseBackup(JSON.stringify(payload("two")));
  const merged = sync.mergeState(left.snapshot, left.web_records, right);
  assert.equal(merged.snapshot.vocabulary.length, 2);
  assert.deepEqual(merged.snapshot.study.sessions.map((row) => row.session_key), ["one", "two"]);
  assert.deepEqual(merged.snapshot.study.wrong_book.map((row) => row.session_id), [1, 2]);
  assert.equal(merged.web_records.mastery[0].resolved, false);
  assert.deepEqual(sync.mergeState(merged.snapshot, merged.web_records, left), merged);
  assert.equal(sync.parseBackup(JSON.stringify({ ...left.snapshot, format: "cet-practice-qt-backup" })).format, sync.LAN_FORMAT);
  for (const backup of ["{", "{}", JSON.stringify({ ...left, web_records: { mastery: [{ uid: "q", resolved: "yes", updated_at: 1 }] } }),
    JSON.stringify({ ...left, snapshot: { ...left.snapshot, vocabulary: [null] } })]) {
    assert.throws(() => sync.parseBackup(backup), /JSON|格式|无效/);
  }
});

test("Anki and Markdown preserve the selected paper and escape imported content", () => {
  const row = { term: "echo", meaning: "<语义>*\t出声\n演示", usphone: "ekoʊ", wrong_count: 2,
    contexts: [{ paper_key: "p", title: "第一套", sentence: "They hear ECHOES." }] };
  const lines = tools.wordExport([row], "tsv", "p").trimEnd().split("\n");
  assert.deepEqual(lines[0].split("\t"), ["Word", "Phonetic", "Meaning", "ClozeSentence", "SourcePaper", "Tags"]);
  assert.deepEqual(lines[1].split("\t"), ["echo", "US /ekoʊ/", "<语义>* 出声 演示", "They hear ________.", "第一套", "verba-folio mistakes"]);
  assert.match(tools.wordExport([row], "md", "p"), /&lt;语义&gt;\\\*/);
  assert.match(tools.mistakeExport([{ paper_key: "p", q_no: 1, stem: "<script>*", options: ["A. Yes"], answer: "A" }]), /&lt;script&gt;/);
});

test("review filters, LWW restores and round grading retain unanswered questions", () => {
  const records = sync.normalizeWebRecords({
    bookmarks: [{ uid: "b" }], attempts: [{ uid: "a", chosen: "B", is_correct: 0 }],
    mastery: [{ uid: "a", resolved: true, updated_at: 6 }],
  });
  const questions = new Map([["a", { paper_key: "p", stem: "Find echo", answer: "A" }],
    ["b", { paper_key: "q", stem: "Choose", answer: "B" }]]);
  assert.equal(tools.mistakeRows(records, questions, { kind: "wrong", paper: "p", pending: true }).length, 0);
  records.mastery = sync.mergeMastery(records.mastery, [{ uid: "a", resolved: false, updated_at: 7 }]);
  const rows = tools.mistakeRows(records, questions, { kind: "wrong", query: "ECHO", pending: true });
  assert.deepEqual(rows.map((row) => row.uid), ["a"]);
  assert.deepEqual(tools.mistakeRows(records, questions, { kind: "favorite" }).map((row) => row.uid), ["b"]);
  const result = tools.gradeRound([...rows, { uid: "b", answer: "B" }], { a: "A" }, 5000);
  assert.deepEqual([result.correct, result.answered, result.accuracy, result.averageMs], [1, 1, 50, 2500]);
  assert.equal(tools.selectionSentence("One test. An echo lasted!", 13, 17), "An echo lasted!");
});

test("theme mode validation and goal calendar include review-only days and a current streak", () => {
  const history = study.normalize({ settings: { theme_mode: { value: "dark", at: 1 }, daily_goal: { value: 5, at: 1 } },
    daily_stats: { "2025-12-31": { dev: { words: 5 } }, "2026-01-01": { dev: { words: 7 } },
      "2026-01-02": { dev: { reviews: 1 } } } }, true);
  assert.equal(study.setting(study.normalize({}), "theme_mode"), "system");
  assert.equal(study.setting(history, "theme_mode"), "dark");
  assert.throws(() => study.normalize({ settings: { theme_mode: { value: true, at: 1 } } }, true));
  const view = study.goalCalendar(history, 4, new Date(2026, 0, 2));
  assert.deepEqual(view.entries.map((row) => row.status), ["none", "met", "met", "active"]);
  assert.deepEqual([view.attained, view.rate, view.current, view.longest], [2, 50, 2, 2]);
});

test("custom paper supports built-in aliases and reports field errors", () => {
  const sample = { paper_key: "sample-A", exam: "cet4", title: "样卷", passage: "An echo.",
    questions: [{ q_no: 2, stem: "What was heard?", options: ["A. An echo", "B. A bell"], answer: "A" }] };
  const paper = tools.normalizePaper(sample);
  assert.equal(paper.paper_key, "custom-sample-a");
  assert.equal(paper.questions[0].uid, "custom-sample-a:2");
  assert.deepEqual(paper.questions[0].options, sample.questions[0].options);
  assert.throws(() => tools.normalizePaper({ ...sample, audio_url: "javascript:alert(0)" }), /audio_url/);
  assert.throws(() => tools.normalizePaper({ ...sample, questions: [{ ...sample.questions[0], answer: "C" }] }), /questions\[0\]\.answer/);
  assert.throws(() => tools.normalizePaper({ ...sample, questions: [...sample.questions, ...sample.questions] }), /questions\[1\]\.q_no/);
  assert.equal(JSON.parse(fs.readFileSync(path.join(__dirname, "../web/paper.schema.json"))).type, "object");
});

test("mastery survives older error counters and a newer restore survives replay", () => {
  const old = study.normalize({});
  const echo = { term: "echo", meaning: "回声", wrong_count: 1 };
  study.record(old, "desktop", "CET4_T", echo, false, "c>x");
  const next = study.normalize({});
  assert.equal(study.setting(next, "key_sound_style"), "mechanical");
  assert.equal(study.setting(next, "key_sound_volume"), 70);
  assert.equal(study.setCleared(next, " ECHO ", true, 10), true);
  assert.equal(study.setCleared(next, "echo", true, 11), false);
  study.setSetting(next, "key_sound_style", "soft", 10);
  study.setSetting(next, "key_sound_volume", 35, 10);
  const previous = { format: sync.LAN_FORMAT, study: null, vocabulary: [echo], vocab_study: old };
  const incoming = sync.buildPayload({ ...previous, vocab_study: next }, {}, "");
  const merged = sync.mergeState(previous, {}, incoming);
  const progress = merged.snapshot.vocab_study;
  assert.deepEqual(plain(progress.cleared), { echo: { value: true, at: 10 } });
  assert.deepEqual(study.errorWords(progress, [echo]).map(({ cleared, wrong_count }) => [cleared, wrong_count]), [[true, 2]]);
  assert.equal(study.setting(progress, "key_sound_style"), "soft");
  assert.equal(study.setting(progress, "key_sound_volume"), 35);
  assert.deepEqual(plain(study.merge(progress, old)), plain(progress));
  const restored = study.normalize(plain(progress), true);
  study.setCleared(restored, "echo", false, 10);
  assert.equal(restored.cleared.echo.at, 11);
  assert.equal(study.merge(next, restored).cleared.echo.value, false);
  assert.deepEqual(plain(study.merge(restored, progress)), plain(restored));
  assert.equal(study.merge({ cleared: { echo: { at: 10, value: false } } }, next).cleared.echo.value, true);
  for (const invalid of [
    { cleared: { "ECHO": { value: true, at: 10 } } },
    { cleared: { echo: { at: 10, value: 1 } } },
    { cleared: { echo: { at: 0, value: false } } },
    { cleared: { echo: { value: true } } },
    { settings: { key_sound_volume: { value: 101, at: 10 } } },
    { settings: { key_sound_style: { value: "other", at: 10 } } },
  ]) {
    assert.throws(() => study.normalize(invalid, true));
  }
});

test("error practice requires two consecutive clean passes for the same word", () => {
  const run = new core.SpellingRound([{ term: "go" }, { term: "hi" }], true, undefined, 0, true);
  assert.equal(run.input("go").type, "correct");
  assert.equal(run.cleanStreak, 1);
  run.advance();
  assert.equal(run.input("gx").type, "wrong");
  run.retry();
  assert.equal(run.input("go").type, "correct");
  assert.equal(run.cleanStreak, 0);
  run.advance();
  run.input("go");
  run.advance();
  assert.equal(run.current.term, "go");
  run.input("go");
  assert.equal(run.cleanStreak, 2);
  run.advance();
  assert.equal(run.current.term, "hi");
  assert.equal(run.cleanStreak, 0);
  run.input("hi");
  run.jump(0);
  assert.equal(run.cleanStreak, 0);
  run.advance(true);
  assert.equal(run.current.term, "hi");
});

test("typing sound buffers are prepared once, playback is bounded, and no audio is safe", () => {
  let made = 0;
  let nodes = 0;
  let maxNodes = 0;
  let closed = 0;
  let lastGain;
  class Context {
    sampleRate = 22050;
    state = "running";

    createBuffer(_channels, length) {
      made += 1;
      const samples = new Float32Array(length);
      return { getChannelData: () => samples };
    }

    createBufferSource() {
      return {
        connect: (gain) => gain,
        disconnect: () => { nodes -= 1; },
        start: () => { nodes += 1; maxNodes = Math.max(maxNodes, nodes); },
        stop() {},
      };
    }

    createGain() {
      const gain = { gain: {}, connect() {}, disconnect() {} };
      lastGain = gain.gain;
      return gain;
    }

    async close() { closed += 1; }
  }
  const quiet = new VerbaPronunciation(() => {}, {});
  quiet.prepareKeySounds();
  quiet.keyClick("soft", 35);
  quiet.releaseKeySounds();
  const audio = new VerbaPronunciation(() => {}, { AudioContext: Context });
  audio.prepareKeySounds(35);
  assert.notDeepEqual(audio.buffers.mechanical.getChannelData(), audio.buffers.soft.getChannelData());
  for (let i = 0; i < 100; i += 1) audio.keyClick("soft", 35);
  assert.equal(made, 4);
  assert.equal(maxNodes, 3);
  assert.equal(lastGain.value, 0.35);
  audio.prepareKeySounds(0);
  audio.keyClick("soft", 0);
  assert.equal(nodes, 0);
  audio.releaseKeySounds();
  assert.equal(closed, 1);
});

function storage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key) => data.get(key) || null,
    setItem: (key, value) => data.set(key, value),
    removeItem: (key) => data.delete(key),
  };
}

test("reloads keep one valid device; invalid and reserved stored ids are replaced", () => {
  const key = "verba_folio_device_id_v1";
  const localStorage = storage({ [key]: "bad_DEVICE" });
  let draws = 0;
  const crypto = { getRandomValues: (bytes) => bytes.fill(++draws) };
  const get = () => page.replicaId({ localStorage, crypto });
  const first = get();
  assert.equal(first, "0101010101010101");
  for (let i = 0; i < 80; i += 1) assert.equal(get(), first);
  assert.equal(draws, 1);
  localStorage.setItem(key, "my-device");
  assert.equal(get(), "my-device");
  localStorage.setItem(key, "archived");
  assert.notEqual(get(), "archived");
  assert.equal(localStorage.getItem(key), "0202020202020202");
});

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

test("cloze preserves punctuation, handles case and inflections, and falls back to the sentence", () => {
  const cases = [
    ["(ECHO), echoes; echoed!", "echo", "(________), ________; ________!"],
    ["An echoing sound, echolocation and echo_2.", "echo", "An ________ sound, echolocation and echo_2."],
    ["She takes\tpart and they take part.", "take part", "She ________ and they ________."],
    ["She studied; they stopped. A well–known phrase.", "study", "She ________; they stopped. A well–known phrase."],
    ["She studied; they stopped. A well–known phrase.", "stop", "She studied; they ________. A well–known phrase."],
    ["A well–known phrase.", "well-known", "A ________ phrase."],
    ["C++ and C.", "C++", "________ and C."],
    ["café and CAF.", "caf", "café and ________."],
    ["Nothing to replace.", "echo", "Nothing to replace."],
    ["Keep the sentence.", "", "Keep the sentence."],
  ];
  for (const [sentence, term, expected] of cases) {
    assert.equal(core.clozeSentence(sentence, term), expected);
    assert.equal(core.clozeParts(sentence, term).join(""), sentence);
  }
});

test("study streak counts spelling or reviews across local calendar boundaries", () => {
  const history = study.normalize({ daily_stats: {
    "2025-12-30": { web: { reviews: 1 } },
    "2025-12-31": { desktop: { keystrokes: 1 } },
    "2026-01-01": { web: { words: 3 } },
    "2026-01-02": { web: { elapsed_ms: 100, rounds: 1 } },
    "2026-01-05": { desktop: { reviews: 1 } },
  } }, true);
  for (const [day, expected] of [[1, 3], [2, 3], [3, 0], [4, 0], [5, 1]]) {
    assert.equal(study.studyStreak(history, new Date(2026, 0, day)), expected);
  }
  const leap = study.normalize({ daily_stats: {
    "2024-02-29": { web: { reviews: 1 } }, "2024-03-01": { web: { keystrokes: 1 } },
  } }, true);
  assert.equal(study.studyStreak(leap, new Date(2024, 2, 1)), 2);
  assert.equal(study.dailySummary(history, 1, new Date(2026, 0, 5)).words, 0);
});

test("cloze and daily goal retain legacy defaults and validate synced values strictly", () => {
  const legacy = study.normalize({}, true);
  assert.equal(study.setting(legacy, "dictation_cloze"), true);
  assert.equal(study.setting(legacy, "daily_goal"), 20);
  assert.deepEqual(plain(legacy.settings), {});
  const updated = study.normalize({
    settings: { dictation_cloze: { value: false, at: 1 }, daily_goal: { value: 200, at: 2 } },
  }, true);
  assert.equal(study.setting(updated, "dictation_cloze"), false);
  assert.equal(study.setting(updated, "daily_goal"), 200);
  assert.deepEqual(plain(study.merge(updated, legacy)), plain(updated));
  assert.equal(study.setting(study.normalize({ settings: { daily_goal: { value: 5, at: 1 } } }, true), "daily_goal"), 5);
  for (const [key, values] of Object.entries({ daily_goal: [4, 201, false, 5.5, "20", null], dictation_cloze: [0, "true", null] })) {
    for (const value of values) {
      const payload = { settings: { [key]: { value, at: 1 } } };
      assert.throws(() => study.normalize(payload, true), /设置无效/);
      assert.deepEqual(plain(study.normalize(payload).settings), {});
    }
  }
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

test("bulk printable ASCII stops at a wrong or complete word and paused time stays excluded", () => {
  let now = 0;
  const round = new core.SpellingRound([{ term: "echo" }], true, () => now);
  assert.deepEqual(round.input("e中文"), { type: "ime" });
  assert.equal(round.totals.keystrokes, 0);
  assert.deepEqual(round.input("\n"), { type: "ignored" });
  assert.deepEqual(round.input("extail"), { type: "wrong", pair: "c>x" });
  assert.equal(round.typed, "e");
  assert.equal(round.totals.keystrokes, 2);
  round.retry();
  assert.equal(round.input("ec").type, "typing");
  round.backspace();
  assert.equal(round.typed, "e");
  now = 500;
  round.pause();
  now = 600500;
  assert.equal(round.input("cho next word").type, "correct");
  assert.equal(round.totals.keystrokes, 7);
  now += 300;
  round.pause();
  now += 600000;
  round.advance();
  round.resume();
  assert.equal(round.metrics().elapsed_ms, 800);
  assert.equal(round.takeDelta().elapsed_ms, 800);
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
    { keystrokes: 11, errors: 2, words: 2, rounds: 0, elapsed_ms: 1400, reviews: 0, focus_minutes: 0, accuracy: 82, wpm: 77 });
});

test("replica overflow compacts legacy, linked and stale records into at most 32 wire replicas", () => {
  const day = "2026-12-03";
  const now = new Date(2026, 11, 3, 12);
  const card = { term: "echo" };
  const keys = (start, length) => Array.from({ length }, (_, i) => `device-${String(i + start).padStart(2, "0")}`);
  const raw = (devices) => ({
    book_progress: { wordbook: { wrong: { echo: Object.fromEntries(devices.map((id) => [id, { count: 1, letters: { "c>x": 1 } }])) } } },
    daily_stats: { [day]: Object.fromEntries(devices.map((id) => [id, { keystrokes: 2, errors: 1, elapsed_ms: 20 }])) },
  });
  const left = raw(keys(0, 32));
  const right = raw(keys(16, 32));
  const legacyOverflow = raw(keys(0, 48));
  const merged = study.merge(left, right);
  assert.deepEqual(plain(study.normalize(legacyOverflow, true)), plain(merged));
  assert.deepEqual(plain(study.merge(right, left)), plain(merged));
  assert.equal(Object.keys(merged.daily_stats[day]).length, 32);
  assert.equal(Object.keys(merged.book_progress.wordbook.wrong.echo).length, 32);
  assert.equal(merged.daily_stats[day].archived.keystrokes, 34);
  assert.equal(merged.book_progress.wordbook.wrong.echo.archived.count, 17);

  // Record on a new replica and on one that already lives inside the archive.
  for (const device of ["web-new", "device-45"]) {
    study.record(merged, device, "wordbook", card, false, "c>x", { keystrokes: 2, errors: 1, elapsed_ms: 20 }, day);
  }
  const payload = sync.buildPayload({ vocabulary: [card], vocab_study: merged }, {}, "");
  const decoded = sync.normalizeSnapshot(payload.snapshot, true).vocab_study;
  assert.equal(Object.keys(decoded.daily_stats[day]).length, 32);
  assert.equal(Object.keys(decoded.book_progress.wordbook.wrong.echo).length, 32);
  assert.equal(study.dailySummary(decoded, 1, now).keystrokes, 100);
  assert.equal(study.dailySummary(decoded, 1, now).elapsed_ms, 1000);
  assert.deepEqual(study.wordMistakes(decoded, "wordbook", "echo"), { wrong_count: 50, letter_mistakes: { "c>x": 50 } });
  assert.deepEqual(study.topMissedLetters(decoded), [["C", 50]]);
  assert.deepEqual(study.spellingDays(decoded, 14, now).at(-1), { day, keystrokes: 100 });
  assert.deepEqual(study.spellingDays(decoded, 30, now)[0], { day: "2026-11-04", keystrokes: 0 });
  assert.deepEqual(plain(study.merge(decoded, right)), plain(decoded));
  const oldClient = plain(decoded);
  delete oldClient.daily_stats[day].archived.members;
  delete oldClient.book_progress.wordbook.wrong.echo.archived.members;
  assert.deepEqual(plain(study.merge(oldClient, decoded)), plain(decoded));
  assert.throws(() => study.normalize({ daily_stats: { [day]: { archived: { members: { "bad_id": { keystrokes: 1 } } } } } }, true));
});

test("keeps saved mirrors as directory bases and a single file affects only the selected cache key", async (t) => {
  const key = "verba-folio-dictionary-mirror";
  const single = "https://dict.example/one.JSON?version=2";
  const base = "https://dict.example/books";
  const local = storage({ [key]: single });
  assert.equal(page.readMirror(local), "");
  assert.equal(local.getItem(key), null);
  local.setItem(key, base);
  assert.equal(page.readMirror(local), base);
  assert.equal(core.parseMirror("https://dict.example/one%2Ejson").directory, "");

  const originalFetch = global.fetch;
  const originalDb = global.indexedDB;
  t.after(() => { global.fetch = originalFetch; global.indexedDB = originalDb; });
  const stored = new Map();
  const db = {
    transaction() {
      const transaction = { objectStore: () => ({
        get: (id) => request(stored.get(id)),
        put: (value, id) => request(stored.set(id, value)),
      }) };
      function request(result) {
        queueMicrotask(() => transaction.oncomplete());
        return { result };
      }
      return transaction;
    },
  };
  global.indexedDB = { open() {
    const request = { result: db };
    queueMicrotask(() => request.onsuccess());
    return request;
  } };
  const [first, second] = JSON.parse(fs.readFileSync(path.join(__dirname, "../web/dicts-catalog.json")));
  const requests = [];
  global.fetch = async (url) => {
    requests.push(url);
    return new Response(JSON.stringify([{ name: url === single ? "one book" : "another book" }]));
  };
  await dicts.openBook(first, base);
  await dicts.openBook(first, single);
  await dicts.openBook(second, page.readMirror(local));
  assert.deepEqual(requests, [base + "/" + first.id + ".json", single, base + "/" + second.id + ".json"]);
  const progress = study.normalize({});
  study.setSetting(progress, "active_book", first.id, 1);
  const restored = await page.restoreCachedBook(study.setting(progress, "active_book"), progress, {
    loadCached: dicts.loadCached, cachedCatalog: () => [first, second],
  });
  assert.equal(restored.book.name, first.name);
  assert.equal(restored.words[0].term, "one book");
  assert.equal((await dicts.loadCached(second.id)).words[0].term, "another book");
  assert.equal(await page.restoreCachedBook("missing", progress, dicts), null);
  assert.equal(requests.length, 3);
});

test("personal wordbook searches, edits, deletes and imports all word-list formats", () => {
  const cards = [];
  for (const [ext, text] of [
    ["txt", "alpha\n# 注释\nbeta"],
    ["tsv", "\ufeffterm\tmeaning\tusphone\tukphone\necho\t回声\tˈekoʊ\tˈekəʊ"],
    ["csv", 'phrase,"含有,逗号和""引号""\n也可换行"\r\n'],
    ["json", JSON.stringify([{ name: "aside", trans: ["在旁"] }])],
  ]) assert.ok(page.addWords(cards, core.parseWordList(text, ext)));
  assert.equal(page.searchWords(cards, "ECHO")[0].term, "echo");
  assert.equal(page.searchWords(cards, "回声")[0].usphone, "ˈekoʊ");
  assert.equal(page.searchWords(cards, "逗号")[0].meaning, '含有,逗号和"引号"\n也可换行');
  const echo = page.searchWords(cards, "echo")[0];
  Object.assign(echo, { stage: 3, due: 1200, wrong_count: 4 });
  page.editWord(cards, "echo", { term: "Echoes", meaning: "回音" }, 1000);
  assert.deepEqual(page.searchWords(cards, "回音").map((row) => [row.term, row.due, row.stage, row.wrong_count]), [["Echoes", 1200, 3, 4]]);
  assert.throws(() => page.editWord(cards, "echoes", { term: "alpha" }));
  page.editWord(cards, null, { term: "brand new", meaning: "全新" }, 1001);
  assert.equal(page.deleteWord(cards, "beta").term, "beta");
  assert.equal(page.searchWords(cards, "beta").length, 0);
  assert.deepEqual(core.parseWordList(core.wordListTsv(cards)).map((row) => core.normalizeWord(row)),
    cards.map((card) => core.normalizeWord(card)));
  const starter = core.parseWordList(fs.readFileSync(path.join(__dirname, "../qt_desktop/assets/words.tsv"), "utf8"));
  assert.ok(starter.length >= 60 && starter.every((word) => word.usphone && word.ukphone));
  assert.equal(core.parseWordList("old\t旧")[0].meaning, "旧");
});

test("the pure-JS SHA-256 produces the same local ID as native hashing", async () => {
  for (const size of [1, 34, 35, 99, 4000]) {
    const words = core.dictionaryWords([{ term: "echo", meaning: "a".repeat(size), usphone: "ˈekoʊ", ukphone: "ˈekəʊ" },
      { name: "phrase", trans: ["\"引号\"", "🎵", "带换行\n和反斜线\\"] }]);
    const expected = "local-" + createHash("sha256").update(core.canonicalBook(words), "utf8").digest("hex");
    assert.equal(await dicts.localBookId(words, null), expected);
    assert.equal(await dicts.localBookId(words, webcrypto.subtle), expected);
  }
});

test("cross-client merge retains old cards, phone metadata, contexts, and only the study metadata", () => {
  const context = { uid: "x", paper_key: "key", title: "真题", sentence: "An echo." };
  const desktop = { format: sync.LAN_FORMAT, study: { sessions: [] }, vocabulary: [
    { term: "echo", meaning: "回声", stage: 4, due: 8000, updated_at: 10, contexts: [context] },
  ] };
  const p = study.normalize({});
  assert.equal(study.setting(p, "dictation_show_phonetics"), false);
  study.setSetting(p, "dictation_show_phonetics", true, 10);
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
  assert.equal(study.setting(merged.snapshot.vocab_study, "dictation_show_phonetics"), true);
  const payload = sync.buildPayload(merged.snapshot, merged.web_records, "qa");
  assert.equal(payload.format, "verba-folio-sync-1");
  assert.ok(!JSON.stringify(payload).includes("dictionary_cache"));
  assert.deepEqual(plain(sync.mergeState(merged.snapshot, {}, payload)), plain(merged));
  assert.ok(sync.mergeState(merged.snapshot, {}, desktop).snapshot.vocab_study);
  assert.equal(study.setting(sync.normalizeSnapshot(payload.snapshot, true).vocab_study, "dictation_show_phonetics"), true);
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

test("spelling loop_times, jump, errorWords, and allMissedLetters work and sync strictly", () => {
  let now = 0;
  const rows = [
    { term: "hi", meaning: "你好" },
    { term: "go", meaning: "走" },
  ];
  const round = new core.SpellingRound(rows, true, () => now, 3);
  assert.equal(round.prevCard, null);
  assert.equal(round.nextCard.term, "go");
  assert.equal(round.loopTimes, 3);
  assert.equal(round.loopCount, 1);
  assert.equal(round.input("hi").type, "correct");
  assert.equal(round.completed.has(0), true);
  round.advance(false);
  assert.equal(round.index, 0);
  assert.equal(round.loopCount, 2);
  assert.equal(round.input("hi").type, "correct");
  round.advance(false);
  assert.equal(round.index, 0);
  assert.equal(round.loopCount, 3);
  assert.equal(round.input("hi").type, "correct");
  round.advance(false);
  assert.equal(round.index, 1);
  assert.equal(round.loopCount, 1);
  assert.equal(round.prevCard.term, "hi");
  assert.equal(round.nextCard, null);

  round.setLoopTimes(0);
  assert.equal(round.input("go").type, "correct");
  round.advance(false);
  assert.equal(round.index, 1);
  assert.equal(round.loopCount, 2);
  round.advance(true);
  assert.equal(round.phase, "finished");

  assert.equal(round.jump(0), true);
  assert.equal(round.index, 0);
  assert.equal(round.phase, "typing");
  assert.equal(round.jump(99), false);

  const p = study.normalize({});
  assert.equal(study.setting(p, "loop_times"), 1);
  study.setSetting(p, "loop_times", 5, 10);
  assert.equal(study.setting(study.normalize(p, true), "loop_times"), 5);
  assert.throws(() => study.normalize({ settings: { loop_times: { value: 9, at: 1 } } }, true));

  study.record(p, "web", "wordbook", { term: "hi" }, false, "h>j", { keystrokes: 2, errors: 1 }, "2026-12-03");
  study.record(p, "web", "CET4_T", { term: "go" }, false, "g>h", { keystrokes: 2, errors: 1 }, "2026-12-03");
  study.record(p, "web", "CET4_T", { term: "go" }, false, "o>p", { keystrokes: 2, errors: 1 }, "2026-12-03");
  const missed = study.allMissedLetters(p);
  assert.deepEqual(missed, { H: 1, G: 1, O: 1 });
  const errs = study.errorWords(p, [{ term: "hi", meaning: "你好" }], { CET4_T: [{ term: "go", meaning: "走" }] });
  assert.equal(errs.length, 2);
  assert.equal(errs[0].term, "go");
  assert.equal(errs[0].wrong_count, 2);
  assert.equal(errs[1].term, "hi");
  assert.equal(errs[1].wrong_count, 1);
});

test("Assistant Markdown escapes raw HTML, rejects unsafe links, and renders supported blocks", () => {
  const raw = [
    "### 词汇语法", "**bold** *italic* `inline <x>` <script>alert(1)</script>",
    "[unsafe](javascript:alert) [encoded](&#x6a;avascript:alert) [safe](https://example.net/a?q=1&b=2)",
    "", "> quote", "", "1. first", "2. next", "", "- bullet", "",
    "```js", '</code><img src=x onerror="alert(1)">', "```",
    "词 | 义", "--- | ---", "word | <b>meaning</b>",
  ].join("\n");
  const html = VerbaAssistant.renderMarkdown(raw);
  for (const expected of ["<strong>bold</strong>", "<em>italic</em>", "<code>inline &lt;x&gt;</code>",
    "&lt;script&gt;", '<a href="https://example.net/a?q=1&amp;b=2"', "<blockquote>quote</blockquote>",
    "<ol><li>first</li><li>next</li></ol>", "<ul><li>bullet</li></ul>", "<pre><code>", "<table>",
    "&lt;b&gt;meaning&lt;/b&gt;"]) assert.ok(html.includes(expected), expected);
  assert.doesNotMatch(html, /<script|<img|<a href="(?:javascript:|&(?:amp;)?#)/i);
  assert.match(VerbaAssistant.threadExport("<script>", [{ role: "assistant", content: "a\nb" }]), /> &lt;script&gt;[\s\S]*> a\n> b/);
});

test("Assistant SSE decodes split UTF-8, CRLF frames, multiline data and the DONE boundary", async () => {
  const bytes = new TextEncoder().encode(
    ': welcome\r\ndata: {"choices": [{"delta": {"content": "研"}}]}\r\n\r\n' +
    'data: {"choices":\ndata: [{"delta":{"content":"习"}}]}\n\n' +
    'data: [DONE]\r\n\r\ndata: {"choices":[{"delta":{"content":"ignored"}}]}\n\n');
  const fragments = [];
  const stream = new ReadableStream({ start(controller) {
    for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
    controller.close();
  } });
  assert.equal(await VerbaAssistant.readStream(stream, (text) => fragments.push(text)), "研习");
  assert.deepEqual(fragments, ["研", "习"]);
});

test("Assistant accepts JSON-only servers and retries a rejected streaming capability once", async (t) => {
  const messages = [{ role: "user", content: "Explain this" }];
  const config = { baseUrl: "https://example.net/v1/", model: "test", apiKey: "local" };
  const modes = [];
  const request = t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(url.href, "https://example.net/v1/chat/completions");
    const body = JSON.parse(options.body);
    assert.deepEqual(body.messages, messages);
    modes.push(body.stream);
    if (modes.length === 1) return new Response("stream is not supported", { status: 400 });
    return Response.json({ choices: [{ message: { content: "JSON reply" } }] });
  });
  const fragments = [];
  assert.equal(await VerbaAssistant.complete(config, messages, new AbortController().signal,
    (text) => fragments.push(text)), "JSON reply");
  assert.deepEqual(modes, [true, false]);
  assert.deepEqual(fragments, ["JSON reply"]);
  modes.length = 0;
  request.mock.mockImplementation(async (_url, options) => {
    modes.push(JSON.parse(options.body).stream);
    return Response.json({ choices: [{ message: { content: "Implicit JSON" } }] });
  });
  assert.equal(await VerbaAssistant.complete(config, messages, new AbortController().signal, () => {}), "Implicit JSON");
  assert.deepEqual(modes, [true]);
});

test("Paper tasks validate optional metadata, require valid identities and coexist with existing MCQs", () => {
  const schema = JSON.parse(fs.readFileSync(path.join(__dirname, "../web/paper.schema.json"), "utf8"));
  assert.deepEqual(schema.$defs.task.properties.type.enum, ["writing", "translation"]);
  assert.equal(schema.properties.tasks.items.$ref, "#/$defs/task");
  const input = { id: "workshop", level: "cet4", title: "工坊", questions: [
    { q_no: 4, stem: "Question?", options: ["Yes", "No"], answer: "A" },
  ], tasks: [
    { q_no: 1, type: "writing", prompt: " Write a letter. ", min_words: 120, max_words: 180, time_limit_minutes: 30 },
    { uid: "translation.2", q_no: 2, type: "translation", prompt: "中国", reference: "China", rubric: ["准确"] },
  ] };
  const paper = tools.normalizePaper(input);
  assert.equal(paper.questions[0].uid, "custom-workshop:4");
  assert.equal(paper.tasks[0].uid, "custom-workshop:1");
  assert.equal(paper.tasks[1].uid, "translation.2");
  assert.equal(paper.tasks[0].prompt, "Write a letter.");
  assert.deepEqual(tools.normalizePaper(paper), paper);
  assert.deepEqual(tools.normalizePaper({ ...input, questions: undefined }).questions, []);
  assert.ok(!("tasks" in tools.normalizePaper({ ...input, tasks: undefined })));
  const first = input.tasks[0];
  for (const [bad, field] of [
    [{ type: "mcq" }, "type"], [{ prompt: "" }, "prompt"], [{ min_words: 201 }, "max_words"],
    [{ max_words: null }, "max_words"], [{ q_no: 4 }, "q_no"], [{ time_limit_minutes: 181 }, "time_limit_minutes"],
    [{ uid: "custom-workshop:4" }, "uid"], [{ rubric: [""] }, "rubric"], [{ reference: 17 }, "reference"],
  ]) assert.throws(() => tools.normalizePaper({ ...input, tasks: [{ ...first, ...bad }] }), new RegExp(field));
});

test("Compositions survive old and new backups, strict validation and deterministic LWW replay", () => {
  const snapshot = { format: sync.LAN_FORMAT, study: null, vocabulary: [] };
  const previous = { uid: "essay", paper_key: "p", type: "writing", draft: "old", rubric_checks: [3, 1, 1],
    ai_feedback: "old review", updated_at: 1 };
  const latest = { ...previous, draft: "最新", ai_feedback: "new review", rubric_checks: [1, 3], updated_at: 2 };
  const other = { ...previous, paper_key: "q" };
  const legacy = sync.parseBackup(JSON.stringify(snapshot));
  assert.deepEqual(sync.normalizeWebRecords(legacy.web_records).compositions, []);
  const local = { compositions: [previous, other] };
  const backup = sync.buildPayload(snapshot, { compositions: [latest] }, "");
  const parsed = sync.parseBackup(JSON.stringify(backup));
  const merged = sync.mergeState(snapshot, local, parsed);
  assert.deepEqual(merged.web_records.compositions, [latest, { ...other, rubric_checks: [1, 3] }]);
  assert.deepEqual(sync.mergeState(merged.snapshot, merged.web_records, parsed), merged);
  assert.deepEqual(sync.mergeState(merged.snapshot, merged.web_records, legacy), merged);
  const tie = { ...latest, ai_feedback: "📝 review" };
  assert.deepEqual(sync.mergeCompositions([latest], [tie]), sync.mergeCompositions([tie], [latest]));
  for (const invalid of [{ rubric_checks: [true] }, { updated_at: -1 }, { ai_feedback: null }, { type: "essay" }]) {
    const payload = { ...backup, web_records: { compositions: [{ ...latest, ...invalid }] } };
    assert.throws(() => sync.parseBackup(JSON.stringify(payload)), /web_records.compositions/);
  }
});

test("Writing and translation count words and characters and export Markdown with checked rubric and references", () => {
  assert.deepEqual(tools.wordCounts("It's well-known. 中文 😀"), { words: 2, characters: 18 });
  const task = { uid: "t", q_no: 3, type: "translation", prompt: "请翻译", reference: "Example", rubric: ["准确", "通顺"] };
  const text = tools.compositionExport({ title: "练习" }, task,
    { draft: "One line.\n<script>", ai_feedback: "Clean", rubric_checks: [1] });
  assert.equal(text, "# 素笺研习 · 翻译习作\n\n练习 · 第 3 题\n\n## 题目\n\n> 请翻译\n\n## 我的作答\n\n" +
    "> One line.\n> &lt;script&gt;\n\n## 自查\n\n- [ ] 准确\n- [x] 通顺\n\n## 参考范文 / 译文\n\n> Example\n\n## AI 精批\n\n> Clean\n");
});

test("Sprint dates, exam targets and ambient settings validate strictly and LWW converges on replay", () => {
  const settings = (value, at = 1) => ({ settings: Object.fromEntries(Object.entries(value)
    .map(([key, value]) => [key, { value, at }])) });
  const defaults = { exam_target: "cet6", exam_date: "", ambient_sound: "off", ambient_volume: 35 };
  const left = { exam_target: "cet4", exam_date: "2028-02-29", ambient_sound: "rain", ambient_volume: 70 };
  const right = { exam_target: "kaoyan2", exam_date: "", ambient_sound: "cafe", ambient_volume: 0 };
  const value = (data) => Object.fromEntries(Object.keys(defaults).map((key) => [key, study.setting(data, key)]));
  const old = { settings: { daily_goal: { value: 20, at: 1 } } };
  assert.deepEqual(value(study.normalize(old, true)), defaults);
  const merged = study.merge(settings(left), settings(right, 2));
  assert.deepEqual(value(merged), right);
  assert.deepEqual(study.merge(merged, settings(left)), merged);
  assert.deepEqual(study.merge(settings(right, 2), settings(left)), merged);
  for (const [key, invalid] of Object.entries({
    exam_target: ["kaoyan", "CET4", null], exam_date: ["2026-02-29", "2026-02-30", "2024-2-29", "0000-01-01", "2024-02-29\n"],
    ambient_sound: ["white", 1], ambient_volume: [-1, 101, 5.5, true, "20"],
  })) {
    for (const input of invalid) assert.throws(() => study.normalize(settings({ [key]: input }), true), Error);
  }
});

test("Countdown uses local civil days and checklist uses completed rounds, rather than incomplete drafts or answers", () => {
  for (const [exam, today, left] of [["2028-03-01", "2028-02-28", 2], ["2026-12-31", "2026-12-31", 0],
    ["2026-12-31", "2027-01-01", -1], ["2026-02-30", "2026-02-28", null], ["", "2026-08-01", null]]) {
    assert.equal(tools.countdown(exam, today), left);
  }
  const today = new Date(2026, 10, 23, 14, 30);
  const stamp = +today / 1000, day = study.localDay(today);
  const rows = [{ uid: "1", chosen: "A", submitted_at: stamp }];
  const papers = [{ questions: [{ uid: "1" }, { uid: "2" }] }];
  const check = (rows, sessions = [], compositions = []) => tools.completedPractice(rows, sessions, compositions, papers, day, study.localDay);
  assert.equal(check(rows, [], [{ draft: "draft", updated_at: stamp }]), false);
  assert.equal(check([...rows, { ...rows[0], uid: "2" }]), true);
  assert.equal(check([{ ...rows[0], round_finished: true }]), true);
  assert.equal(check(rows, [{ submitted_at: "2026-11-23 14:30:00" }]), true);
  assert.equal(check(rows, [], [{ draft: "draft", completed_at: stamp }]), true);
  const basic = { words: 3, goal: 20, due: 1, cards: 7, questions: 1, errors: 0, practice: false };
  assert.deepEqual(tools.checklist(basic), [false, false, false]);
  assert.deepEqual(tools.checklist({ ...basic, words: 20, questions: 0, practice: true }), [true, true, true]);
  assert.deepEqual(tools.checklist({ ...basic, due: 0, questions: 0, cards: 0, errors: 1 }), [false, false, false]);
  assert.deepEqual(tools.checklist({ ...basic, due: 0 }), [true, false, false]);
  assert.deepEqual(tools.readiness({ cards: 8, mastered: 3, wrong: 8, resolved: 7, answers: 8, correct: 5, essays: 2 }),
    [38, 88, 63, 2]);
});

test("Completion markers preserve legacy data and survive a newer edit and replay in backups", () => {
  const snapshot = { format: sync.LAN_FORMAT, study: null, vocabulary: [] };
  const old = { uid: "w", paper_key: "p", type: "writing", draft: "first draft", rubric_checks: [],
    ai_feedback: "", updated_at: 8, completed_at: 8 };
  const next = { ...old, draft: "later edit", updated_at: 9 };
  delete next.completed_at;
  const attempt = { uid: "q", chosen: "A", submitted_at: 7, is_correct: 1, round_finished: true };
  const payload = sync.buildPayload(snapshot, { compositions: [old], attempts: [attempt] });
  const newer = sync.buildPayload(snapshot, { compositions: [next] });
  assert.equal(payload.version, "3.8.0");
  const result = sync.mergeState(snapshot, payload.web_records, sync.parseBackup(JSON.stringify(newer)));
  assert.deepEqual(result.web_records.compositions, [{ ...next, completed_at: 8 }]);
  assert.deepEqual(result.web_records.attempts, [attempt]);
  assert.deepEqual(sync.mergeState(result.snapshot, result.web_records, payload), result);
  const invalid = { ...newer, web_records: { compositions: [{ ...next, completed_at: "invalid" }] } };
  assert.throws(() => sync.parseBackup(JSON.stringify(invalid)), /web_records.compositions/);
});

test("Command search ranks exact matches ahead of prefixes, substrings and fuzzy aliases", () => {
  const make = (title, tags = "") => ({ title, tags });
  const rows = [make("切换主题", "theme dark"), make("Echo chamber", "phrase echo"), make("An echo"), make("Echo"),
    make("备考准备度"), make("2026 年 · 四级试卷", "cet4 paper")];
  assert.deepEqual(tools.searchCommands(rows, "ECHO").map((row) => row.title), ["Echo", "Echo chamber", "An echo"]);
  assert.equal(tools.searchCommands(rows, "备准")[0].title, "备考准备度");
  assert.equal(tools.searchCommands(rows, "cet4 试卷")[0].title, "2026 年 · 四级试卷");
  assert.equal(tools.searchCommands(rows, "dark")[0].title, "切换主题");
  assert.deepEqual(tools.searchCommands(rows, "none"), []);
  assert.deepEqual(tools.searchCommands(rows, "", 1), rows.slice(0, 1));
});

test("Ambient tracks start only on request, bound gain, crossfade and safely degrade without AudioContext", async () => {
  const { AmbientAudio, synthesize } = VerbaAmbientAudio;
  const silence = new AmbientAudio({});
  assert.equal(await silence.play("rain"), false);
  assert.equal(silence.playing, "off");
  const sources = [];
  const gains = [];
  const node = () => ({ connect() {}, disconnect() {} });
  const property = () => ({ value: 0, cancelAndHoldAtTime() {},
    setValueAtTime(value) { this.value = value; }, linearRampToValueAtTime(value) { this.value = value; } });
  class Context {
    state = "running";
    currentTime = 6;
    destination = node();
    createBuffer(_channels, length) { const data = new Float32Array(length); return { getChannelData: () => data }; }
    createBiquadFilter() { return { ...node(), frequency: property(), Q: property() }; }
    createGain() { const gain = property(); gains.push(gain); return { ...node(), gain }; }
    createBufferSource() {
      const source = { ...node(), start() { this.started = true; }, stop(at) { this.stopped = at; } };
      sources.push(source);
      return source;
    }
  }
  const audio = new AmbientAudio({ AudioContext: Context });
  assert.equal(audio.context, null);
  assert.equal(sources.length, 0);
  assert.equal(await audio.play("rain", 500), true);
  assert.deepEqual([audio.playing, audio.volume, gains[0].value, sources[0].loop], ["rain", 100, 0.32, true]);
  await audio.play("cafe", -1);
  assert.ok(sources[0].stopped > 6);
  assert.equal(audio.playing, "cafe");
  assert.equal(gains[1].value, 0);
  await audio.play("off");
  assert.equal(audio.playing, "off");
  assert.equal(sources.length, 2);
  for (const mode of ["rain", "brown", "wind", "cafe"]) {
    const samples = synthesize(mode, 8000);
    assert.equal(samples.length, 64000);
    assert.ok(samples.some((value) => Math.abs(value) > 0.02));
    assert.ok(samples.every((value) => Number.isFinite(value) && Math.abs(value) <= 1));
    assert.ok(Math.abs(samples[0] - samples.at(-1)) < 0.20);
  }
});

test("Offline word lookup fills missing personal fields from cached books and leaves edited personal meanings first", async () => {
  const cache = async (term) => {
    assert.equal(term, "ECHO");
    return { term, meaning: "回音", ukphone: "ˈekəʊ", usphone: "ˈekoʊ" };
  };
  const partial = [];
  const mixed = await dicts.lookupLocalTerm("ECHO", [{ term: "echo", meaning: "我的释义", usphone: "mine" }],
    (row) => partial.push({ ...row }), cache);
  assert.deepEqual(partial, [{ term: "ECHO", meaning: "我的释义", usphone: "mine" }]);
  assert.deepEqual(mixed, { term: "ECHO", meaning: "我的释义", usphone: "mine", ukphone: "ˈekəʊ" });
  assert.deepEqual(await dicts.lookupLocalTerm("ECHO", [], undefined, cache),
    { term: "ECHO", meaning: "回音", ukphone: "ˈekəʊ", usphone: "ˈekoʊ" });
  assert.deepEqual(await dicts.lookupLocalTerm("absent", [], undefined, async () => { throw new Error("DB blocked"); }),
    { term: "absent" });
});

test("Focus settings validate, pick the latest edit and merge additive replica minutes idempotently", () => {
  const empty = study.normalize({}, true);
  assert.equal(study.setting(empty, "focus_minutes"), 25);
  assert.equal(study.setting(empty, "break_minutes"), 5);
  assert.equal(study.setting(empty, "focus_auto_stop_ambient"), true);
  for (const [key, values] of Object.entries({
    focus_minutes: [4, 121, 6.5, "25", true], break_minutes: [0, 31, 2.5], focus_auto_stop_ambient: [0, "true", null],
  })) for (const value of values) assert.throws(() => study.normalize({ settings: { [key]: { value, at: 1 } } }, true));
  assert.throws(() => study.normalize({ daily_stats: { "2026-12-04": { web: { focus_minutes: -1 } } } }, true));
  const first = study.normalize({}), second = study.normalize({});
  const date = new Date(2026, 11, 4), day = study.localDay(date);
  const record = (data, replica, minutes) => study.record(data, replica, "wordbook", null, false, "", { focus_minutes: minutes }, day);
  record(first, "web", 25);
  record(first, "web", 5);
  record(second, "qt", 45);
  study.setSetting(first, "focus_minutes", 45, 10);
  study.setSetting(second, "focus_minutes", 5, 20);
  study.setSetting(second, "break_minutes", 10, 21);
  study.setSetting(second, "focus_auto_stop_ambient", false, 22);
  const merged = study.merge(first, second);
  assert.equal(study.setting(merged, "focus_minutes"), 5);
  assert.equal(study.setting(merged, "break_minutes"), 10);
  assert.equal(study.setting(merged, "focus_auto_stop_ambient"), false);
  assert.equal(study.dailySummary(merged, 1, date).focus_minutes, 75);
  assert.deepEqual(plain(study.merge(merged, first)), plain(merged));
  assert.equal(study.dailySummary(merged, 1, new Date(2026, 11, 5)).focus_minutes, 0);
});

test("Focus timer pauses, finishes each deadline exactly once and skips without credit", () => {
  const { FocusTimer, FocusChime, finishFocus } = VerbaFocusTimer;
  let now = 0, autoStop = true;
  const events = [];
  const clock = new FocusTimer((phase) => phase === "focus" ? 5 : 1, (phase, minutes) => finishFocus(phase, minutes, {
    record: (count) => events.push(count), autoStop: () => autoStop,
    stopAmbient: () => events.push("stop"), chime: () => events.push("tone"),
  }), () => now);
  clock.start();
  now = 120000;
  clock.pause();
  now = 800000;
  assert.equal(clock.remaining(), 180000);
  assert.equal(clock.tick(), false);
  clock.start();
  now = 980000;
  assert.equal(clock.tick(), true);
  assert.equal(clock.tick(), false);
  assert.equal(clock.phase, "break");
  assert.deepEqual(events, [5, "stop", "tone"]);
  clock.advance();
  clock.start();
  clock.reset();
  now += 900000;
  assert.equal(clock.tick(), false);
  autoStop = false;
  clock.start();
  now += 300000;
  clock.tick();
  clock.start();
  now += 60000;
  clock.tick();
  assert.deepEqual(events, [5, "stop", "tone", 5, "tone", "tone"]);
  const chime = new FocusChime({});
  assert.equal(chime.unlock(), false);
  assert.equal(chime.play(), false);
});

test("Meaning choices are distinct, degrade for small books and quick ratings update the existing schedule", () => {
  const card = { term: "echo", meaning: "回音", stage: 1 };
  const alternatives = [" 回音 ", "重复", "重试", "重复 ", "", "修订", "习惯"].map((meaning) => ({ meaning }));
  const choices = core.meaningChoices(card, alternatives, () => 0);
  assert.deepEqual(choices, ["回音", "重复", "重试", "修订"]);
  assert.deepEqual(core.meaningChoices(card, alternatives.slice(0, 2), () => 0), ["回音", "重复"]);
  assert.deepEqual(core.meaningChoices({ term: "empty" }, alternatives), []);
  core.rateQuick(card, "known", 5);
  assert.deepEqual([card.stage, card.due, card.reviewed_at], [2, 259205, 5]);
  core.rateQuick(card, "fuzzy", 10);
  assert.deepEqual([card.stage, card.due], [2, 86410]);
  core.rateQuick(card, "forgot", 20);
  assert.deepEqual([card.stage, card.due], [0, 620]);
  const day = new Date(2026, 11, 4), local = study.localDay(day);
  const data = study.normalize({ daily_stats: { [local]: { a: { words: 19 } } } });
  study.record(data, "a", "wordbook", card, true, "", { reviews: 1 }, local);
  study.record(data, "a", "wordbook", card, false, "", {}, local, true);
  assert.deepEqual(study.wordMistakes(data, "wordbook", "echo"), { wrong_count: 1, letter_mistakes: {} });
  assert.equal(study.goalCalendar(data, 1, day).attained, 1);
});

test("Highlights validate offsets, settle tombstone ties and render overlapping text without HTML interpretation", () => {
  const highlight = { id: "one", paper_key: "p", target: "passage", start: 0, end: 11, text: "sample <img",
    color: "yellow", note: "<script>text</script>", deleted: false, updated_at: 12 };
  const overlap = { ...highlight, id: "two", start: 7, end: 12, text: "<img>", color: "blue", updated_at: 13 };
  const content = "sample <img> safe";
  const pieces = VerbaHighlights.segments(content, [overlap, highlight]);
  assert.equal(pieces.map(({ text }) => text).join(""), content);
  assert.deepEqual(pieces.map((piece) => piece.highlight?.id), ["one", "two", "two", undefined]);
  const nodes = [];
  const fakeDocument = {
    createDocumentFragment: () => ({ append: (node) => nodes.push(node) }),
    createTextNode: (value) => ({ textContent: value }),
    createElement: (tag) => ({ tag, dataset: {} }),
  };
  const container = { ownerDocument: fakeDocument, replaceChildren() {} };
  VerbaHighlights.render(container, content, [overlap, highlight], () => {});
  assert.equal(nodes.map(({ textContent }) => textContent).join(""), content);
  assert.equal(nodes.some(({ tag }) => tag === "img"), false);
  assert.match(VerbaHighlights.exportNotes("<title>", [highlight]), /&lt;script&gt;text&lt;\/script&gt;/);
  const old = { format: sync.LAN_FORMAT, study: null, vocabulary: [] };
  const snapshot = sync.mergeState(old, {}, null).snapshot;
  const payload = (row) => sync.buildPayload(snapshot, { highlights: [row] });
  assert.deepEqual(sync.mergeState(old, {}, sync.parseBackup(JSON.stringify(old))).web_records.highlights, []);
  const deleted = { ...highlight, deleted: true };
  const merged = sync.mergeState(snapshot, payload(highlight).web_records, payload(deleted));
  assert.deepEqual(merged.web_records.highlights, [deleted]);
  assert.deepEqual(sync.mergeState(merged.snapshot, merged.web_records, payload(highlight)), merged);
  assert.deepEqual(sync.mergeHighlights([deleted], [highlight]), sync.mergeHighlights([highlight], [deleted]));
  for (const invalid of [{ color: "red" }, { start: -1 }, { end: 9 }, { deleted: "true" }, { note: null }, { target: "question" }]) {
    assert.throws(() => sync.parseBackup(JSON.stringify({ ...payload(highlight), web_records: { highlights: [{ ...highlight, ...invalid }] } })),
      /web_records.highlights/);
  }
});

test("cloud endpoint inputs reject insecure authorities, credentials and traversal", () => {
  for (const url of ["http://example.org/sync", "http://127.1/sync", "http://2130706433/", "https://u:p@example.org/",
    "https://@example.org/", "https://example.org/#token", "https://example.org\\else", "file:///sync"]) {
    assert.throws(() => sync.remoteEndpoint({ mode: "custom_http", url }));
  }
  assert.equal(sync.remoteEndpoint({ mode: "custom_http", url: "http://localhost:8080/api" }), "http://localhost:8080/api");
  assert.equal(sync.remoteEndpoint({ mode: "webdav", url: "https://example.org/dav", path: "同步.json" }),
    "https://example.org/dav/%E5%90%8C%E6%AD%A5.json");
  assert.equal(sync.remoteEndpoint({ mode: "webdav", url: "https://example.org/custom.JSON" }), "https://example.org/custom.JSON");
  assert.throws(() => sync.remoteEndpoint({ mode: "webdav", url: "https://example.org", path: "a/b.json" }), /文件名/);
  assert.throws(() => sync.remoteEndpoint({ mode: "gitee_repo", repo: "alice//private" }), /owner\/repo/);
  assert.throws(() => sync.remoteEndpoint({ mode: "gitee_repo", repo: "alice/private", path: "../file" }), /路径/);
});

test("WebDAV and custom HTTP use local credentials, probe and roundtrip conditional JSON", async (t) => {
  let saved, failure, methods = [];
  t.mock.method(globalThis, "fetch", async (href, req) => {
    const method = req.method || "GET";
    methods.push(method);
    const route = new URL(href).pathname;
    assert.equal(req.redirect, "error");
    if (failure === "cors") throw new TypeError("Failed to fetch");
    if (route.startsWith("/dav")) assert.equal(req.headers.Authorization, "Basic " + Buffer.from("user:应用密码").toString("base64"));
    else assert.equal(req.headers.Authorization, undefined);
    if (failure) return new Response(null, { status: failure });
    if (method === "OPTIONS") return new Response(null, { status: 405 });
    if (method === "PROPFIND") return new Response(null, { status: 207 });
    if (method === "GET") return saved ? new Response(saved, { headers: { ETag: '"revision"' } }) : new Response(null, { status: 404 });
    assert.equal(method, "PUT");
    assert.equal(req.headers["Content-Type"], "application/json; charset=utf-8");
    if (saved) assert.equal(req.headers["If-Match"], '"revision"');
    saved = req.body;
    return new Response(null, { status: 204 });
  });
  const payload = sync.buildPayload({ vocabulary: [{ term: "echo", meaning: "回声" }] }, {});
  for (const config of [{ mode: "webdav", url: "https://store.test/dav", username: "user", token: "应用密码" },
    { mode: "custom_http", url: "https://store.test/sync" }]) {
    saved = undefined;
    methods = [];
    assert.deepEqual(await sync.verifyRemote(config), { login: "" });
    assert.deepEqual(methods, config.mode === "webdav" ? ["OPTIONS", "PROPFIND"] : ["GET"]);
    const empty = await sync.pullRemote(config);
    assert.equal(empty.payload, null);
    await sync.pushRemote(config, payload, empty);
    assert.doesNotMatch(saved, /应用密码|store\.test/);
    const remote = await sync.pullRemote(config);
    assert.equal(remote.etag, '"revision"');
    assert.deepEqual(remote.payload, payload);
    await sync.pushRemote(config, payload, remote);
    failure = 412;
    await assert.rejects(sync.pushRemote(config, payload, remote), /412.*远端已更新/);
    failure = undefined;
  }
  const cfg = { mode: "custom_http", url: "https://store.test/sync" };
  for (const [status, pattern] of [[401, /401.*认证/], [403, /403.*权限/], [409, /409.*冲突/], [404, /404.*父目录/], ["cors", /CORS.*桌面端/]]) {
    failure = status;
    await assert.rejects(sync.pushRemote(cfg, payload, { etag: '"revision"' }), pattern);
  }
});

test("Gitee verifies /user, creates with POST and updates with the read SHA", async (t) => {
  let saved;
  let version = 0;
  const calls = [];
  t.mock.method(globalThis, "fetch", async (href, req) => {
    const url = new URL(href);
    assert.equal(url.host, "gitee.com");
    calls.push(req.method || "GET");
    if (url.pathname.endsWith("/user")) {
      assert.equal(url.searchParams.get("access_token"), "private-token");
      return Response.json({ login: "alice" });
    }
    assert.equal(url.pathname, "/api/v5/repos/alice/private/contents/study/folio.json");
    if (!req.method) {
      assert.equal(url.searchParams.get("ref"), "master");
      assert.equal(url.searchParams.get("access_token"), "private-token");
      return saved ? Response.json({ content: saved, sha: String(version) }) : new Response(null, { status: 404 });
    }
    const body = JSON.parse(req.body);
    assert.equal(body.branch, "master");
    assert.equal(body.access_token, "private-token");
    assert.equal(body.sha, saved ? String(version) : undefined);
    saved = body.content;
    version += 1;
    return new Response(null, { status: 201 });
  });
  const config = { mode: "gitee_repo", repo: "alice/private", path: "study/folio.json", token: "private-token" };
  const payload = sync.buildPayload({ vocabulary: [{ term: "echo", meaning: "回音" }] }, {});
  assert.deepEqual(await sync.verifyRemote(config), { login: "alice" });
  const empty = await sync.pullRemote(config);
  assert.equal(empty.payload, null);
  await sync.pushRemote(config, payload, empty);
  const remote = await sync.pullRemote(config);
  assert.deepEqual(remote.payload, payload);
  await sync.pushRemote(config, payload, remote);
  assert.deepEqual(calls, ["GET", "GET", "POST", "GET", "PUT"]);
});

test("sync badge acknowledges only the uploaded revision of the current destination", () => {
  const cloud = { mode: "custom_http", profiles: { custom_http: { url: "https://one.test/sync" } }, token: "github" };
  const config = sync.cloudConfig(cloud);
  const key = sync.cloudTarget(config);
  assert.equal(config.token, undefined);
  sync.trackChanges(cloud, "same", "same");
  assert.equal(sync.hasUnsynced(cloud, key), false);
  sync.trackChanges(cloud, "old", "new");
  assert.equal(sync.hasUnsynced(cloud, key), true);
  const uploaded = cloud.revision;
  sync.trackChanges(cloud, "new", "newer");
  sync.markSynced(cloud, key, uploaded, 1);
  assert.equal(sync.hasUnsynced(cloud, key), true);
  sync.markSynced(cloud, key, cloud.revision, 2);
  assert.equal(sync.hasUnsynced(cloud, key), false);
  assert.equal(sync.hasUnsynced(cloud, sync.cloudTarget({ ...config, url: "https://two.test/sync" })), true);
  assert.equal(sync.hasUnsynced(cloud, ""), false);
});

test("reading scale defaults on legacy data and validates and merges in the unchanged envelope", () => {
  const empty = study.normalize({}, true);
  assert.equal(study.setting(empty, "reading_scale"), "normal");
  for (const value of [true, "huge", "", null, []]) {
    assert.throws(() => study.normalize({ settings: { reading_scale: { value, at: 1 } } }, true));
  }
  const local = study.normalize({}, true);
  const remote = study.normalize({}, true);
  study.setSetting(local, "reading_scale", "compact", 100);
  study.setSetting(remote, "reading_scale", "large", 200);
  const newer = sync.buildPayload({ vocab_study: remote }, {});
  const merged = sync.mergeState({ vocab_study: local }, {}, newer);
  assert.equal(study.setting(merged.snapshot.vocab_study, "reading_scale"), "large");
  assert.deepEqual(sync.mergeState(merged.snapshot, merged.web_records, newer), merged);
});

test("dictation aligns punctuation, case, missing, extra, and misspelled words", () => {
  const listening = window.VerbaListening;
  assert.deepEqual(listening.transcriptSentences("Good morning! Bring a map. Then wait."), ["Good morning!", "Bring a map.", "Then wait."]);
  assert.equal(listening.diffTranscript("Don't leave, Alex!", "DON’T leave alex").accuracy, 100);
  const result = listening.diffTranscript("Please bring your blue notebook.", "Please brng your notebook today");
  assert.deepEqual(result.rows.filter((row) => row.kind !== "match"), [
    { kind: "spelling", expected: "bring", typed: "brng" },
    { kind: "missing", expected: "blue" },
    { kind: "extra", typed: "today" },
  ]);
  assert.equal(result.accuracy, 40);
  assert.equal(listening.diffTranscript("one two", "").accuracy, 0);
});

test("sync preview counts both directions and never mutates its inputs", () => {
  const local = { vocabulary: [{ term: "apple", meaning: "苹果", updated_at: 10 }, { term: "pear", updated_at: 1 }] };
  const localRecords = { mastery: [{ uid: "q", resolved: false, updated_at: 3 }] };
  const remote = sync.buildPayload({ vocabulary: [{ term: "apple", meaning: "新", updated_at: 20 }, { term: "grape", updated_at: 1 }] }, {
    mastery: [{ uid: "q", resolved: true, updated_at: 4 }],
    compositions: [{ paper_key: "p", uid: "d", type: "writing", draft: "A draft", rubric_checks: [], ai_feedback: "", updated_at: 4 }],
    highlights: [{ paper_key: "p", id: "h", target: "passage", start: 0, end: 1, text: "A", color: "yellow", note: "", deleted: false, updated_at: 4 }],
  });
  const before = JSON.stringify([local, localRecords, remote]);
  const preview = sync.diffSyncPreview(local, localRecords, remote);
  assert.deepEqual(preview.incoming, { vocabulary: { added: 1, updated: 1 }, highlights: { added: 1, updated: 0 },
    compositions: { added: 1, updated: 0 }, mastery: { added: 0, updated: 1 } });
  assert.deepEqual(preview.outgoing.vocabulary, { added: 1, updated: 0 });
  assert.equal(JSON.stringify([local, localRecords, remote]), before);
});

test("the auto-sync gate suppresses overlapping work and enforces cooldown", () => {
  let now = 0;
  const gate = sync.createSyncGate(() => now, 30000);
  assert.equal(gate.begin(true), true);
  now = 32000;
  assert.equal(gate.begin(true), false);
  assert.equal(gate.begin(), false);
  gate.finish();
  assert.equal(gate.begin(true), true);
  gate.finish();
  now = 33000;
  assert.equal(gate.delay(), 29000);
  assert.equal(gate.begin(true), false);
  assert.equal(gate.begin(), true);
});

test("word tags normalize and roundtrip with LWW updates, legacy defaults, and safe exports", () => {
  assert.deepEqual(core.normalizeTags([" 高频 ", "a b", "高频"], true), ["a b", "高频"]);
  assert.deepEqual(core.tagsFromInput(core.tagsToInput(["with,comma", "with\\slash"])), ["with,comma", "with\\slash"]);
  for (const tags of ["high", [null], [""], ["x".repeat(25)], Array.from({ length: 13 }, (_, i) => "t" + i), ["line\tbreak"]]) {
    assert.throws(() => core.normalizeTags(tags, true), /标签/);
    assert.throws(() => sync.normalizeSnapshot({ vocabulary: [{ term: "word", tags }] }, true), /标签/);
  }
  const local = { vocabulary: [{ term: "word", tags: ["older"], updated_at: 1 }, { term: "legacy" }] };
  const cloud = sync.buildPayload({ vocabulary: [{ term: "WORD", tags: ["new phrase", "高频"], updated_at: 2 }] }, {});
  const merged = sync.mergeState(local, {}, cloud);
  assert.deepEqual(merged.snapshot.vocabulary.map((row) => row.tags), [["new phrase", "高频"], []]);
  assert.deepEqual(sync.mergeState(merged.snapshot, merged.web_records, cloud), merged);
  assert.deepEqual(page.searchWords(merged.snapshot.vocabulary, "word", "高频").map((row) => row.term), ["WORD"]);
  assert.equal(tools.wordExport(merged.snapshot.vocabulary, "tsv").split("\n")[1].split("\t").at(-1), "verba-folio new_phrase 高频");
  assert.match(tools.wordExport([{ term: "word", tags: ["<x>*"] }], "md"), /&lt;x&gt;\\\*/);
  const cleared = sync.buildPayload({ vocabulary: [{ term: "word", tags: [], updated_at: 3 }] }, {});
  assert.deepEqual(sync.mergeState(merged.snapshot, {}, cleared).snapshot.vocabulary[0].tags, []);
});

test("paper workshop parses bilingual layouts, rejects malformed rows and exports schema fields", () => {
  const builder = VerbaPaperBuilder;
  const text = "\uFEFF阅读短文：Our class met early.\r\n\r\n听力原文: We heard a bell.\r\nQuestions\r\n1. When?\r\nA. Early\r\nB) Late\r\nAnswer: a.\r\nExplanation: It was early.\r\n(2) What?\r\nA、 A bell\r\nB. A phone\r\n答案：A\r\n3) Where?\r\nA. In class\r\nB. Outside\r\n答案: A";
  const meta = { id: "built-paper", title: "<练习>", level: "cet4", tasks: [{ q_no: 4, type: "writing", prompt: "Write a note." }] };
  const paper = builder.parsePaperText(text, meta);
  assert.equal(paper.passage, "Our class met early.");
  assert.equal(paper.transcript, "We heard a bell.");
  assert.deepEqual(paper.questions.map((row) => row.q_no), [1, 2, 3]);
  assert.equal(paper.questions[0].explanation, "It was early.");
  const doc = builder.paperDocument(paper);
  assert.deepEqual(tools.normalizePaper(doc), paper);
  const long = tools.normalizePaper({ ...doc, questions: [{ ...doc.questions[0], options: ["x".repeat(3000), "B"] }] });
  assert.deepEqual(tools.normalizePaper(long), long);
  assert.equal(builder.paperDocument(long).questions[0].options[0].length, 3000);
  assert.equal(Object.hasOwn(doc, "paper_key"), false);
  assert.deepEqual(doc.questions[1].options, ["A bell", "A phone"]);
  assert.throws(() => builder.parsePaperText(text.replace("答案：A", "答案：Z"), meta), /答案/);
  assert.throws(() => builder.parsePaperText(text.replace("B) Late", "C) Late"), meta), /选项/);
  assert.throws(() => builder.parsePaperText(text.replace("(2)", "(1)"), meta), /不重复/);
});

test("shape lookup ranks transpositions, deduplicates terms and stays bounded on a large deck", () => {
  const rows = [
    { term: "form", meaning: "形态" }, { term: " FROM " }, { term: "foam" }, { term: "four" },
    { term: "fOrm", meaning: "重复" }, { term: "formal" }, { term: "fo" },
    ...Array.from({ length: 4300 }, (_, i) => ({ term: "zz" + [i % 26, Math.floor(i / 26) % 26, Math.floor(i / 676)].map((n) => String.fromCharCode(97 + n)).join("") })),
  ];
  assert.deepEqual(core.similarWords("from", rows).map((row) => row.term), ["form", "foam", "fo"]);
  assert.deepEqual(core.similarWords("cat", [{ term: "acts" }, { term: "act" }, { term: "cats" }, { term: "bat" }], 2).map((row) => row.term), ["cats", "bat"]);
  assert.ok(core.similarWords("cat", [{ term: "act" }]).length);
  assert.deepEqual(core.similarWords("ab", rows), []);
});

test("weekly and monthly review use adjacent local days and merge per-replica missed letters", () => {
  const left = study.normalize({ settings: { daily_goal: { value: 5, at: 1 } } });
  const right = study.normalize({});
  for (const [data, device] of [[left, "one"], [right, "two"]]) {
    study.record(data, device, "wordbook", { term: "form" }, false, "f>d", { words: 2, reviews: 1, errors: 1, keystrokes: 2, focus_minutes: 5 }, "2025-01-01");
  }
  study.record(left, "one", "wordbook", null, false, "f>g", { words: 1, errors: 1, keystrokes: 1 }, "2024-12-29");
  study.record(left, "one", "wordbook", null, false, "b>g", { errors: 1, keystrokes: 1 }, "2025-01-04");
  const merged = study.merge(study.merge(left, right), right);
  assert.equal(study.normalize(merged, true).daily_stats["2025-01-01"].one.missed_F, 1);
  assert.throws(() => study.normalize({ daily_stats: { "2025-01-01": { one: { missed_F: -1 } } } }, true), /数值/);
  const stamp = (y, m, d) => +new Date(y, m, d, 11) / 1000;
  const mastery = [{ uid: "done", resolved: true, updated_at: stamp(2025, 0, 2) },
    { uid: "reopened", resolved: true, updated_at: stamp(2024, 11, 31) },
    { uid: "reopened", resolved: false, updated_at: stamp(2025, 0, 1) }];
  const compositions = [{ paper_key: "p", uid: "q", completed_at: stamp(2024, 11, 29) },
    { paper_key: "p", uid: "q2" }];
  const report = study.periodReport(merged, 7, new Date(2025, 0, 5), { mastery, compositions });
  assert.deepEqual([report.current.start, report.current.end, report.previous.start, report.previous.end],
    ["2024-12-30", "2025-01-05", "2024-12-23", "2024-12-29"]);
  assert.deepEqual([report.current.words, report.current.reviews, report.current.goal_days, report.current.focus_minutes,
    report.current.resolved_questions, report.delta.words, report.delta.compositions], [4, 2, 1, 10, 1, 3, -1]);
  assert.deepEqual(report.current.top_letters, [["F", 2], ["B", 1]]);
  assert.deepEqual(report.delta.top_letters, [["F", 1], ["B", 1]]);
  assert.equal(study.periodReport(merged, 30, new Date(2025, 0, 5), { compositions }).current.compositions, 1);
  assert.match(tools.periodReportMarkdown(report, "<img>\n# heading"), /&lt;img&gt; \\# heading/);
});

test("encrypted envelopes are randomized, authenticated and reject insecure contexts", async (t) => {
  const payload = sync.buildPayload({ vocabulary: [{ term: "serene", meaning: "静谧 🌧" }] }, {});
  const phrase = "  口令 🔐 é ";
  assert.equal(await sync.encryptPayload(payload, ""), payload);
  const [first, second] = await Promise.all([sync.encryptPayload(payload, phrase), sync.encryptPayload(payload, phrase)]);
  assert.equal(first.format, "verba-folio-encrypted-1");
  assert.equal(first.iterations, 210000);
  assert.equal(Buffer.from(first.salt, "base64").length, 16);
  assert.equal(Buffer.from(first.iv, "base64").length, 12);
  assert.notEqual(first.ciphertext, second.ciphertext);
  assert.notEqual(first.salt, second.salt);
  assert.notEqual(first.iv, second.iv);
  assert.doesNotMatch(JSON.stringify(first), /口令|静谧|serene/);
  assert.deepEqual(await sync.decryptPayload(first, phrase), payload);
  await assert.rejects(sync.decryptPayload(first, ""), /填写同步口令/);
  await assert.rejects(sync.decryptPayload(first, phrase.trim()), /同步口令错误/);
  await assert.rejects(sync.decryptPayload({ ...first, iterations: 210001 }, phrase), /信封格式无效/);
  const corrupt = Buffer.from(first.ciphertext, "base64");
  corrupt[0] ^= 1;
  await assert.rejects(sync.decryptPayload({ ...first, ciphertext: corrupt.toString("base64") }, phrase), /已损坏/);
  assert.throws(() => sync.mergeState({}, {}, first), /先解密/);
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, "crypto");
  Object.defineProperty(globalThis, "crypto", { value: undefined, configurable: true });
  try {
    const request = t.mock.method(globalThis, "fetch", async () => { throw new Error("should not request"); });
    await assert.rejects(sync.pushRemote({ mode: "custom_http", url: "https://private.test/sync", passphrase: phrase }, payload), /Web Crypto/);
    assert.equal(request.mock.callCount(), 0);
    assert.equal(await sync.encryptPayload(payload, ""), payload);
  } finally {
    Object.defineProperty(globalThis, "crypto", descriptor);
  }
});

test("five providers store encrypted archives and wrong or missing phrases stop upload before writes", async (t) => {
  const payload = sync.buildPayload({ vocabulary: [{ term: "folio", meaning: "书页" }] }, {});
  const phrase = "密码 and spaces ";
  for (const config of [
    { mode: "gist", token: "fake" }, { mode: "repo", token: "fake", repo: "owner/private" },
    { mode: "webdav", url: "https://example.test/dav", token: "fake", username: "reader" },
    { mode: "gitee_repo", token: "fake", repo: "owner/private" },
    { mode: "custom_http", url: "https://example.test/sync" },
  ]) {
    let wire, writes = 0;
    const fetch = t.mock.method(globalThis, "fetch", async (href, req) => {
      const method = req.method || "GET";
      const pathname = new URL(href).pathname;
      if (method === "GET") {
        if (pathname === "/gists") return Response.json(wire ? [{ id: "gist1", files: { "verba-folio-sync.json": {} } }] : []);
        if (!wire) return new Response(null, { status: 404 });
        if (pathname === "/gists/gist1") return Response.json({ id: "gist1", files: { "verba-folio-sync.json": { content: wire } } });
        if (pathname.includes("/repos/")) return Response.json({ sha: "sha", content: Buffer.from(wire).toString("base64") });
        return new Response(wire, { headers: { ETag: '"wire"' } });
      }
      writes++;
      const value = JSON.parse(req.body);
      wire = pathname.startsWith("/gists") ? value.files["verba-folio-sync.json"].content
        : pathname.includes("/repos/") ? Buffer.from(value.content, "base64").toString() : req.body;
      return Response.json({ id: "gist1", content: { sha: "sha" } });
    });
    const encrypted = { ...config, passphrase: phrase };
    await sync.pushRemote(encrypted, payload);
    assert.equal(JSON.parse(wire).format, "verba-folio-encrypted-1");
    assert.doesNotMatch(wire, /书页|密码 and spaces |"term"/);
    const remote = await sync.pullRemote(encrypted);
    assert.deepEqual(remote.payload, payload);
    assert.equal(sync.diffSyncPreview({}, {}, remote.payload).incoming.vocabulary.added, 1);
    await assert.rejects(sync.pushRemote(config, payload), /填写同步口令/);
    await assert.rejects(sync.pushRemote({ ...config, passphrase: "wrong" }, payload), /同步口令错误/);
    assert.equal(writes, 1);
    fetch.mock.restore();
  }
});

test("encrypted local backups roundtrip and reject missing or wrong passphrases", async () => {
  const payload = sync.buildPayload({ vocabulary: [{ term: "archive", meaning: "档案", stage: 2 }] }, {});
  const plainText = await sync.serializeBackupAsync(payload, "");
  assert.equal(JSON.parse(plainText).format, sync.SYNC_FORMAT);
  assert.equal((await sync.parseBackupAsync(plainText, "")).snapshot.vocabulary[0].term, "archive");

  const cipherText = await sync.serializeBackupAsync(payload, "local-secret-35");
  assert.equal(JSON.parse(cipherText).format, sync.ENCRYPTED_FORMAT);
  assert.doesNotMatch(cipherText, /档案|local-secret-35/);
  const decoded = await sync.parseBackupAsync(cipherText, "local-secret-35");
  assert.equal(decoded.snapshot.vocabulary[0].term, "archive");
  await assert.rejects(sync.parseBackupAsync(cipherText, ""), /填写同步口令/);
  await assert.rejects(sync.parseBackupAsync(cipherText, "wrong-key"), /同步口令错误/);
});

test("srsForecast buckets mastery stages and predicts 7-day due workload", () => {
  const base = new Date(2026, 11, 6, 10, 0, 0).getTime() / 1000;
  const day = 86400;
  const forecast = core.srsForecast([
    { term: "a", stage: 0, due: 0 },
    { term: "b", stage: 1, due: base - 3600 },
    { term: "c", stage: 2, due: base + 3600 },
    { term: "d", stage: 3, due: base + day },
    { term: "e", stage: 4, due: base + 3 * day },
    { term: "f", stage: 5, due: base + 6 * day },
    { term: "g", stage: 6, due: base + 12 * day },
  ], base);
  assert.equal(forecast.total, 7);
  assert.equal(forecast.new, 1);
  assert.equal(forecast.learning, 2);
  assert.equal(forecast.familiar, 2);
  assert.equal(forecast.mastered, 2);
  assert.equal(forecast.due_today, 3);
  assert.equal(forecast.next_7_days.length, 7);
  assert.deepEqual(forecast.next_7_days.map((d) => d.count), [3, 1, 0, 1, 0, 0, 1]);
});

test("phrasebook filters highlights across papers and exports safe grouped Markdown", () => {
  const papers = [
    { paper_key: "p1", title: "Paper <One>" },
    { paper_key: "p2", title: "Paper Two" },
  ];
  const rows = [
    { id: "h1", paper_key: "p1", target: "passage", start: 0, end: 5, text: "Alpha", color: "yellow", note: "note 1", deleted: false, updated_at: 10 },
    { id: "h2", paper_key: "p2", target: "transcript", start: 0, end: 4, text: "Beta", color: "green", note: "<script>", deleted: false, updated_at: 20 },
    { id: "h3", paper_key: "p1", target: "passage", start: 0, end: 5, text: "Ghost", color: "blue", note: "", deleted: true, updated_at: 30 },
  ];
  assert.deepEqual(window.VerbaHighlights.filterHighlights(rows, papers).map((r) => r.id), ["h2", "h1"]);
  assert.deepEqual(window.VerbaHighlights.filterHighlights(rows, papers, { color: "yellow" }).map((r) => r.id), ["h1"]);
  assert.deepEqual(window.VerbaHighlights.filterHighlights(rows, papers, { query: "beta" }).map((r) => r.id), ["h2"]);
  const md = window.VerbaHighlights.exportAllNotes(rows, papers);
  assert.match(md, /# 素笺研习 · 精读摘抄本/);
  assert.match(md, /Paper &lt;One&gt;/);
  assert.match(md, /&lt;script&gt;/);
  assert.doesNotMatch(md, /Ghost|<script>/);
});

const listeningTrack = {
  filename: "cet4-2025-12-set1.m4a",
  url: "https://github.com/dkvkvk/verba-folio/releases/download/cet-listening-tracks-v1.5.0/cet4-2025-12-set1.m4a",
};

test("listening source candidates follow custom, same-origin, edited mirrors and Release order", () => {
  const { buildCandidates } = VerbaListening;
  const settings = { base: "https://audio.example/cet", mirrors: [
    "https://mirror.example/", "https://proxy.example/?target={url}", "https://mirror.example/",
  ] };
  assert.deepEqual(buildCandidates(listeningTrack, settings).map(({ url }) => url), [
    "https://audio.example/cet/" + listeningTrack.filename,
    "./content/audio/" + listeningTrack.filename,
    "https://mirror.example/" + listeningTrack.url,
    "https://proxy.example/?target=" + encodeURIComponent(listeningTrack.url),
    listeningTrack.url,
  ]);
  assert.deepEqual(buildCandidates(listeningTrack, {
    base: "https://proxy.example/{url}", mirrors: [],
  }).map(({ url }) => url), [
    "https://proxy.example/" + listeningTrack.url, "./content/audio/" + listeningTrack.filename, listeningTrack.url,
  ]);
  assert.deepEqual(buildCandidates({ ...listeningTrack, filename: "../escape.m4a" }, settings), []);
  assert.deepEqual(buildCandidates({ ...listeningTrack, url: "https://github.com.example/asset.m4a" }, settings), []);
  assert.deepEqual(buildCandidates(listeningTrack, { base: "", mirrors: ["https://mirror.example/"] },
    { defaultBase: "https://site-cdn.example/cet/", sameOrigin: false }).map(({ url }) => url),
  ["https://site-cdn.example/cet/" + listeningTrack.filename, "https://mirror.example/" + listeningTrack.url, listeningTrack.url]);
});

test("custom listening bases reject injected URLs, credentialed URLs and unsafe template placements", () => {
  const { sourcePattern } = VerbaListening;
  for (const value of [
    "javascript:alert(1)", "http://plain.example/", "https://name:password@proxy.example/",
    "https://@proxy.example/", "https://proxy.example/path#fragment", "https://proxy.example?q=x",
    "https://{url}.proxy.example/", "https://proxy.example/{url}/{url}",
    "https://proxy.example/a/../{url}/..", "https://proxy.example\\@other.example/{url}",
  ]) assert.throws(() => sourcePattern(value), undefined, value);
  assert.equal(sourcePattern("https://storage.example/path/%E9%9F%B3/").pattern, "https://storage.example/path/%E9%9F%B3/");
});

test("listening watchdog advances on timeout and media error and remembers only played nodes", () => {
  const { buildCandidates, createFailover, preferCandidate } = VerbaListening;
  const candidates = buildCandidates(listeningTrack, { base: "https://audio.example/", mirrors: ["https://mirror.example"] });
  const jobs = new Map();
  const attempts = [];
  let saved, end;
  const chain = createFailover(candidates, {
    start: (candidate, detail) => attempts.push([candidate.label, detail.reason]),
    exhausted: (reason) => { end = reason; },
    onPlaying: ({ id }) => { saved = { id, until: 1200 }; },
    timeout: 7500,
    schedule: (action, wait) => { assert.equal(wait, 7500); jobs.set(action, action); return action; },
    unschedule: (handle) => jobs.delete(handle),
  });
  chain.start();
  jobs.values().next().value();
  chain.fail("加载失败");
  chain.ready();
  assert.equal(jobs.size, 0);
  assert.equal(saved, undefined);
  assert.deepEqual(attempts, [["自定义音频源", ""], ["同源音频", "超时"], ["镜像 1", "加载失败"]]);
  chain.playing();
  assert.deepEqual(preferCandidate(candidates, saved, 1199), [candidates[2], ...candidates.slice(0, 2), candidates[3]]);
  assert.deepEqual(preferCandidate(candidates, saved, 1200), candidates);
  chain.wait(() => true);
  jobs.values().next().value();
  assert.equal(attempts.length, 3);
  chain.fail("超时");
  chain.fail("加载失败");
  assert.equal(end, "加载失败");
  assert.equal(jobs.size, 0);
});
