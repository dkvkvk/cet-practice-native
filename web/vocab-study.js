// Mergeable study metadata. Cumulative counters are kept per replica so repeated syncs are idempotent.
(function (root) {
  "use strict";

  const core = root.VerbaVocabCore;
  const PERSONAL_BOOK = "wordbook";
  const MAX_STUDY_BYTES = 2 * 1024 * 1024;
  const MAX_COUNT = 1000000000;
  const MAX_TIMESTAMP = 4102444800000;
  const MAX_BOOKS = 256;
  const MAX_DAYS = 366;
  const MAX_REPLICAS = 32;
  const ARCHIVED = "archived";
  const MAX_PAIRS = 64;
  const REPLICA = /^[a-z0-9-]{1,32}$/;
  const LETTER_PAIR = /^[ -~]>[ -~]$/;
  const LOCAL_BOOK = /^local-[0-9a-f]{64}$/;
  const DAILY_METRICS = [...core.METRICS, "reviews", "focus_minutes"];
  const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
  const DAILY_COUNTERS = [...DAILY_METRICS, ...Array.from(LETTERS, (letter) => "missed_" + letter)];
  const SETTINGS = {
    accent: "us", auto_read: false, repeat_audio: false, key_sound: true, error_sound: false,
    peek: true, ignore_case: true, shuffle: false, mask: "hideAll", active_book: "",
    dictation_show_phonetics: false, loop_times: 1,
    key_sound_style: "mechanical", key_sound_volume: 70,
    dictation_cloze: true, daily_goal: 20, theme_mode: "system", reading_scale: "normal",
    exam_target: "cet6", exam_date: "", ambient_sound: "off", ambient_volume: 35,
    focus_minutes: 25, break_minutes: 5, focus_auto_stop_ambient: true,
  };
  const own = (map, key) => Object.prototype.hasOwnProperty.call(map, key);
  const lookup = (map, key, fallback) => own(map, key) ? map[key] : fallback;
  const newMap = () => Object.create(null);
  const union = (a, b) => Array.from(new Set([...Object.keys(a), ...Object.keys(b)])).sort();

  function object(value, strict) {
    if (core.isObject(value)) return value;
    if (strict) throw new Error("拼写学习记录格式无效。");
    return {};
  }

  function integer(value, limit = MAX_COUNT, strict = false) {
    if (Number.isInteger(value) && value >= 0 && value <= limit) return value;
    if (strict) throw new Error("拼写学习记录中的数值无效。");
    return 0;
  }

  function entries(value, validKey, limit, strict) {
    const source = object(value, strict);
    const all = Object.keys(source);
    const keys = all.filter(validKey).sort();
    if (strict && (keys.length !== all.length || (limit !== undefined && keys.length > limit))) {
      throw new Error("拼写学习记录的索引无效或过多。");
    }
    return keys.slice(0, limit).map((key) => [key, source[key]]);
  }

  function validTerm(key) {
    return Boolean(key) && Array.from(key).length <= 160 && key === core.wordKey(key) &&
      !/[\x00-\x1f\x7f-\x9f\uD800-\uDFFF]/u.test(key);
  }

  function validExamDate(key) {
    if (typeof key !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(key) || key < "0001-01-01") return false;
    const day = new Date(key + "T00:00:00Z");
    return Number.isFinite(day.getTime()) && day.toISOString().slice(0, 10) === key;
  }

  function validDay(key) {
    return key >= "1970-01-01" && validExamDate(key);
  }

  function validSetting(key, value) {
    if (key === "accent") return value === "us" || value === "uk";
    if (key === "mask") return typeof value === "string" && own(core.MASKS, value);
    if (key === "active_book") return value === "" || core.validBookId(value);
    if (key === "loop_times") return Number.isInteger(value) && [0, 1, 3, 5].includes(value);
    if (key === "key_sound_style") return value === "soft" || value === "mechanical";
    if (key === "key_sound_volume") return Number.isInteger(value) && value >= 0 && value <= 100;
    if (key === "focus_minutes") return Number.isInteger(value) && value >= 5 && value <= 120;
    if (key === "break_minutes") return Number.isInteger(value) && value >= 1 && value <= 30;
    if (key === "daily_goal") return Number.isInteger(value) && value >= 5 && value <= 200;
    if (key === "exam_target") return ["cet4", "cet6", "kaoyan1", "kaoyan2"].includes(value);
    if (key === "exam_date") return value === "" || validExamDate(value);
    if (key === "ambient_sound") return ["off", "rain", "brown", "wind", "cafe"].includes(value);
    if (key === "ambient_volume") return Number.isInteger(value) && value >= 0 && value <= 100;
    if (key === "reading_scale") return ["compact", "normal", "large"].includes(value);
    if (key === "theme_mode") return ["system", "light", "dark"].includes(value);
    return typeof value === "boolean";
  }

  function letterCounts(raw, strict = false) {
    const result = {};
    for (const [key, value] of entries(raw, (key) => LETTER_PAIR.test(key), MAX_PAIRS, strict)) {
      const count = integer(value, MAX_COUNT, strict);
      if (count) result[key] = count;
    }
    return result;
  }

  function cardMistakes(row, strict = false) {
    const count = integer(lookup(row, "wrong_count", 0), MAX_COUNT, strict);
    const pairs = letterCounts(lookup(row, "letter_mistakes", {}), strict);
    return { ...(count ? { wrong_count: count } : {}), ...(Object.keys(pairs).length ? { letter_mistakes: pairs } : {}) };
  }

  function counters(raw, word, strict) {
    const row = object(raw, strict);
    if (word) {
      const count = integer(lookup(row, "count", 0), MAX_COUNT, strict);
      const letters = letterCounts(lookup(row, "letters", {}), strict);
      return count || Object.keys(letters).length ? { count, ...(Object.keys(letters).length ? { letters } : {}) } : null;
    }
    const counts = {};
    for (const key of DAILY_COUNTERS) {
      const count = integer(lookup(row, key, 0), MAX_COUNT, strict);
      if (count) counts[key] = count;
    }
    if ((counts.errors || 0) > (counts.keystrokes || 0)) {
      if (strict) throw new Error("错误按键数不能超过总按键数。");
      if (counts.keystrokes) counts.errors = counts.keystrokes;
      else delete counts.errors;
    }
    return Object.keys(counts).length ? counts : null;
  }

  function normalizeReplicas(raw, word, strict) {
    const flat = newMap();
    const sources = (value) => entries(value, (key) => REPLICA.test(key), undefined, strict);
    for (const [id, value] of sources(raw)) {
      const counts = counters(value, word, strict);
      if (id === ARCHIVED && core.isObject(value) && own(value, "members")) {
        const members = sources(value.members).map(([member, row]) => [member, counters(row, word, strict)])
          .filter(([, entry]) => entry);
        for (const [member, entry] of members) flat[member] = maxCounter(flat[member], entry, word);
        if (!members.length && counts) flat[id] = counts;
      } else if (counts) flat[id] = maxCounter(flat[id], counts, word);
    }
    return compactReplicas(flat, word);
  }

  function normalizeBook(raw, strict) {
    raw = object(raw, strict);
    const book = {};
    if (own(raw, "chapter")) {
      const chapter = integer(raw.chapter, core.MAX_WORDS / core.CHAPTER_SIZE, strict);
      if (strict && !chapter) throw new Error("词书章节编号无效。");
      book.chapter = chapter || 1;
      book.chapter_at = integer(lookup(raw, "chapter_at", 0), MAX_TIMESTAMP, strict);
    }
    if (own(raw, "local")) {
      const local = object(raw.local, strict);
      const name = core.textField(local.name, 120);
      const length = integer(local.length, core.MAX_WORDS, strict);
      if (name && length) book.local = { name, length, at: integer(lookup(local, "at", 0), MAX_TIMESTAMP, strict) };
      else if (strict) throw new Error("本地词书目录信息无效。");
    }
    const learned = lookup(raw, "learned", []);
    const terms = Array.isArray(learned)
      ? learned.slice(0, core.MAX_WORDS).filter((term) => typeof term === "string" && validTerm(term)) : [];
    if (strict && (!Array.isArray(learned) || terms.length !== learned.length)) {
      throw new Error("已学词记录格式无效或过多。");
    }
    if (terms.length) book.learned = Array.from(new Set(terms)).sort();
    const wrong = newMap();
    for (const [term, records] of entries(lookup(raw, "wrong", {}), validTerm, core.MAX_WORDS, strict)) {
      const replicas = normalizeReplicas(records, true, strict);
      if (Object.keys(replicas).length) wrong[term] = replicas;
    }
    if (Object.keys(wrong).length) book.wrong = wrong;
    return book;
  }

  function normalize(raw, strict = false) {
    raw = object(raw, strict);
    const book_progress = newMap();
    for (const [id, source] of entries(lookup(raw, "book_progress", {}), core.validBookId, MAX_BOOKS, strict)) {
      const book = normalizeBook(source, strict);
      if (book.local && !LOCAL_BOOK.test(id)) {
        if (strict) throw new Error("本地词书编号无效。");
        delete book.local;
      }
      if (Object.keys(book).length) book_progress[id] = book;
    }
    const daily_stats = newMap();
    const daily = object(lookup(raw, "daily_stats", {}), strict);
    const dates = Object.keys(daily);
    const days = dates.filter(validDay).sort().slice(-MAX_DAYS);
    if (strict && days.length !== dates.length) throw new Error("每日拼写记录的日期无效或过多。");
    for (const day of days) {
      const replicas = normalizeReplicas(daily[day], false, strict);
      if (Object.keys(replicas).length) daily_stats[day] = replicas;
    }
    const settings = {};
    const settingsSource = object(lookup(raw, "settings", {}), strict);
    for (const [key, rawEntry] of entries(settingsSource, (key) => own(SETTINGS, key), Object.keys(SETTINGS).length, false)) {
      const entry = object(rawEntry, strict);
      const stamp = integer(lookup(entry, "at", 0), MAX_TIMESTAMP, strict);
      if (validSetting(key, entry.value)) settings[key] = { value: entry.value, at: stamp };
      else if (strict) throw new Error("拼写练习设置无效。");
    }
    const cleared = newMap();
    for (const [term, rawEntry] of entries(lookup(raw, "cleared", {}), validTerm, core.MAX_WORDS, strict)) {
      const entry = object(rawEntry, strict);
      const stamp = integer(entry.at, MAX_TIMESTAMP, strict);
      if (stamp && typeof entry.value === "boolean") cleared[term] = { value: entry.value, at: stamp };
      else if (strict) throw new Error("错词攻克记录无效。");
    }
    return { book_progress, daily_stats, settings, ...(Object.keys(cleared).length ? { cleared } : {}) };
  }

  function checkSyncStudy(study) {
    if (new TextEncoder().encode(JSON.stringify(study)).byteLength > MAX_STUDY_BYTES) {
      throw new Error("拼写学习记录超过 2 MiB，请先导出文件备份。");
    }
  }

  function maxCounts(a = {}, b = {}, limit) {
    const result = {};
    for (const key of union(a, b).slice(0, limit)) result[key] = Math.max(lookup(a, key, 0), lookup(b, key, 0));
    return result;
  }

  function mergeCardMistakes(a, b) {
    const first = cardMistakes(a);
    const second = cardMistakes(b);
    const count = Math.max(first.wrong_count || 0, second.wrong_count || 0);
    const pairs = maxCounts(first.letter_mistakes, second.letter_mistakes, MAX_PAIRS);
    return { ...(count ? { wrong_count: count } : {}), ...(Object.keys(pairs).length ? { letter_mistakes: pairs } : {}) };
  }

  function maxCounter(a = {}, b = {}, word) {
    if (!word) return maxCounts(a, b, DAILY_COUNTERS.length);
    const count = Math.max(a.count || 0, b.count || 0);
    const letters = maxCounts(a.letters, b.letters, MAX_PAIRS);
    return { count, ...(Object.keys(letters).length ? { letters } : {}) };
  }

  function sumCounters(rows, word) {
    const totals = {};
    const letters = {};
    for (const row of rows) {
      if (word) {
        totals.count = (totals.count || 0) + row.count;
        for (const [key, value] of Object.entries(row.letters || {})) letters[key] = (letters[key] || 0) + value;
      } else {
        for (const [key, value] of Object.entries(row)) totals[key] = (totals[key] || 0) + value;
      }
    }
    if (Object.keys(letters).length) totals.letters = letters;
    return totals;
  }

  function boundedTotals(rows, word) {
    const { letters, ...counts } = sumCounters(rows, word);
    for (const key of Object.keys(counts)) counts[key] = Math.min(MAX_COUNT, counts[key]);
    if (letters) {
      counts.letters = Object.fromEntries(Object.keys(letters).sort().slice(0, MAX_PAIRS)
        .map((key) => [key, Math.min(MAX_COUNT, letters[key])]));
    }
    return counts;
  }

  function compactReplicas(flat, word) {
    const keys = Object.keys(flat);
    if (keys.length <= MAX_REPLICAS && !own(flat, ARCHIVED)) return flat;
    const ids = keys.filter((key) => key !== ARCHIVED).sort();
    const active = newMap();
    const members = newMap();
    for (const [index, id] of ids.entries()) (index < MAX_REPLICAS - 1 ? active : members)[id] = flat[id];
    if (own(flat, ARCHIVED)) members[ARCHIVED] = flat[ARCHIVED];
    const bucket = boundedTotals(Object.values(members), word);
    // Older clients can read the totals. Keep individual counters to deduplicate stale replicas.
    if (Object.keys(members).some((id) => id !== ARCHIVED)) bucket.members = members;
    active[ARCHIVED] = bucket;
    return active;
  }

  function unfoldReplicas(replicas, other, word = false) {
    const flat = Object.assign(newMap(), replicas);
    const bucket = flat[ARCHIVED];
    delete flat[ARCHIVED];
    if (!bucket) return flat;
    if (bucket.members) Object.assign(flat, bucket.members);
    else if (other && other.members) {
      // v2.6 may echo the aggregate by itself. Count only any unattributed excess.
      const known = sumCounters(Object.values(other.members), word);
      const extra = {};
      for (const [key, value] of Object.entries(bucket)) {
        if (key !== "letters" && value > (known[key] || 0)) extra[key] = value - (known[key] || 0);
      }
      if (word) {
        const letters = {};
        for (const [key, value] of Object.entries(bucket.letters || {})) {
          const previous = (known.letters || {})[key] || 0;
          if (value > previous) letters[key] = value - previous;
        }
        extra.count = extra.count || 0;
        if (Object.keys(letters).length) extra.letters = letters;
      } else if ((extra.errors || 0) > (extra.keystrokes || 0)) {
        extra.keystrokes = extra.errors;
      }
      if (Object.values(extra).some(Boolean)) {
        const baseline = other.members[ARCHIVED];
        flat[ARCHIVED] = boundedTotals(baseline ? [baseline, extra] : [extra], word);
      }
    } else flat[ARCHIVED] = bucket;
    return flat;
  }

  function mergeReplicas(a, b, word = false) {
    const first = unfoldReplicas(a, b[ARCHIVED], word);
    const second = unfoldReplicas(b, a[ARCHIVED], word);
    const result = newMap();
    for (const id of union(first, second)) result[id] = maxCounter(first[id], second[id], word);
    return compactReplicas(result, word);
  }

  function newer(a, b, fields) {
    if (!a) return b;
    if (!b) return a;
    for (const key of fields) {
      if (a[key] !== b[key]) return a[key] > b[key] ? a : b;
    }
    return a;
  }

  function mergeBook(a, b) {
    const result = {};
    const latest = newer(a.chapter ? a : null, b.chapter ? b : null, ["chapter_at", "chapter"]);
    if (latest) {
      result.chapter = latest.chapter;
      result.chapter_at = latest.chapter_at;
    }
    const local = newer(a.local, b.local, ["at", "name", "length"]);
    if (local) result.local = local;
    const learned = Array.from(new Set([...(a.learned || []), ...(b.learned || [])])).sort().slice(0, core.MAX_WORDS);
    if (learned.length) result.learned = learned;
    const aw = a.wrong || {};
    const bw = b.wrong || {};
    const wrong = newMap();
    for (const key of union(aw, bw).slice(0, core.MAX_WORDS)) {
      wrong[key] = mergeReplicas(lookup(aw, key, {}), lookup(bw, key, {}), true);
    }
    if (Object.keys(wrong).length) result.wrong = wrong;
    return result;
  }

  function merge(left, right) {
    const a = normalize(left);
    const b = normalize(right);
    const book_progress = newMap();
    const daily_stats = newMap();
    const settings = {};
    for (const id of union(a.book_progress, b.book_progress).slice(0, MAX_BOOKS)) {
      book_progress[id] = mergeBook(lookup(a.book_progress, id, {}), lookup(b.book_progress, id, {}));
    }
    for (const day of union(a.daily_stats, b.daily_stats).slice(-MAX_DAYS)) {
      daily_stats[day] = mergeReplicas(lookup(a.daily_stats, day, {}), lookup(b.daily_stats, day, {}));
    }
    for (const key of union(a.settings, b.settings)) settings[key] = newer(a.settings[key], b.settings[key], ["at", "value"]);
    const ac = a.cleared || newMap();
    const bc = b.cleared || newMap();
    const cleared = newMap();
    const clearedTerms = union(ac, bc);
    if (clearedTerms.length > core.MAX_WORDS) throw new Error("错词攻克记录已达上限。");
    // Restores also carry timestamps so an older backup cannot undo either action.
    for (const term of clearedTerms) {
      cleared[term] = newer(ac[term], bc[term], ["at", "value"]);
    }
    return { book_progress, daily_stats, settings, ...(Object.keys(cleared).length ? { cleared } : {}) };
  }

  function book(study, id) {
    return lookup(study.book_progress, id, {});
  }

  function setting(study, key) {
    return own(study.settings, key) ? study.settings[key].value : SETTINGS[key];
  }

  function setSetting(study, key, value, now = Date.now()) {
    if (own(SETTINGS, key) && validSetting(key, value) && setting(study, key) !== value) {
      const previous = lookup(study.settings, key, { at: 0 }).at;
      study.settings[key] = { value, at: Math.max(now, previous + 1) };
    }
  }

  function setCleared(study, term, value, now = Date.now()) {
    const key = core.wordKey(term);
    const cleared = study.cleared && Object.getPrototypeOf(study.cleared) === null
      ? study.cleared : Object.assign(newMap(), study.cleared);
    const previous = lookup(cleared, key, null);
    if (!validTerm(key) || typeof value !== "boolean" || (previous?.value ?? false) === value) return false;
    if (!previous && Object.keys(cleared).length >= core.MAX_WORDS) throw new Error("错词攻克记录已达上限。");
    cleared[key] = { value, at: Math.min(MAX_TIMESTAMP, Math.max(now, (previous?.at || 0) + 1)) };
    study.cleared = cleared;
    return true;
  }

  function setChapter(study, id, chapter, now = Date.now()) {
    const previous = book(study, id);
    if ((previous.chapter || 1) !== chapter) {
      study.book_progress[id] = { ...previous, chapter, chapter_at: Math.max(now, (previous.chapter_at || 0) + 1) };
    }
  }

  function registerLocal(study, source, now = Date.now()) {
    const previous = book(study, source.id);
    const local = previous.local || {};
    if (local.name !== source.name || local.length !== source.length) {
      study.book_progress[source.id] = {
        ...previous, local: { name: source.name, length: source.length, at: Math.max(now, (local.at || 0) + 1) },
      };
    }
  }

  function localDay(today = new Date()) {
    return today.getFullYear() + "-" + String(today.getMonth() + 1).padStart(2, "0") + "-" + String(today.getDate()).padStart(2, "0");
  }

  function record(study, device, id, row, learned, pair, delta, day = localDay(), missed = false) {
    if (row && (pair || missed || (learned && id !== PERSONAL_BOOK))) {
      const progress = book(study, id);
      const key = core.wordKey(row.term);
      if (learned && id !== PERSONAL_BOOK) {
        progress.learned = Array.from(new Set([...(progress.learned || []), key])).sort();
      }
      if (pair || missed) {
        if (!progress.wrong) progress.wrong = newMap();
        const replicas = unfoldReplicas(lookup(progress.wrong, key, {}));
        if (!Object.keys(replicas).length && id === PERSONAL_BOOK) {
          const legacy = cardMistakes(row);
          if (legacy.wrong_count || legacy.letter_mistakes) {
            replicas.legacy = { count: legacy.wrong_count || 0, letters: legacy.letter_mistakes || {} };
          }
        }
        const ours = lookup(replicas, device, { count: 0 });
        const letters = { ...ours.letters };
        if (pair) letters[pair] = Math.min(MAX_COUNT, (letters[pair] || 0) + 1);
        if (missed) setCleared(study, row.term, false);
        const kept = {};
        for (const key of Object.keys(letters).sort().slice(0, MAX_PAIRS)) kept[key] = letters[key];
        replicas[device] = { count: Math.min(MAX_COUNT, ours.count + 1), letters: kept };
        progress.wrong[key] = compactReplicas(replicas, true);
      }
      study.book_progress[id] = progress;
    }
    const missedLetter = pair && /^[A-Z]$/.test(pair[0].toUpperCase()) ? "missed_" + pair[0].toUpperCase() : "";
    if (missedLetter || (delta && DAILY_METRICS.some((key) => delta[key]))) {
      const replicas = unfoldReplicas(lookup(study.daily_stats, day, {}));
      const existing = lookup(replicas, device, {});
      const current = {};
      for (const key of DAILY_COUNTERS) {
        const count = Math.min(MAX_COUNT, (existing[key] || 0) + (delta?.[key] || 0) + Number(key === missedLetter));
        if (count) current[key] = count;
      }
      replicas[device] = current;
      study.daily_stats[day] = compactReplicas(replicas, false);
      const old = Object.keys(study.daily_stats).sort().slice(0, -MAX_DAYS);
      old.forEach((day) => { delete study.daily_stats[day]; });
    }
  }

  function wordMistakes(study, id, term) {
    const records = lookup(book(study, id).wrong || {}, core.wordKey(term), {});
    const { count = 0, letters: pairs = {} } = sumCounters(Object.values(unfoldReplicas(records)), true);
    const letters = {};
    for (const pair of Object.keys(pairs).sort().slice(0, MAX_PAIRS)) letters[pair] = Math.min(MAX_COUNT, pairs[pair]);
    return { wrong_count: Math.min(count, MAX_COUNT), letter_mistakes: letters };
  }

  function projectWord(study, row) {
    return { ...row, ...mergeCardMistakes(row, wordMistakes(study, PERSONAL_BOOK, row.term)) };
  }

  function dailySummary(study, days = 7, today = new Date()) {
    const start = new Date(today);
    start.setDate(start.getDate() - days + 1);
    const min = localDay(start);
    const max = localDay(today);
    const total = { ...core.emptyMetrics(), reviews: 0, focus_minutes: 0 };
    for (const [day, replicas] of Object.entries(study.daily_stats)) {
      if (min <= day && day <= max) {
        for (const item of Object.values(unfoldReplicas(replicas))) {
          for (const key of DAILY_METRICS) total[key] += item[key] || 0;
        }
      }
    }
    return { ...total, ...core.score(total) };
  }

  const REPORT_METRICS = ["words", "reviews", "goal_days", "focus_minutes", "resolved_questions", "compositions"];

  function periodReport(study, days = 7, today = new Date(), { mastery = [], compositions = [] } = {}) {
    if (![7, 30].includes(days)) throw new RangeError("请选择近 7 天或近 30 天。");
    const shift = (offset) => {
      const day = new Date(today);
      day.setDate(day.getDate() + offset);
      return day;
    };
    const dayFor = (stamp) => {
      if (!stamp) return "";
      const day = new Date(typeof stamp === "number" ? stamp * 1000 : stamp.replace(" ", "T"));
      return Number.isFinite(+day) ? localDay(day) : "";
    };
    const latest = (rows, key, stamp, tie = () => false) => {
      const map = new Map();
      for (const row of rows) {
        const id = key(row), previous = map.get(id);
        if (!previous || stamp(row) > stamp(previous) || (stamp(row) === stamp(previous) && tie(row, previous))) map.set(id, row);
      }
      return [...map.values()];
    };
    const resolutions = latest(mastery, (row) => row.uid, (row) => row.updated_at, (row) => row.resolved);
    const submitted = latest(compositions, (row) => JSON.stringify([row.paper_key, row.uid]), (row) => row.completed_at || 0);
    const collect = (end) => {
      const start = localDay(shift(end - days + 1)), finish = localDay(shift(end));
      const inside = (day) => day >= start && day <= finish;
      const output = Object.fromEntries(REPORT_METRICS.map((key) => [key, 0]));
      const missed = {};
      const goal = setting(study, "daily_goal");
      for (const [day, replicas] of Object.entries(study.daily_stats)) {
        if (!inside(day)) continue;
        const counts = sumCounters(Object.values(unfoldReplicas(replicas)), false);
        for (const metric of ["words", "reviews", "focus_minutes"]) output[metric] += counts[metric] || 0;
        output.goal_days += Number((counts.words || 0) + (counts.reviews || 0) >= goal);
        for (const letter of LETTERS) {
          const count = counts["missed_" + letter];
          if (count) missed[letter] = (missed[letter] || 0) + count;
        }
      }
      output.resolved_questions = resolutions.filter((row) => row.resolved && inside(dayFor(row.updated_at))).length;
      output.compositions = submitted.filter((row) => inside(dayFor(row.completed_at))).length;
      const top_letters = Object.entries(missed).sort(([a, x], [b, y]) => y - x || (a < b ? -1 : 1)).slice(0, 5);
      return { start, end: finish, ...output, top_letters, missed };
    };
    const { missed, ...current } = collect(0);
    const { missed: previousMissed, ...previous } = collect(-days);
    const delta = Object.fromEntries(REPORT_METRICS.map((key) => [key, current[key] - previous[key]]));
    delta.top_letters = current.top_letters.map(([letter, count]) => [letter, count - (previousMissed[letter] || 0)]);
    return { days, current, previous, delta };
  }

  function spellingDays(study, days, today = new Date()) {
    return Array.from({ length: days }, (_, index) => {
      const date = new Date(today);
      date.setDate(date.getDate() - days + 1 + index);
      const day = localDay(date);
      const totals = sumCounters(Object.values(unfoldReplicas(study.daily_stats[day] || {})), false);
      return { day, keystrokes: totals.keystrokes || 0 };
    });
  }

  function studyStreak(study, today = new Date()) {
    const active = (day) => Object.values(unfoldReplicas(study.daily_stats[localDay(day)] || {}))
      .some((row) => row.keystrokes || row.words || row.reviews);
    const day = new Date(today);
    if (!active(day)) day.setDate(day.getDate() - 1);
    let streak = 0;
    while (active(day)) {
      streak += 1;
      day.setDate(day.getDate() - 1);
    }
    return streak;
  }

  function goalCalendar(study, days, today = new Date()) {
    const goal = setting(study, "daily_goal");
    let attained = 0;
    let active = 0;
    let longest = 0;
    let consecutive = 0;
    let current = 0;
    const entries = Array.from({ length: days }, (_, index) => {
      const date = new Date(today);
      date.setDate(date.getDate() + index - days + 1);
      const day = localDay(date);
      const totals = sumCounters(Object.values(unfoldReplicas(study.daily_stats[day] || {})), false);
      const words = (totals.words || 0) + (totals.reviews || 0);
      const status = words >= goal ? "met" : words || totals.keystrokes || totals.reviews ? "active" : "none";
      if (status !== "none") active += 1;
      if (index === days - 1) current = consecutive;
      consecutive = status === "met" ? consecutive + 1 : 0;
      if (status === "met") attained += 1;
      longest = Math.max(longest, consecutive);
      return { day, words, status };
    });
    return { entries, goal, attained, active, rate: days ? Math.round(100 * attained / days) : 0,
      current: consecutive || current, longest };
  }

  function allMissedLetters(study) {
    const counts = {};
    for (const book of Object.values(study.book_progress)) {
      for (const replicas of Object.values(book.wrong || {})) {
        for (const row of Object.values(unfoldReplicas(replicas))) {
          for (const [pair, hits] of Object.entries(row.letters || {})) {
            if (/[a-z]/i.test(pair[0])) {
              const key = pair[0].toUpperCase();
              counts[key] = (counts[key] || 0) + hits;
            }
          }
        }
      }
    }
    return counts;
  }

  function topMissedLetters(study, limit = 5) {
    return Object.entries(allMissedLetters(study)).sort(([a, x], [b, y]) => y - x || (a < b ? -1 : 1)).slice(0, limit);
  }

  function errorWords(study, personalRows = [], loadedBooks = {}) {
    const metaByKey = newMap();
    for (const rows of Object.values(loadedBooks || {})) {
      for (const row of rows || []) {
        const key = core.wordKey(row.term);
        if (!metaByKey[key] || (!metaByKey[key].meaning && row.meaning)) metaByKey[key] = row;
      }
    }
    const entries = newMap();
    for (const row of personalRows || []) {
      const projected = projectWord(study, row);
      const key = core.wordKey(projected.term);
      metaByKey[key] = projected;
      if ((projected.wrong_count || 0) > 0) entries[key] = { ...projected };
    }
    for (const [bookId, progress] of Object.entries(study.book_progress)) {
      const bookRows = newMap();
      for (const row of (loadedBooks && loadedBooks[bookId]) || []) bookRows[core.wordKey(row.term)] = row;
      for (const termKey of Object.keys(progress.wrong || {})) {
        const mistakes = wordMistakes(study, bookId, termKey);
        if (!mistakes.wrong_count) continue;
        const base = bookRows[termKey] || metaByKey[termKey] || { term: termKey, meaning: "" };
        if (!entries[termKey]) {
          entries[termKey] = { ...base, ...mistakes };
        } else if (bookId !== PERSONAL_BOOK) {
          const existing = entries[termKey];
          const merged = { ...(existing.letter_mistakes || {}) };
          for (const [pair, hits] of Object.entries(mistakes.letter_mistakes || {})) {
            merged[pair] = Math.min(MAX_COUNT, (merged[pair] || 0) + hits);
          }
          existing.wrong_count = Math.min(MAX_COUNT, (existing.wrong_count || 0) + mistakes.wrong_count);
          const kept = {};
          for (const k of Object.keys(merged).sort().slice(0, MAX_PAIRS)) kept[k] = merged[k];
          existing.letter_mistakes = kept;
        }
      }
    }
    for (const [term, row] of Object.entries(entries)) {
      row.cleared = lookup(study.cleared || newMap(), term, null)?.value ?? false;
    }
    return Object.values(entries).sort((a, b) => Number(a.cleared) - Number(b.cleared) ||
      b.wrong_count - a.wrong_count || (core.wordKey(a.term) < core.wordKey(b.term) ? -1 : 1));
  }

  root.VerbaVocabStudy = {
    PERSONAL_BOOK, normalize, merge, checkSyncStudy, cardMistakes, mergeCardMistakes, projectWord,
    book, setting, setSetting, setChapter, registerLocal, record, wordMistakes, dailySummary, periodReport, spellingDays,
    allMissedLetters, topMissedLetters, errorWords, setCleared, studyStreak, goalCalendar, localDay, validExamDate,
  };
})(typeof window !== "undefined" ? window : globalThis);
