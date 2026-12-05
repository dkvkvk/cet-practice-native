(function (root) {
  "use strict";
  const tools = root.VerbaStudyTools;

  function parsePaperText(text, meta) {
    if (typeof text !== "string") throw new Error("请粘贴试卷文本。");
    const questions = [], passage = [], transcript = [];
    let section = passage, row, field;
    for (const raw of text.replace(/^\uFEFF/, "").split(/\r\n?|\n/)) {
      const line = raw.trim();
      const heading = /^(阅读短文|短文|Passage|Reading|听力原文|Listening Transcript|Transcript|题目|Questions)(?:\s*[:：]\s*(.*))?$/i.exec(line);
      const question = /^(?:\(([0-9]+)\)|([0-9]+)[.)])\s*(.+)$/.exec(line);
      const option = /^([A-H])[.)、]\s*(.*)$/i.exec(line);
      const answer = /^(?:答案|Answer)\s*[:：]\s*([A-H])\s*[.。]?$/i.exec(line);
      const explanation = /^(?:解析|Explanation)\s*[:：]\s*(.*)$/i.exec(line);
      if (heading) {
        const name = heading[1].toLowerCase();
        section = /听力原文|transcript/.test(name) ? transcript : /题目|questions/.test(name) ? null : passage;
        if (heading[2]) section?.push(heading[2]);
        row = null;
      } else if (question) {
        row = { q_no: Number(question[1] || question[2]), stem: question[3], options: [], explanation: "" };
        questions.push(row);
        field = "stem";
      } else if (row && option) {
        if (option[1].toUpperCase() !== String.fromCharCode(65 + row.options.length)) {
          throw new Error("第 " + row.q_no + " 题的选项须按 A、B、C… 顺序排列。");
        }
        row.options.push(option[2]);
        field = "option";
      } else if (row && answer) {
        row.answer = answer[1].toUpperCase();
        field = null;
      } else if (row && /^(?:答案|Answer)\s*[:：]/i.test(line)) {
        throw new Error("第 " + row.q_no + " 题的答案须为一个选项字母。");
      } else if (row && explanation) {
        row.explanation = explanation[1];
        field = "explanation";
      } else if (!row && section) {
        section.push(line);
      } else if (row && line && field === "option") {
        row.options[row.options.length - 1] += " " + line;
      } else if (row && line && field) {
        row[field] = [row[field], line].filter(Boolean).join("\n");
      }
    }
    const passageText = passage.join("\n").trim();
    return tools.normalizePaper({ ...meta, passages: passageText ? [passageText] : [],
      transcript: transcript.join("\n").trim(), questions });
  }

  function paperDocument(paper) {
    const { id, title, level, passages, transcript, tasks, audio_url } = paper;
    return { id, title, level, passages, transcript, ...(audio_url ? { audio_url } : {}),
      questions: paper.questions.map(({ q_no, stem, options, answer, explanation }) => ({
        q_no, stem, options: options.map((option) => option.slice(3)), answer, explanation,
      })), ...(tasks?.length ? { tasks } : {}) };
  }

  function openBuilder(trigger, save, initialLevel) {
    const dialog = document.createElement("dialog");
    dialog.className = "paper-builder";
    dialog.setAttribute("aria-labelledby", "paper-builder-title");
    dialog.innerHTML = `
      <header class="section-head"><h2 id="paper-builder-title">试卷制作工坊</h2><button type="button" data-close aria-label="关闭">×</button></header>
      <div class="paper-builder-fields">
        <label>标题<input name="title" maxlength="160"></label>
        <label>考试类别<select name="level"><option value="cet4">四级</option><option value="cet6">六级</option><option value="kaoyan">考研</option></select></label>
        <label>阅读短文<textarea name="passage" rows="3"></textarea></label>
        <label>听力原文<textarea name="transcript" rows="3"></textarea></label>
      </div>
      <details><summary>粘贴纯文本</summary><label>试卷文本<textarea name="source" rows="5" placeholder="1. 题干&#10;A. 选项&#10;B. 选项&#10;答案：B"></textarea></label><button type="button" data-parse>解析并填入</button></details>
      <div data-questions></div>
      <div class="paper-builder-actions"><button type="button" data-add="mcq">添加单选题</button><button type="button" data-add="writing">添加写作题</button><button type="button" data-add="translation">添加翻译题</button></div>
      <output aria-live="polite"></output>
      <footer class="paper-builder-actions"><button type="button" data-export>导出标准 JSON</button><button type="button" class="btn-primary" data-save>保存到本机并立即练习</button></footer>`;
    const get = (name) => dialog.querySelector('[name="' + name + '"]');
    const rows = dialog.querySelector("[data-questions]");
    const message = dialog.querySelector("output");
    const saveBtn = dialog.querySelector("[data-save]"), exportBtn = dialog.querySelector("[data-export]");
    const id = "paper-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
    get("level").value = ["cet4", "cet6", "kaoyan"].includes(initialLevel) ? initialLevel : "cet6";
    const meta = () => ({ id, title: get("title").value, level: get("level").value });
    const values = (row) => Object.fromEntries(Array.from(row.querySelectorAll("[name]"), (el) => [el.name, el.value]));
    function read() {
      const questions = [], tasks = [];
      for (const row of rows.children) {
        const { q_no, stem, options, answer, explanation, prompt } = values(row);
        if (row.dataset.kind === "mcq") {
          const choices = options.trim().split(/\r?\n/).map((line) => line.trim());
          questions.push({ q_no: Number(q_no), stem, options: choices, answer: answer.trim().toUpperCase(), explanation });
        } else tasks.push({ q_no: Number(q_no), type: row.dataset.kind, prompt });
      }
      const passage = get("passage").value.trim();
      return tools.normalizePaper({ ...meta(), passages: passage ? [passage] : [], transcript: get("transcript").value.trim(), questions, tasks });
    }
    function validate() {
      try { message.textContent = ""; read(); saveBtn.disabled = exportBtn.disabled = false; }
      catch (error) { message.textContent = error.message; saveBtn.disabled = exportBtn.disabled = true; }
    }
    function add(kind, data = {}) {
      const row = document.createElement("fieldset");
      row.dataset.kind = kind;
      const titles = { mcq: "单选题", writing: "写作题", translation: "翻译题" };
      row.innerHTML = `<legend>${titles[kind]}</legend><div class="paper-builder-actions"><label>题号<input name="q_no" type="number" min="1" max="9999" required></label>
        <button type="button" data-remove>移除此题</button></div>` + (kind === "mcq"
        ? '<label>题干<textarea name="stem" rows="2"></textarea></label><label>选项（每行一项）<textarea name="options" rows="4"></textarea></label><label>答案字母<input name="answer" maxlength="1"></label><label>解析<textarea name="explanation" rows="2"></textarea></label>'
        : '<label>作答要求<textarea name="prompt" rows="3"></textarea></label>');
      const numbers = new Set(Array.from(rows.querySelectorAll('[name="q_no"]'), (input) => Number(input.value)));
      let next = 1;
      while (numbers.has(next)) next++;
      row.querySelector('[name="q_no"]').value = data.q_no ?? next;
      for (const input of row.querySelectorAll("[name]")) {
        if (input.name in data && input.name !== "q_no") input.value = input.name === "options" ? data.options.map((item) => item.slice(3)).join("\n") : data[input.name];
      }
      row.querySelector("[data-remove]").onclick = () => { row.remove(); validate(); };
      rows.append(row);
    }
    for (const button of dialog.querySelectorAll("[data-add]")) button.onclick = () => {
      add(button.dataset.add); rows.lastChild.querySelector("textarea").focus(); validate();
    };
    dialog.querySelector("[data-parse]").onclick = () => {
      try {
        const parsed = parsePaperText(get("source").value, { ...meta(), title: meta().title.trim() || "试卷" });
        for (const row of [...rows.children]) if (row.dataset.kind === "mcq") row.remove();
        if (parsed.passage) get("passage").value = parsed.passage;
        if (parsed.transcript) get("transcript").value = parsed.transcript;
        parsed.questions.forEach((row) => add("mcq", row));
        validate();
      } catch (error) { message.textContent = error.message; }
    };
    saveBtn.onclick = () => {
      try { save(read()); dialog.close(); }
      catch (error) { message.textContent = error.message; }
    };
    exportBtn.onclick = () => {
      try {
        const text = JSON.stringify(paperDocument(read()), null, 2) + "\n";
        if (new TextEncoder().encode(text).byteLength > 4 * 1024 * 1024) throw new Error("试卷文件超过 4 MiB。");
        tools.download(text, id + ".json", "application/json");
      }
      catch (error) { message.textContent = error.message; }
    };
    dialog.querySelector("[data-close]").onclick = () => dialog.close();
    dialog.addEventListener("input", validate);
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    document.body.append(dialog);
    validate();
    root.VerbaExperience.openDialog(dialog, '[name="title"]', trigger, () => document.getElementById("build-paper-btn"));
  }

  root.VerbaPaperBuilder = { parsePaperText, paperDocument, openBuilder };
})(typeof window !== "undefined" ? window : globalThis);
