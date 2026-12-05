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
      [row.cleared ? "verba-folio mastered" : row.wrong_count ? "verba-folio mistakes" : "verba-folio",
        ...core.normalizeTags(row.tags).map((tag) => tag.replace(/\s/g, "_"))].join(" ")];
  }

  function wordExport(rows, format, paperKey = "") {
    if (format === "tsv") return [FIELDS, ...rows.map((row) => wordFields(row, paperKey))]
      .map((fields) => fields.map(plain).join("\t")).join("\n") + "\n";
    return "# 素笺研习 · 词汇速记单\n\n" + rows.map((row) => {
      const [word, phonetic, meaning, sentence, source] = wordFields(row, paperKey).map(markdown);
      return ["## " + word, phonetic, meaning, sentence && "> " + sentence, source && "来源：" + source,
        row.tags?.length && "标签：" + core.normalizeTags(row.tags).map(markdown).join("、"),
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

  const REPORT_LABELS = { words: "词汇练习量", reviews: "复习次数", goal_days: "目标达标天数",
    focus_minutes: "专注分钟数", resolved_questions: "错题攻克数", compositions: "写译完成篇数" };
  const reportChange = (delta) => delta > 0 ? "↑ +" + delta : delta < 0 ? "↓ " + delta : "持平";

  function periodReportMarkdown(report, title = report.days === 7 ? "本周复盘" : "本月复盘") {
    const { current, previous, delta } = report;
    const lines = ["# 素笺研习 · " + markdown(title), "",
      "本期 " + markdown(current.start) + " 至 " + markdown(current.end),
      "上期 " + markdown(previous.start) + " 至 " + markdown(previous.end), "",
      "| 指标 | 本期 | 上期 | 环比 |", "| --- | ---: | ---: | --- |",
      ...Object.entries(REPORT_LABELS).map(([key, label]) => `| ${label} | ${current[key]} | ${previous[key]} | ${reportChange(delta[key])} |`),
      "", "## 本期易错字母", "",
      ...(current.top_letters.length ? current.top_letters.map(([letter, count], index) =>
        "- " + markdown(letter) + " · " + count + " 次 · " + reportChange(delta.top_letters[index][1])) : ["暂无记录。"])];
    return lines.join("\n") + "\n";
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

  const RUBRICS = {
    writing: ["切题并完成题目要求", "结构清晰，段落有衔接", "表达准确，用词自然", "已检查拼写与语法"],
    translation: ["关键信息齐全", "句间逻辑和语气准确", "译文自然流畅", "已检查遗漏和歧义"],
  };
  const taskTitle = (type) => type === "translation" ? "翻译" : "写作";
  const taskRubric = (task) => task.rubric?.length ? task.rubric : RUBRICS[task.type];
  const wordCounts = (value) => ({
    words: Array.from(value.matchAll(/[A-Za-z0-9]+(?:['’‐-][A-Za-z0-9]+)*/g)).length,
    characters: Array.from(value.replace(/[\s\u0085]+/gu, "")).length,
  });

  function compositionExport(paper, task, record) {
    const literal = (value) => String(value || "").trim().split(/\r?\n/).map((line) => "> " + markdown(line)).join("\n");
    const checks = taskRubric(task).map((item, index) =>
      "- [" + (record.rubric_checks.includes(index) ? "x" : " ") + "] " + markdown(item)).join("\n");
    return ["# 素笺研习 · " + taskTitle(task.type) + "习作", markdown(paper.title) + " · 第 " + task.q_no + " 题",
      "## 题目\n\n" + literal(task.prompt), "## 我的作答\n\n" + literal(record.draft),
      "## 自查\n\n" + checks, task.reference && ("## 参考范文 / 译文\n\n" + literal(task.reference)),
      record.ai_feedback && ("## AI 精批\n\n" + literal(record.ai_feedback))].filter(Boolean).join("\n\n") + "\n";
  }

  function normalizePaper(raw) {
    const fail = (field, rule) => { throw new Error(field + "：" + rule); };
    const string = (value, field, limit, optional = false) => {
      if (optional && (value === undefined || value === "")) return "";
      if (typeof value !== "string" || !value.trim() || Array.from(value.trim()).length > limit) fail(field, "请输入不超过 " + limit + " 字符的文本。");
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
    const rows = raw.questions === undefined ? [] : raw.questions;
    const taskRows = raw.tasks === undefined ? [] : raw.tasks;
    if (!Array.isArray(rows) || rows.length > 200) fail("questions", "请输入最多 200 道单选题。");
    if (!Array.isArray(taskRows) || taskRows.length > 50) fail("tasks", "请输入最多 50 道主观题。");
    if (!rows.length && !taskRows.length) fail("questions", "请至少提供一道题目。");
    const paperKey = "custom-" + id;
    const numbers = new Set();
    const questions = rows.map((row, index) => {
      const field = "questions[" + index + "]";
      if (!core.isObject(row)) fail(field, "应为题目对象。");
      const number = row.q_no ?? index + 1;
      if (!Number.isInteger(number) || number < 1 || number > 9999 || numbers.has(number)) fail(field + ".q_no", "请输入不重复的 1–9999 整数。");
      numbers.add(number);
      if (!Array.isArray(row.options) || row.options.length < 2 || row.options.length > 8) fail(field + ".options", "请输入 2–8 项选项。");
      const options = row.options.map((value, i) => {
        const key = String.fromCharCode(65 + i);
        const choice = typeof value === "string" ? value.trim().replace(new RegExp("^" + key + "[.)、]\\s*"), "") : value;
        return key + ". " + string(choice, field + ".options[" + i + "]", 3000);
      });
      const answer = row.answer;
      if (typeof answer !== "string" || !options.some((option) => option[0] === answer)) fail(field + ".answer", "请输入对应的大写选项字母。");
      return { uid: paperKey + ":" + number, q_no: number, stem: string(row.stem, field + ".stem", 8000),
        options, answer, explanation: string(row.explanation, field + ".explanation", 8000, true) };
    });
    const uids = new Set(questions.map((row) => row.uid));
    const tasks = taskRows.map((row, index) => {
      const field = "tasks[" + index + "]";
      if (!core.isObject(row)) fail(field, "应为题目对象。");
      const { q_no, type } = row;
      if (!Number.isInteger(q_no) || q_no < 1 || q_no > 9999 || numbers.has(q_no)) {
        fail(field + ".q_no", "请输入不重复的 1–9999 整数。");
      }
      numbers.add(q_no);
      if (type !== "writing" && type !== "translation") fail(field + ".type", "请选择 writing 或 translation。");
      const uid = row.uid === undefined ? paperKey + ":" + q_no : row.uid;
      if (typeof uid !== "string" || !/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}$/.test(uid) || uids.has(uid)) {
        fail(field + ".uid", "请输入不重复的题目标识。");
      }
      uids.add(uid);
      const task = { uid, q_no, type, prompt: string(row.prompt, field + ".prompt", 8000) };
      for (const [key, upper] of [["min_words", 5000], ["max_words", 5000], ["time_limit_minutes", 180]]) {
        if (!(key in row)) continue;
        const value = row[key];
        if (!Number.isInteger(value) || value < 1 || value > upper) fail(field + "." + key, "请输入 1–" + upper + " 整数。");
        task[key] = value;
      }
      if (task.min_words > task.max_words) fail(field + ".max_words", "不得小于最少词数。");
      if ("reference" in row) task.reference = string(row.reference, field + ".reference", 16000, true);
      if ("rubric" in row) {
        if (!Array.isArray(row.rubric) || row.rubric.length > 20) fail(field + ".rubric", "请输入最多 20 项评分要点。");
        task.rubric = row.rubric.map((item, i) => string(item, field + ".rubric[" + i + "]", 300));
      }
      return task;
    });
    return { id, paper_key: paperKey, exam, level: exam, title, section: "reading",
      passages, passage: passages.map((part) => [part.title, part.text].filter(Boolean).join("\n")).join("\n\n"),
      questions, ...(tasks.length ? { tasks } : {}), audio_url: audioUrl, transcript, custom: true };
  }

  const EXAMS = { cet4: "大学英语四级", cet6: "大学英语六级", kaoyan1: "考研英语一", kaoyan2: "考研英语二" };

  function countdown(examDate, today) {
    if (!root.VerbaVocabStudy.validExamDate(examDate)) return null;
    const utcDay = (value) => Date.parse(value + "T00:00:00Z");
    return (utcDay(examDate) - utcDay(today)) / 86400000;
  }

  function checklist({ words, goal, due, cards, questions, errors, practice }) {
    return [words >= goal || (cards > 0 && due === 0), questions + errors === 0, Boolean(practice)];
  }

  function readiness({ cards = 0, mastered = 0, wrong = 0, resolved = 0, answers = 0, correct = 0, essays = 0 }) {
    const rate = (n, d) => d ? Math.round(100 * n / d) : null;
    return [rate(mastered, cards), rate(resolved, wrong), rate(correct, answers), essays];
  }

  function activityTime(stamp) {
    return typeof stamp === "number" ? stamp * 1000 : typeof stamp === "string" ? Date.parse(stamp.replace(" ", "T")) : NaN;
  }

  function completedPractice(attempts, sessions, compositions, papers, today, localDay) {
    const day = (stamp) => stamp && localDay(new Date(activityTime(stamp))) === today;
    if (sessions.some((session) => day(session.submitted_at)) || compositions.some((row) => day(row.completed_at))) return true;
    const todayAttempts = attempts.filter((row) => row.chosen && day(row.submitted_at));
    if (todayAttempts.some((row) => row.round_finished)) return true;
    const answered = new Set(todayAttempts.map((row) => row.uid));
    return papers.some((paper) => paper.questions.length && paper.questions.every((row) => answered.has(row.uid)));
  }

  function searchCommands(commands, query, limit = 12) {
    const tokens = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
    if (!tokens.length) return commands.slice(0, limit);
    function score(value, token) {
      if (value === token) return 0;
      if (value.startsWith(token)) return 1;
      if (value.includes(token)) return 2;
      let index = 0;
      for (const char of value) if (char === token[index]) index += 1;
      return index === token.length ? 3 : Infinity;
    }
    return commands.flatMap((row, index) => {
      const title = row.title.toLowerCase();
      const aliases = [title, row.tags?.toLowerCase() || ""];
      const rank = tokens.reduce((total, token) => total + Math.min(score(aliases[0], token), 2 + score(aliases[1], token)), 0);
      return Number.isFinite(rank) ? [{ rank, index, row }] : [];
    }).sort((a, b) => a.rank - b.rank || a.index - b.index).slice(0, limit).map(({ row }) => row);
  }

  root.VerbaStudyTools = { wordExport, mistakeExport, REPORT_LABELS, reportChange, periodReportMarkdown, download, mistakeRows, gradeRound, selectionSentence, normalizePaper, taskTitle, taskRubric, wordCounts, compositionExport,
    EXAMS, countdown, checklist, readiness, activityTime, completedPractice, searchCommands };
})(typeof window === "undefined" ? globalThis : window);
