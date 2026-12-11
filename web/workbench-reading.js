// Paper navigation, reading, listening and objective practice.
(function (root) {
  "use strict";

  function elapsedLabel(ms) {
    const seconds = Math.max(0, Math.ceil(ms / 1000));
    return [Math.floor(seconds / 60), seconds % 60].map((n) => String(n).padStart(2, "0")).join(":");
  }

  function practiceSections(paper) {
    return (paper.sections || []).map((part) => ({
      ...part,
      questions: paper.questions.filter((row) => row.section_id === part.id),
      tasks: (paper.tasks || []).filter((row) => row.section_id === part.id),
    }));
  }

  function optionLayout(question) {
    if (question.options.length < 6) return "single";
    if (question.qtype === "match" || question.options.every((option) => /^[A-Z](?:[.、]\s*)?$/.test(option.trim()))) return "letters";
    const short = question.options.every((option) => /^[A-Z][.、]\s*\S+(?:\s+\S+){0,2}$/.test(option.trim()) && option.length <= 28);
    return short ? "chips" : "single";
  }

  function create({ state, allPapers, allPapersForExam, paperByKey, readingScale, experience,
                    saveState, renderPage, escapeHtml, showToast, openPaperCommand, openAssistant, questionAiButtons,
                    bindQuestionAI, recordAnswer, startRedo, tools, skills, study, assistant,
                    collectorSpeech, mergeSavedProgress }, writing) {
    let mock = null;
    let mockTimer = null;
    let workshopOpen = false;
    let listeningPanel = null;
    let disposeCollector = null;
    let printOverview = false;
    let expandedPaper = "";
    let lastView = "";
    const noteDrafts = new Map();
    const focusedQuestions = new Map();
    const sectionStorage = "verba-folio-paper-sections";
    let positions;
    try { positions = new Map(Object.entries(JSON.parse(localStorage.getItem(sectionStorage)) || {})); }
    catch { positions = new Map(); }

    function setPosition(paper, id) {
      positions.set(paper.paper_key, id);
      try { localStorage.setItem(sectionStorage, JSON.stringify(Object.fromEntries(positions))); } catch {}
    }

    function scrollTo(node, block = "start") {
      node?.scrollIntoView({ block, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
    }

    function revealSection(paper, id, focus = true) {
      expandedPaper = id === "all" ? paper.paper_key : "";
      if (id !== "all") setPosition(paper, id);
      renderPage();
      const root = document.getElementById("page-root");
      if (focus) {
        const button = [...root.querySelectorAll("[data-paper-section]")].find((node) => node.dataset.paperSection === id);
        button?.focus({ preventScroll: true });
        scrollTo(root.querySelector(".paper-section-tabs"));
      }
    }

    function navigateQuestion(uid) {
      const paper = paperByKey(state.activePaperKey);
      const q = paper.questions.find((row) => row.uid === uid);
      const task = paper.tasks?.find((row) => row.uid === uid);
      if (task) writing.select(task.uid);
      const part = q?.section_id || task?.section_id || (uid?.endsWith("::dictation") ? "listening" : "");
      if (part && paper.sections?.some((row) => row.id === part)) revealSection(paper, part, false);
      const question = [...document.querySelectorAll(".question-box")].find((card) => card.dataset.uid === uid);
      const source = question || document.getElementById(task ? "workshop" : uid?.endsWith("::dictation") ? "workbench-listening" : "passage-area");
      source?.focus({ preventScroll: true });
      scrollTo(source, "center");
    }

    function locateHighlight(row) {
      const paper = paperByKey(state.activePaperKey);
      const parts = practiceSections(paper);
      const part = row.target === "transcript" ? parts.find((item) => item.type === "listening") :
        parts.find((item) => item.passages.some(([start, end]) => row.start >= start && row.end <= end));
      if (part) revealSection(paper, part.id, false);
      return window.VerbaHighlights.locate(document.getElementById("page-root"), row);
    }

    function mockElapsed() {
      return mock.elapsed + (mock.started === null ? 0 : performance.now() - mock.started);
    }

    function pauseMock() {
      clearInterval(mockTimer);
      mockTimer = null;
      if (mock && mock.started !== null) {
        mock.elapsed = mockElapsed();
        mock.started = null;
      }
    }

    function finishMock(paper) {
      if (!mock || mock.report || !mock.begun) return;
      pauseMock();
      const rows = paper.questions.map((row) => ({ ...row, paper_key: paper.paper_key }));
      mock.report = tools.gradeRound(rows, mock.answers, Math.min(mock.elapsed, mock.limit));
      for (const item of mock.report.details) recordAnswer(item.row, item.chosen, true);
      saveState();
      renderPage();
    }

    function mockMarkup() {
      if (!mock) return "";
      const report = mock.report;
      if (report) {
        const missed = report.details.filter((item) => !item.correct);
        return `<section class="card mock-timer" id="mock-report"><h2 class="card-title">模拟复盘</h2>
          <p>总用时 ${elapsedLabel(report.elapsedMs)} · 平均每题 ${(report.averageMs / 1000).toFixed(1)} 秒 · 正确率 ${report.accuracy}%</p>
          ${missed.length ? `<ul>${missed.map(({ row, chosen }) => `<li><a data-report-question="${escapeHtml(row.uid)}" href="#paper-question-${row.q_no}">第 ${row.q_no} 题 · ${chosen ? "答错" : "未答"}</a></li>`).join("")}</ul>
            <button class="btn-primary" id="mock-redo">将错题加入重练</button>` : ""}</section>`;
      }
      return `<section class="card row mock-timer" aria-label="模拟计时">
        <label>限时 <input id="mock-minutes" class="input-control" type="number" min="1" max="180" value="${mock.limit / 60000}"
          ${mock.begun ? "disabled" : ""}> 分钟</label>
        <span id="mock-remaining" class="mono">剩余 ${elapsedLabel(mock.limit - mockElapsed())}</span>
        <button id="mock-toggle" class="btn-primary">${mock.started !== null ? "暂停" : mock.begun ? "继续" : "开始"}</button>
        <button id="mock-submit" class="btn-secondary" ${mock.begun ? "" : "disabled"}>交卷</button>
        </section>`;
    }

    function bindMock(paper) {
      clearInterval(mockTimer);
      if (!mock) return;
      if (mock.report) {
        for (const link of document.querySelectorAll("[data-report-question]")) link.onclick = (event) => {
          event.preventDefault();
          navigateQuestion(link.dataset.reportQuestion);
        };
        const button = document.getElementById("mock-redo");
        if (button) button.onclick = () => {
          const missed = mock.report.details.filter((item) => !item.correct);
          startRedo(missed.map(({ row }) => row));
        };
        return;
      }
      document.getElementById("mock-toggle").onclick = () => {
        if (mock.started !== null) pauseMock();
        else {
          const minutes = document.getElementById("mock-minutes");
          if (!mock.begun && (!minutes.value || !minutes.reportValidity())) return;
          if (!mock.begun) mock.limit = minutes.valueAsNumber * 60000;
          mock.begun = true;
          mock.started = performance.now();
        }
        renderPage();
      };
      document.getElementById("mock-submit").onclick = () => finishMock(paper);
      if (mock.started !== null) mockTimer = setInterval(() => {
        const remaining = mock.limit - mockElapsed();
        if (remaining <= 0) finishMock(paper);
        else document.getElementById("mock-remaining").textContent = "剩余 " + elapsedLabel(remaining);
      }, 250);
    }

    function renderWorkbench(root) {
      disposeCollector?.();
      const papers = allPapers();
      const paper = paperByKey(state.activePaperKey);
      if (mock && mock.key !== paper.paper_key) { pauseMock(); mock = null; }
      const noteObj = state.webRecords.notes.find((n) => n.uid === paper.paper_key);
      const latestAnswers = new Map((mock ? mock.report?.details || [] : state.webRecords.attempts)
        .map((row) => [mock ? row.row.uid : row.uid, row]));
      const bookmarks = new Set(state.webRecords.bookmarks.map((row) => row.uid));
      const parts = practiceSections(paper);
      const segmented = parts.length > 0;
      const lastSection = positions.get(paper.paper_key);
      const selected = parts.find((part) => part.id === lastSection) || parts[0];
      const overview = segmented && (expandedPaper === paper.paper_key || printOverview);
      const shown = segmented ? (overview ? parts : [selected]) : [];
      const subject = !overview && selected?.tasks.length ? selected : null;
      const view = JSON.stringify([paper.paper_key, overview ? "all" : selected?.id || "", workshopOpen]);
      const scrollKey = (node) => node.dataset.passageScroll || "questions:" + node.dataset.questionScroll;
      const panes = "[data-passage-scroll], [data-question-scroll]";
      const scrollPositions = new Map(view === lastView ? [...root.querySelectorAll(panes)]
        .map((node) => [scrollKey(node), node.scrollTop]) : []);
      lastView = view;
      const showingWorkshop = segmented ? Boolean(subject) : (workshopOpen || !paper.questions.length);
      const chosenFor = (q) => mock && !mock.report ? mock.answers[q.uid] : latestAnswers.get(q.uid)?.chosen;
      const completedTasks = new Set(state.webRecords.compositions
        .filter((row) => row.paper_key === paper.paper_key && row.completed_at).map((row) => row.uid));
      const selectedIndex = parts.indexOf(selected);
      const livePart = shown.find((part) => part.type === "listening");
      const canAnswer = !mock || (mock.started !== null && !mock.report);
      const banks = new Map();

      function buildBank(part) {
        const first = part.questions[0];
        const exclusive = part.type === "cloze" && first?.qtype === "blank" && optionLayout(first) === "chips";
        const matching = part.type === "matching" && first?.qtype === "match" && optionLayout(first) === "letters";
        if ((!exclusive && !matching) || !part.questions.every((q) => q.options.join("\n") === first.options.join("\n"))) return "";
        const key = paper.paper_key + ":" + part.id;
        const current = part.questions.find((q) => q.uid === focusedQuestions.get(key))
          || part.questions.find((q) => !chosenFor(q)) || first;
        const used = new Map();
        for (const q of part.questions) {
          const choice = chosenFor(q);
          if (choice) used.set(choice, [...(used.get(choice) || []), q]);
        }
        banks.set(part.id, { key, current, used, exclusive });
        const firstLetter = first.options[0][0], lastLetter = first.options.at(-1)[0];
        return `<fieldset class="shared-bank"><legend>${matching ? "本篇段落索引" : "本篇共享词库"} ${firstLetter}–${lastLetter}</legend>
          <label>当前空 <select class="select-control" data-bank-target="${escapeHtml(part.id)}">${part.questions.map((q) =>
            `<option value="${escapeHtml(q.uid)}" ${q.uid === current.uid ? "selected" : ""}>第 ${q.q_no} 题</option>`).join("")}</select></label>
          <div class="option-grid option-grid-chips">${first.options.map((option) => {
            const letter = option[0], others = (used.get(letter) || []).filter((row) => row.uid !== current.uid);
            const numbers = (used.get(letter) || []).map((row) => row.q_no).join("、");
            return `<button type="button" class="option-btn${numbers ? " bank-used" : ""}${letter === chosenFor(current) ? " selected" : ""}"
              data-bank-option="${escapeHtml(part.id)}" data-letter="${escapeHtml(letter)}" ${canAnswer && (!exclusive || !others.length) ? "" : "disabled"}>
              ${escapeHtml(matching ? letter : option)}${numbers ? `<span class="bank-use"> · ${numbers}</span>` : ""}</button>`;
          }).join("")}</div></fieldset>`;
      }

      function questionMarkup(q, part) {
        const latest = latestAnswers.get(q.uid);
        const chosen = chosenFor(q);
        const bookmarked = bookmarks.has(q.uid);
        const layout = optionLayout(q);
        const bank = banks.get(part?.id);
        return `<article class="question-box" tabindex="-1" id="paper-question-${q.q_no}" data-uid="${escapeHtml(q.uid)}"
          data-section-id="${escapeHtml(part?.id)}">
          <div class="question-stem">
            ${bank ? `<button type="button" class="btn-quiet question-number" data-focus-question="${escapeHtml(q.uid)}"
              aria-pressed="${bank.current.uid === q.uid}">第 ${q.q_no} 题</button>` : `第 ${q.q_no} 题 · `}
            <span data-word-source>${escapeHtml(q.stem)}</span>
          </div>
          <div class="option-grid option-grid-${layout}" ${layout === "letters" ? `style="--letter-count:${q.options.length}"` : ""}>${q.options.map((opt) => {
            const letter = opt.trim()[0];
            let cls = "option-btn";
            if (latest && letter === q.answer) cls += " correct";
            else if (latest && letter === chosen) cls += " wrong";
            else if (letter === chosen) cls += " selected";
            const reserved = bank?.exclusive && bank.used.get(letter)?.some((row) => row.uid !== q.uid);
            if (reserved) cls += " bank-used";
            return `<button class="${cls}" data-uid="${escapeHtml(q.uid)}" data-letter="${escapeHtml(letter)}"
              ${!canAnswer || reserved ? "disabled" : ""} ${layout === "letters" ? `aria-label="段落 ${escapeHtml(letter)}"` : ""}>
              ${escapeHtml(layout === "letters" ? letter : opt)}</button>`;
          }).join("")}</div>
          <div class="row space-between question-tools">
            <div class="row">
              <button class="btn-quiet bookmark-btn" data-uid="${escapeHtml(q.uid)}">${bookmarked ? "★ 已收藏" : "☆ 收藏本题"}</button>
              ${mock && !mock.report ? "" : questionAiButtons(escapeHtml(q.uid))}
            </div>
            ${latest ? `<span class="mono muted">已作答：${escapeHtml(chosen || "未答")} / 答案 ${escapeHtml(q.answer)}</span>` : ""}
          </div>
          ${latest && q.explanation ? `<div class="explain-box">${escapeHtml(q.explanation)}</div>` : ""}
          <div class="print-only">答案 ${escapeHtml(q.answer)} · ${escapeHtml(q.explanation)}</div>
        </article>`;
      }

      function sectionMarkup(part) {
        if (part.tasks.length) return `<section class="workbench-section workbench-subjective">
          ${overview ? writing.overview(paper, part.tasks, part.title) : '<div id="workshop"></div>'}</section>`;
        const mainPassage = part.passages.length > 0;
        const key = escapeHtml(part.id);
        const passageId = overview ? "part-passage-" + key : "passage-area";
        const bank = buildBank(part);
        const materials = part.passages.map(([start, end, images, bankStart], index) => {
          const hasBankMarks = bank && bankStart && state.webRecords.highlights.some((row) => row.paper_key === paper.paper_key &&
            !row.deleted && row.target === "passage" && row.end > bankStart && row.start < end);
          return `<div ${index ? "" : `id="${passageId}"`} class="passage-body" tabindex="-1" data-word-source
            data-source-uid="${escapeHtml(part.questions[0]?.uid)}" data-highlight-target="passage"
            data-highlight-start="${start}" data-highlight-end="${bank && bankStart && !hasBankMarks ? bankStart : end}"></div>
            ${window.VerbaWebContent.imagesMarkup(images, escapeHtml)}`;
        }).join("");
        return `<section class="workbench-section" aria-label="${escapeHtml(part.title)}">
          ${overview ? `<h2 class="card-title">${escapeHtml(part.title)}</h2>` : ""}
          ${part.type === "listening" ? `<div id="workbench-listening" class="workbench-listening-shelf" hidden></div>
            ${paper.transcript ? '<details class="card listening-transcript"><summary>听力原文</summary><div data-word-source data-highlight-target="transcript" class="passage-body"></div></details>' : ""}` : ""}
          <div class="workbench-grid${!mainPassage ? " workbench-one-column" : overview ? "" : " workbench-paired"}">
            ${mainPassage ? `<aside class="card workbench-passage-card" data-passage-section="${key}" aria-label="本篇原文">
              <h2 class="card-title">原文精读</h2>
              <div class="workbench-passage-text" data-passage-scroll="${key}" tabindex="0" aria-label="原文内容">${materials}</div>
              ${bank}</aside>` : ""}
            <div class="workbench-questions" ${mainPassage && !overview ? `data-question-scroll="${key}" tabindex="0" aria-label="本篇小题"` : ""}>
              ${part.questions.map((q) => questionMarkup(q, part)).join("")}</div>
          </div>
          ${mainPassage && !overview ? `<button type="button" class="btn-secondary workbench-passage-jump" data-jump-passage="${passageId}">查看原文</button>` : ""}
        </section>`;
      }

      root.innerHTML = `
        <div class="page-header">
          <div>
            <h1 class="page-title">研习案台</h1>
            <p class="page-sub">${escapeHtml(paper.title)} · 选中文本可直收词本，做题记录可云端同步桌面端。</p>
          </div>
          <div class="row">
            ${experience.readingPicker(readingScale(), "workbench-reading-scale")}
            <button class="btn-secondary" type="button" data-zen-toggle>沉浸书斋</button>
            <select id="paper-picker" class="select-control" aria-label="研习试卷">
              ${papers
                .map(
                  (p) =>
                    `<option value="${escapeHtml(p.paper_key)}" ${p.paper_key === paper.paper_key ? "selected" : ""}>${escapeHtml(p.title)}</option>`
                )
                .join("")}
            </select>
            <button id="import-paper-btn" class="btn-secondary">导入试卷 JSON</button>
            <button id="build-paper-btn" class="btn-secondary">制作试卷</button>
            <input id="import-paper-input" type="file" accept=".json,application/json" hidden />
            ${paper.custom ? '<button id="delete-paper-btn" class="btn-quiet">删除本卷</button>' : ""}
            ${!segmented && paper.tasks?.length ? `<button id="workshop-toggle" class="btn-secondary" aria-pressed="${workshopOpen || !paper.questions.length}">写作 / 翻译</button>` : ""}
            <button id="grab-selection-btn" class="btn-secondary">划词入本</button>
            <button id="ask-paper-ai" class="btn-primary">按本卷问 AI</button>
          </div>
        </div>

        ${!segmented ? `<div id="workshop" ${paper.tasks?.length && showingWorkshop ? "" : "hidden"}></div>` : ""}
        <div id="objective-workbench" ${!segmented && showingWorkshop ? "hidden" : ""}>
        ${segmented ? `<div class="paper-section-nav">
          <nav class="row paper-section-tabs" aria-label="试卷大题">${parts.map((part) => {
            const done = part.questions.filter(chosenFor).length + part.tasks.filter((q) => completedTasks.has(q.uid)).length;
            const total = part.questions.length + part.tasks.length;
            return `<button type="button" class="btn-secondary" data-paper-section="${escapeHtml(part.id)}" aria-pressed="${!overview && part === selected}">
              ${escapeHtml(part.title)} <span class="section-progress">${done === total ? `<span aria-label="已完成">✓</span>` : `${done}/${total}`}</span></button>`;
          }).join("")}</nav>
          <button type="button" class="btn-quiet" data-paper-overview aria-pressed="${overview}">${overview ? "返回分题" : "展开整卷"}</button>
        </div>` : ""}
        <div class="row workbench-mode" role="group" aria-label="研习模式" ${showingWorkshop && !mock ? "hidden" : ""}>
          <button id="free-study" class="btn-secondary" aria-pressed="${!mock}">自由研习</button>
          <button id="timed-study" class="btn-secondary" aria-pressed="${Boolean(mock)}">模拟计时</button>
        </div>
        ${mockMarkup()}
        <form id="workbench-collector" class="selection-card" aria-label="收入生词本" hidden>
          <div class="row"><strong></strong><span data-phones></span></div>
          <div class="row" data-collect-word><input class="input-control" aria-label="中文释义" maxlength="3000" placeholder="中文释义（可选）">
            <button class="btn-secondary" type="button" data-preview-word>朗读试听</button>
            <button class="btn-primary" type="submit">收入生词本</button></div>
          <div class="row" data-highlight-tools aria-label="荧光标注">
            <button type="button" class="btn-quiet" data-mark-color="yellow" aria-label="荧光标注 · 黄色">黄</button>
            <button type="button" class="btn-quiet" data-mark-color="green" aria-label="荧光标注 · 绿色">绿</button>
            <button type="button" class="btn-quiet" data-mark-color="blue" aria-label="荧光标注 · 蓝色">蓝</button>
            <button type="button" class="btn-secondary" data-highlight-note>附带札记</button>
          </div>
        </form>
        ${segmented ? shown.map(sectionMarkup).join("") : `<div id="workbench-listening" hidden></div>
        <div class="workbench-grid">
          <div class="card workbench-passage-card" data-passage-scroll="legacy">
            <h2 class="card-title">原文精读</h2>
            <div id="passage-area" class="passage-body" data-word-source data-highlight-target="passage"></div>
            ${window.VerbaWebContent.imagesMarkup(paper.images, escapeHtml)}
            ${paper.transcript ? '<details><summary>听力原文</summary><div data-word-source data-highlight-target="transcript" class="passage-body"></div></details>' : ""}
          </div><div class="workbench-questions">${paper.questions.map((q) => questionMarkup(q)).join("")}</div>
        </div>
        <button type="button" class="btn-secondary workbench-passage-jump" data-jump-passage="passage-area">查看原文</button>`}
        ${segmented && !overview ? `<nav class="row space-between section-pager" aria-label="大题翻页">
          <button class="btn-secondary" type="button" data-section-step="-1" ${selectedIndex === 0 ? "disabled" : ""}>← 上一大题</button>
          <button class="btn-secondary" type="button" data-section-step="1" ${selectedIndex === parts.length - 1 ? "disabled" : ""}>下一大题 →</button>
        </nav>` : ""}
        <div class="card workbench-notes">
            ${noteObj?.note ? `<div class="print-only print-note">随篇札记
  ${escapeHtml(noteObj.note)}</div>` : ""}
            <label class="nav-group-label" for="paper-note">随篇札记</label>
            <textarea id="paper-note" class="textarea-control" placeholder="记录句式拆解或生词搭配…">${escapeHtml(
              noteDrafts.get(paper.paper_key) ?? noteObj?.note ?? ""
            )}</textarea>
            <div class="row" style="margin-top:8px;">
              <button id="save-note-btn" class="btn-secondary">保存札记</button>
            </div>
            <section class="highlight-summary" aria-labelledby="highlight-summary-title">
              <div class="row space-between"><h3 id="highlight-summary-title" class="card-title">本卷标注与札记</h3>
                <button type="button" class="btn-secondary" id="export-highlights">导出精读笔记</button></div>
              <ul id="highlight-list"></ul>
            </section>
            <dialog class="quick-dialog" id="highlight-editor" aria-labelledby="highlight-title">
              <form class="highlight-editor-form">
                <div class="row space-between"><h2 id="highlight-title" class="card-title">荧光标注与札记</h2>
                  <button type="button" class="btn-quiet" data-highlight-close>关闭</button></div>
                <blockquote></blockquote>
                <label for="highlight-color">颜色</label>
                <select id="highlight-color" class="select-control"><option value="yellow">黄</option><option value="green">绿</option><option value="blue">蓝</option></select>
                <label for="highlight-note">随堂札记</label>
                <textarea id="highlight-note" class="textarea-control" maxlength="4000" rows="4"></textarea>
                <div class="row"><button class="btn-primary" type="submit">保存标注</button>
                  <button class="btn-quiet" type="button" data-highlight-remove>删除标注</button></div>
              </form>
            </dialog>
        </div>
        </div>
      `;

      const workshop = root.querySelector("#workshop");
      const toggleWorkshop = root.querySelector("#workshop-toggle");
      if (toggleWorkshop) {
        toggleWorkshop.disabled = !paper.questions.length || Boolean(mock && !mock.report && mock.begun);
        toggleWorkshop.onclick = () => {
          workshopOpen = !workshopOpen;
          if (workshopOpen) listeningPanel?.pause();
          renderPage();
        };
        if (!workshop.hidden) writing.render(workshop, paper);
      }
      if (subject) writing.render(workshop, { ...paper, tasks: subject.tasks });
      for (const button of root.querySelectorAll("[data-paper-section]")) {
        button.onclick = () => revealSection(paper, button.dataset.paperSection);
      }
      for (const button of root.querySelectorAll("[data-overview-task]")) {
        button.onclick = () => navigateQuestion(button.dataset.overviewTask);
      }
      for (const button of root.querySelectorAll("[data-section-step]")) {
        button.onclick = () => revealSection(paper, parts[selectedIndex + Number(button.dataset.sectionStep)].id);
      }
      const overviewButton = root.querySelector("[data-paper-overview]");
      if (overviewButton) overviewButton.onclick = () => revealSection(paper, overview ? selected.id : "all");
      for (const button of root.querySelectorAll("[data-jump-passage]")) button.onclick = () => {
        const passage = document.getElementById(button.dataset.jumpPassage);
        passage?.focus({ preventScroll: true });
        scrollTo(passage);
      };
      if (listeningPanel?.key !== paper.paper_key) {
        listeningPanel?.dispose();
        listeningPanel = null;
      }
      if (!segmented || livePart) {
        listeningPanel ||= paper.listening_file || paper.audio_url || paper.transcript
          ? window.VerbaListening.createListeningPanel(paper, escapeHtml, (term, sentence) => {
            window.VerbaVocabPage.addWords(state.snapshot.vocabulary, [{ term, contexts: [{
              paper_key: paper.paper_key, uid: paper.paper_key + "::dictation", title: paper.title, sentence, section: "listening",
            }] }]);
            saveState();
            showToast("已收入生词本");
          }) : null;
      }
      const shelf = document.getElementById("workbench-listening");
      if (listeningPanel && shelf) {
        shelf.hidden = false;
        shelf.appendChild(listeningPanel.panel);
      } else listeningPanel?.pause();

      document.getElementById("paper-picker").onchange = (event) => openPaperCommand(paperByKey(event.target.value));

      disposeCollector = window.VerbaWordCollector.bind(root, paper, {
        state, tools, collectorSpeech, skills, study, saveState, showToast, sync: window.VerbaSync, mergeSavedProgress,
        openHighlight: locateHighlight,
      });
      for (const pane of root.querySelectorAll(panes)) {
        pane.scrollTop = scrollPositions.get(scrollKey(pane)) || 0;
      }
      const input = document.getElementById("import-paper-input");
      document.getElementById("import-paper-btn").onclick = () => input.click();
      const saveCustomPaper = (imported) => {
        if (state.customPapers.some((entry) => entry.id === imported.id)) throw new Error("id：本机已有此试卷。");
        const prior = state.activePaperKey;
        state.customPapers.push(imported);
        state.activePaperKey = imported.paper_key;
        try { saveState(); } catch (error) {
          state.customPapers.pop();
          state.activePaperKey = prior;
          throw error;
        }
        workshopOpen = false;
        if (state.page === "workbench") renderPage();
        showToast("已保存试卷 · " + (imported.questions.length + (imported.tasks?.length || 0)) + " 道题");
      };
      const builder = document.getElementById("build-paper-btn");
      builder.onclick = () => window.VerbaPaperBuilder.openBuilder(builder, saveCustomPaper, paper.exam);
      input.onchange = async () => {
        const file = input.files[0];
        input.value = "";
        if (!file) return;
        try {
          if (file.size > 4 * 1024 * 1024) throw new Error("试卷文件超过 4 MiB。");
          let raw;
          try { raw = JSON.parse((await file.text()).replace(/^\uFEFF/, "")); }
          catch { throw new Error("文件不是有效的 JSON。"); }
          saveCustomPaper(tools.normalizePaper(raw));
        } catch (error) { showToast("导入失败 · " + error.message); }
      };
      const deletePaper = document.getElementById("delete-paper-btn");
      if (deletePaper) deletePaper.onclick = async () => {
        if (!await experience.ask({ title: "删除本卷", message: "删除本机试卷「" + paper.title + "」？已保存的学习记录会保留。", trigger: deletePaper })) return;
        state.customPapers = state.customPapers.filter((entry) => entry.id !== paper.id);
        state.activePaperKey = allPapersForExam()[0].paper_key;
        saveState();
        renderPage();
      };
      document.getElementById("free-study").onclick = async (event) => {
        if (!mock) return;
        if (mock.begun && !mock.report && !await experience.ask({
          title: "结束模拟", message: "结束本次模拟并返回自由研习？", trigger: event.currentTarget,
        })) return;
        pauseMock();
        mock = null;
        renderPage();
      };
      document.getElementById("timed-study").onclick = () => {
        if (mock && !mock.report) return;
        mock = { key: paper.paper_key, begun: false, started: null, elapsed: 0, limit: paper.questions.length * 60000,
          answers: Object.create(null), report: null };
        renderPage();
      };
      bindMock(paper);

      const note = document.getElementById("paper-note");
      note.oninput = () => noteDrafts.set(paper.paper_key, note.value);
      document.getElementById("save-note-btn").onclick = () => {
        const txt = document.getElementById("paper-note").value.trim();
        const now = Math.floor(Date.now() / 1000);
        const idx = state.webRecords.notes.findIndex((n) => n.uid === paper.paper_key);
        if (idx >= 0) {
          state.webRecords.notes[idx] = { uid: paper.paper_key, paper_key: paper.paper_key, note: txt, updated_at: now };
        } else if (txt) {
          state.webRecords.notes.push({ uid: paper.paper_key, paper_key: paper.paper_key, note: txt, updated_at: now });
        }
        saveState();
        noteDrafts.delete(paper.paper_key);
        showToast("随篇札记已保存");
      };

      document.getElementById("ask-paper-ai").onclick = () => {
        openAssistant("sentence", paper.paper_key, `请针对试卷《${paper.title}》精讲原文主旨与长难句脉络：\n\n${paper.passage}`);
      };

      const questions = new Map(paper.questions.map((q) => [q.uid, q]));
      function pickAnswer(q, chosen) {
        if (!canAnswer) return;
        const bank = banks.get(q.section_id);
        if (bank?.exclusive && bank.used.get(chosen)?.some((row) => row.uid !== q.uid)) return;
        if (mock) {
          if (mockElapsed() >= mock.limit) { finishMock(paper); return; }
          mock.answers[q.uid] = chosen;
        } else {
          const day = skills.localDay();
          const answered = new Set(state.webRecords.attempts.filter((item) => item.paper_key === paper.paper_key &&
            item.chosen && skills.localDay(new Date(item.submitted_at * 1000)) === day).map((item) => item.uid));
          answered.add(q.uid);
          recordAnswer({ ...q, paper_key: paper.paper_key }, chosen, paper.questions.every((item) => answered.has(item.uid)));
          saveState();
        }
        if (bank) {
          const siblings = parts.find((part) => part.id === q.section_id).questions;
          const next = siblings.slice(siblings.indexOf(q) + 1).find((row) => !chosenFor(row))
            || siblings.find((row) => row.uid !== q.uid && !chosenFor(row));
          focusedQuestions.set(bank.key, next?.uid || q.uid);
        }
        renderPage();
      }
      for (const button of root.querySelectorAll(".question-box .option-btn")) {
        button.onclick = () => pickAnswer(questions.get(button.dataset.uid), button.dataset.letter);
      }
      for (const button of root.querySelectorAll("[data-bank-option]")) {
        button.onclick = () => pickAnswer(banks.get(button.dataset.bankOption).current, button.dataset.letter);
      }
      for (const input of root.querySelectorAll("[data-bank-target]")) {
        input.onchange = () => {
          focusedQuestions.set(banks.get(input.dataset.bankTarget).key, input.value);
          const id = input.dataset.bankTarget;
          renderPage();
          [...root.querySelectorAll("[data-bank-target]")].find((node) => node.dataset.bankTarget === id)?.focus({ preventScroll: true });
        };
      }
      for (const button of root.querySelectorAll("[data-focus-question]")) button.onclick = () => {
        const uid = button.dataset.focusQuestion;
        const bank = banks.get(questions.get(uid).section_id);
        focusedQuestions.set(bank.key, uid);
        renderPage();
        [...root.querySelectorAll("[data-focus-question]")].find((node) => node.dataset.focusQuestion === uid)?.focus({ preventScroll: true });
      };

      root.querySelectorAll(".bookmark-btn").forEach((btn) => {
        btn.onclick = () => {
          const uid = btn.dataset.uid;
          const existingIdx = state.webRecords.bookmarks.findIndex((b) => b.uid === uid);
          if (existingIdx >= 0) {
            state.webRecords.bookmarks.splice(existingIdx, 1);
          } else {
            const q = paper.questions.find((item) => item.uid === uid);
            state.webRecords.bookmarks.push({
              uid,
              paper_key: paper.paper_key,
              section: q.section || paper.section,
              q_no: q.q_no,
              updated_at: Math.floor(Date.now() / 1000),
            });
          }
          saveState();
          renderPage();
        };
      });

      bindQuestionAI(root, paper.questions, paper);
    }

    return {
      render: renderWorkbench,
      leave() {
        expandedPaper = "";
        pauseMock();
        collectorSpeech.stop();
        disposeCollector?.();
        listeningPanel?.dispose();
        disposeCollector = listeningPanel = null;
      },
      showObjectives() { workshopOpen = false; expandedPaper = ""; },
      navigateQuestion,
      locateHighlight,
      preparePrint() {
        const paper = paperByKey(state.activePaperKey);
        if (!paper.sections?.length || expandedPaper === paper.paper_key) return;
        printOverview = true;
        renderPage();
      },
      finishPrint() {
        if (!printOverview) return;
        printOverview = false;
        renderPage();
      },
    };
  }

  root.VerbaWorkbenchReading = { create, elapsedLabel, optionLayout, practiceSections };
})(typeof window === "undefined" ? globalThis : window);
