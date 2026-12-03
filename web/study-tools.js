(function (root) {
  "use strict";

  const core = root.VerbaVocabCore;
  const plain = (value) => String(value ?? "").replace(/[\t\r\n]+/g, " ").trim();
  const markdown = (value) => plain(value).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/[\\`*_{}\[\]()#+!|~]/g, "\\$&");
  const FIELDS = ["Word", "Phonetic", "Meaning", "ClozeSentence", "SourcePaper", "Tags"];

  function wordFields(row, paperKey) {
    const contexts = row.contexts || [];
    const source = contexts.find((entry) => paperKey && entry.paper_key === paperKey) || contexts[0];
    return [row.term, [row.usphone && "US /" + row.usphone + "/", row.ukphone && "UK /" + row.ukphone + "/"].filter(Boolean).join(" "),
      row.meaning, source ? core.clozeSentence(source.sentence, row.term) : "", source?.title || source?.paper_key,
      row.cleared ? "verba-folio mastered" : row.wrong_count ? "verba-folio mistakes" : "verba-folio"];
  }

  function wordExport(rows, format, paperKey = "") {
    if (format === "tsv") return [FIELDS, ...rows.map((row) => wordFields(row, paperKey))]
      .map((fields) => fields.map(plain).join("\t")).join("\n") + "\n";
    return "# 素笺研习 · 词汇速记单\n\n" + rows.map((row) => {
      const [word, phonetic, meaning, sentence, source] = wordFields(row, paperKey).map(markdown);
      return ["## " + word, phonetic, meaning, sentence && "> " + sentence, source && "来源：" + source,
        row.wrong_count && ("错 " + row.wrong_count + " 次" + (row.cleared ? " · 已攻克" : ""))].filter(Boolean).join("\n\n");
    }).join("\n\n") + "\n";
  }

  function mistakeExport(rows) {
    return "# 素笺研习 · 错题整理稿\n\n" + rows.map((row) => [
      "## " + markdown(row.paper_title || row.paper_key) + " · 第 " + row.q_no + " 题",
      markdown(row.stem), ...(row.options || []).map((option) => "- " + markdown(option)),
      row.answer && ("答案：" + markdown(row.answer)), markdown(row.explanation),
    ].filter(Boolean).join("\n\n")).join("\n\n") + "\n";
  }

  function download(text, name, type = "text/plain;charset=utf-8") {
    const url = URL.createObjectURL(new Blob([text], { type }));
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function mistakeRows(records, questions, filters = {}) {
    const wrong = new Set(records.attempts.filter((row) => Number(row.is_correct) === 0).map((row) => row.uid));
    for (const uid of filters.nativeWrong || []) wrong.add(uid);
    const favorites = new Set(records.bookmarks.map((row) => row.uid));
    const mastered = new Map(records.mastery.map((row) => [row.uid, row.resolved]));
    const query = (filters.query || "").trim().toLowerCase();
    return Array.from(new Set([...wrong, ...favorites]), (uid) => ({
      uid, ...questions.get(uid), wrong: wrong.has(uid), favorite: favorites.has(uid), resolved: mastered.get(uid) === true,
    })).filter((row) => (filters.kind !== "wrong" || row.wrong) && (filters.kind !== "favorite" || row.favorite) &&
      (!filters.paper || row.paper_key === filters.paper) && (!filters.pending || !row.resolved || (filters.kind !== "wrong" && row.favorite)) &&
      (!query || [row.uid, row.paper_title, row.stem, ...(row.options || [])].join(" ").toLowerCase().includes(query)));
  }

  function gradeRound(rows, answers, elapsedMs) {
    const details = rows.map((row) => ({
      row, chosen: answers[row.uid] || "", correct: answers[row.uid] === row.answer,
    }));
    const correct = details.filter((item) => item.correct).length;
    const answered = details.filter((item) => item.chosen).length;
    return { details, correct, answered, total: rows.length, elapsedMs,
      averageMs: rows.length ? elapsedMs / rows.length : 0,
      accuracy: rows.length ? Math.round(correct * 100 / rows.length) : 0 };
  }

  function selectionSentence(text, start, end) {
    const segmenter = typeof Intl.Segmenter === "function" ? new Intl.Segmenter("en", { granularity: "sentence" }) : null;
    const sentences = segmenter ? segmenter.segment(text) :
      Array.from(text.matchAll(/[^.!?]+[.!?]*/g), (match) => ({ index: match.index, segment: match[0] }));
    const matches = [];
    for (const { index, segment } of sentences) {
      if (index < end && index + segment.length > start) matches.push(segment);
    }
    return matches.join("").trim() || text.slice(start, end).trim();
  }

  function normalizePaper(raw) {
    const fail = (field, rule) => { throw new Error(field + "：" + rule); };
    const string = (value, field, limit, optional = false) => {
      if (optional && (value === undefined || value === "")) return "";
      if (typeof value !== "string" || !value.trim() || value.trim().length > limit) fail(field, "请输入不超过 " + limit + " 字符的文本。");
      return value.trim();
    };
    if (!core.isObject(raw)) fail("试卷", "应为 JSON 对象。");
    const rawId = raw.id ?? raw.paper_key;
    if (typeof rawId !== "string" || !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(rawId)) fail("id", "使用 1–64 位英文字母、数字、下划线或连字符。");
    const id = rawId.toLowerCase();
    const title = string(raw.title, "title", 160);
    const exam = raw.level ?? raw.exam;
    if (!["cet4", "cet6", "kaoyan"].includes(exam)) fail("level", "请选择 cet4、cet6 或 kaoyan。");
    const passageRows = raw.passages ?? (raw.passage === undefined ? [] : [raw.passage]);
    if (!Array.isArray(passageRows) || passageRows.length > 50) fail("passages", "应为最多 50 篇的列表。");
    const passages = passageRows.map((value, index) => typeof value === "string"
      ? { title: "", text: string(value, "passages[" + index + "]", 40000) }
      : { title: string(value?.title, "passages[" + index + "].title", 160, true), text: string(value?.text, "passages[" + index + "].text", 40000) });
    const audioUrl = string(raw.audio_url, "audio_url", 2048, true);
    if (audioUrl) {
      try {
        const url = new URL(audioUrl);
        if (url.protocol !== "https:" || url.username || url.password || !/^https:\/\/[^\s/]+/i.test(audioUrl)) throw new Error();
      } catch { fail("audio_url", "请输入不含账号密码的 HTTPS 链接。"); }
    }
    const transcript = string(raw.transcript, "transcript", 40000, true);
    if (!Array.isArray(raw.questions) || !raw.questions.length || raw.questions.length > 200) fail("questions", "请输入 1–200 道单选题。");
    const paperKey = "custom-" + id;
    const numbers = new Set();
    const questions = raw.questions.map((row, index) => {
      const field = "questions[" + index + "]";
      if (!core.isObject(row)) fail(field, "应为题目对象。");
      const number = row.q_no ?? index + 1;
      if (!Number.isInteger(number) || number < 1 || number > 9999 || numbers.has(number)) fail(field + ".q_no", "请输入不重复的 1–9999 整数。");
      numbers.add(number);
      if (!Array.isArray(row.options) || row.options.length < 2 || row.options.length > 8) fail(field + ".options", "请输入 2–8 项选项。");
      const options = row.options.map((value, i) => {
        const key = String.fromCharCode(65 + i);
        const text = string(value, field + ".options[" + i + "]", 3000);
        return key + ". " + text.replace(new RegExp("^" + key + "[.)、]\\s*"), "");
      });
      const answer = row.answer;
      if (typeof answer !== "string" || !options.some((option) => option[0] === answer)) fail(field + ".answer", "请输入对应的大写选项字母。");
      return { uid: paperKey + ":" + number, q_no: number, stem: string(row.stem, field + ".stem", 8000),
        options, answer, explanation: string(row.explanation, field + ".explanation", 8000, true) };
    });
    return { id, paper_key: paperKey, exam, level: exam, title, section: "reading",
      passages, passage: passages.map((part) => [part.title, part.text].filter(Boolean).join("\n")).join("\n\n"),
      questions, audio_url: audioUrl, transcript, custom: true };
  }

  root.VerbaStudyTools = { wordExport, mistakeExport, download, mistakeRows, gradeRound, selectionSentence, normalizePaper };
})(typeof window === "undefined" ? globalThis : window);
