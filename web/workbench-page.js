// Workbench view, listening controls, mock papers, and writing workshop.
(function (root) {
  "use strict";

  function create({ state, allPapers, allPapersForExam, paperByKey, readingScale, experience,
                    saveState, renderPage, escapeHtml, showToast, openAssistant, questionAiButtons,
                    bindQuestionAI, recordAnswer, startRedo, tools, skills, study, assistant,
                    collectorSpeech, mergeSavedProgress }) {
    let mock = null;
    let mockTimer = null;
    let workshopOpen = false;
    let workshopTask = "";
    let workshopTimer = null;
    const workshopClocks = new Map();
    let listeningPanel = null;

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

    function elapsedLabel(ms) {
      const seconds = Math.max(0, Math.ceil(ms / 1000));
      return [Math.floor(seconds / 60), seconds % 60].map((n) => String(n).padStart(2, "0")).join(":");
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
          ${missed.length ? `<ul>${missed.map(({ row, chosen }) => `<li><a href="#paper-question-${row.q_no}">第 ${row.q_no} 题 · ${chosen ? "答错" : "未答"}</a></li>`).join("")}</ul>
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
      const papers = allPapers();
      const paper = paperByKey(state.activePaperKey);
      if (mock && mock.key !== paper.paper_key) { pauseMock(); mock = null; }
      const noteObj = state.webRecords.notes.find((n) => n.uid === paper.paper_key);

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
            ${paper.tasks?.length ? `<button id="workshop-toggle" class="btn-secondary" aria-pressed="${workshopOpen || !paper.questions.length}">写作 / 翻译</button>` : ""}
            <button id="grab-selection-btn" class="btn-secondary">划词入本</button>
            <button id="ask-paper-ai" class="btn-primary">按本卷问 AI</button>
          </div>
        </div>

        <div id="workshop" ${paper.tasks?.length && (workshopOpen || !paper.questions.length) ? "" : "hidden"}></div>
        <div id="objective-workbench" ${paper.tasks?.length && (workshopOpen || !paper.questions.length) ? "hidden" : ""}>
        <div class="row workbench-mode" role="group" aria-label="研习模式">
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
        <div id="workbench-listening" hidden></div>
        <div class="workbench-grid">
          <div class="card">
            <h2 class="card-title">原文精读</h2>
            <div id="passage-area" class="passage-body" data-word-source data-highlight-target="passage"></div>
            ${paper.transcript ? '<details><summary>听力原文</summary><div data-word-source data-highlight-target="transcript" class="passage-body"></div></details>' : ""}
            <hr class="divider" />
            ${noteObj?.note ? `<div class="print-only print-note">随篇札记
  ${escapeHtml(noteObj.note)}</div>` : ""}
            <label class="nav-group-label" for="paper-note">随篇札记</label>
            <textarea id="paper-note" class="textarea-control" placeholder="记录句式拆解或生词搭配…">${escapeHtml(
              (noteObj && noteObj.note) || ""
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

          <div>
            ${paper.questions
              .map((q) => {
                const latest = mock ? mock.report?.details.find((item) => item.row.uid === q.uid) : [...state.webRecords.attempts]
                  .reverse()
                  .find((a) => a.uid === q.uid);
                const chosen = mock ? mock.answers[q.uid] : latest?.chosen;
                const bookmarked = state.webRecords.bookmarks.some((b) => b.uid === q.uid);
                return `
                  <div class="question-box" id="paper-question-${q.q_no}" data-uid="${escapeHtml(q.uid)}">
                    <div class="question-stem">第 ${q.q_no} 题 · <span data-word-source>${escapeHtml(q.stem)}</span></div>
                    ${q.options
                      .map((opt) => {
                        const letter = opt.trim().slice(0, 1);
                        let cls = "option-btn";
                        if (latest) {
                          if (letter === q.answer) cls += " correct";
                          else if (letter === chosen) cls += " wrong";
                        } else if (letter === chosen) cls += " selected";
                        return `<button class="${cls}" data-uid="${escapeHtml(q.uid)}" data-letter="${escapeHtml(letter)}"
                          ${mock && (mock.started === null || mock.report) ? "disabled" : ""}>${escapeHtml(opt)}</button>`;
                      })
                      .join("")}
                    <div class="row space-between" style="margin-top:8px;">
                      <div class="row">
                        <button class="btn-quiet bookmark-btn" data-uid="${escapeHtml(q.uid)}">${bookmarked ? "★ 已收藏" : "☆ 收藏本题"}</button>
                        ${mock && !mock.report ? "" : questionAiButtons(escapeHtml(q.uid))}
                      </div>
                      ${latest ? `<span class="mono muted">已作答：${escapeHtml(chosen || "未答")} / 答案 ${escapeHtml(q.answer)}</span>` : ""}
                    </div>
                    ${latest ? `<div class="explain-box">${escapeHtml(q.explanation)}</div>` : ""}
                    <div class="print-only">答案 ${escapeHtml(q.answer)} · ${escapeHtml(q.explanation)}</div>
                  </div>`;
              })
              .join("")}
          </div>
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
        if (!workshop.hidden) renderWorkshop(workshop, paper);
      }
      if (listeningPanel?.key !== paper.paper_key) {
        listeningPanel?.dispose();
        listeningPanel = paper.listening_file || paper.audio_url || paper.transcript
          ? window.VerbaListening.createListeningPanel(paper, escapeHtml, (term, sentence) => {
            window.VerbaVocabPage.addWords(state.snapshot.vocabulary, [{ term, contexts: [{
              paper_key: paper.paper_key, uid: paper.paper_key + "::dictation", title: paper.title, sentence, section: "listening",
            }] }]);
            saveState();
            showToast("已收入生词本");
          }) : null;
      }
      if (listeningPanel) {
        const shelf = document.getElementById("workbench-listening");
        shelf.hidden = false;
        shelf.appendChild(listeningPanel.panel);
      }

      document.getElementById("paper-picker").onchange = (e) => {
        state.activePaperKey = e.target.value;
        workshopOpen = false;
        saveState();
        renderPage();
      };

      window.VerbaWordCollector.bind(root, paper, {
        state, tools, collectorSpeech, skills, study, saveState, showToast, sync: window.VerbaSync, mergeSavedProgress,
      });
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
      if (deletePaper) deletePaper.onclick = () => {
        if (!window.confirm("删除本机试卷「" + paper.title + "」？已保存的学习记录会保留。")) return;
        state.customPapers = state.customPapers.filter((entry) => entry.id !== paper.id);
        state.activePaperKey = allPapersForExam()[0].paper_key;
        saveState();
        renderPage();
      };
      document.getElementById("free-study").onclick = () => {
        if (!mock || (mock.begun && !mock.report && !window.confirm("结束本次模拟并返回自由研习？"))) return;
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
        showToast("随篇札记已保存");
      };

      document.getElementById("ask-paper-ai").onclick = () => {
        openAssistant("sentence", paper.paper_key, `请针对试卷《${paper.title}》精讲原文主旨与长难句脉络：\n\n${paper.passage}`);
      };

      root.querySelectorAll(".option-btn").forEach((btn) => {
        btn.onclick = () => {
          const uid = btn.dataset.uid;
          const chosen = btn.dataset.letter;
          const q = paper.questions.find((item) => item.uid === uid);
          if (mock) {
            if (mock.started === null || mock.report) return;
            if (mockElapsed() >= mock.limit) { finishMock(paper); return; }
            mock.answers[uid] = chosen;
            btn.closest(".question-box").querySelectorAll(".option-btn").forEach((option) =>
              option.classList.toggle("selected", option === btn));
            return;
          }
          const day = skills.localDay();
          const answered = new Set(state.webRecords.attempts.filter((item) => item.paper_key === paper.paper_key &&
            item.chosen && skills.localDay(new Date(item.submitted_at * 1000)) === day).map((item) => item.uid));
          answered.add(uid);
          recordAnswer({ ...q, paper_key: paper.paper_key }, chosen, paper.questions.every((item) => answered.has(item.uid)));
          saveState();
          renderPage();
        };
      });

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
              section: paper.section,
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

    function workshopRecord(paper, task) {
      return state.webRecords.compositions.find((row) => row.paper_key === paper.paper_key && row.uid === task.uid)
        || { paper_key: paper.paper_key, uid: task.uid, type: task.type, draft: "", rubric_checks: [], ai_feedback: "", updated_at: 0 };
    }

    function updateWorkshop(paper, task, patch, expectedDraft) {
      mergeSavedProgress();
      const previous = workshopRecord(paper, task);
      if (expectedDraft !== undefined && previous.draft !== expectedDraft) return;
      const updated_at = Math.max(Date.now() / 1000, previous.updated_at + 0.001);
      const record = { ...previous, ...patch, updated_at };
      state.webRecords.compositions = window.VerbaSync.mergeCompositions(state.webRecords.compositions, [record]);
      try { saveState(); } catch (error) { showToast("习作自动保存失败：" + error.message); }
      return record;
    }

    function renderWorkshop(root, paper) {
      const task = paper.tasks.find((entry) => entry.uid === workshopTask) || paper.tasks[0];
      const record = workshopRecord(paper, task);
      const rubric = tools.taskRubric(task);
      const clockKey = JSON.stringify([paper.paper_key, task.uid]);
      const timer = workshopClocks.get(clockKey) || { remaining: (task.time_limit_minutes || 30) * 60000, endsAt: null };
      workshopClocks.set(clockKey, timer);
      root.innerHTML = `
        <div class="card workshop-task">
          <div class="row space-between">
            <h2 class="card-title">写作与翻译工坊</h2>
            <select id="workshop-task" class="select-control" aria-label="选择主观题">
              ${paper.tasks.map((row) => `<option value="${escapeHtml(row.uid)}"${row.uid === task.uid ? " selected" : ""}>
                第 ${row.q_no} 题 · ${tools.taskTitle(row.type)}</option>`).join("")}
            </select>
          </div>
          <p class="workshop-pre">${escapeHtml(task.prompt)}</p>
          <div class="row"><span id="workshop-countdown" class="mono"></span>
            <button id="workshop-clock" class="btn-secondary" type="button"></button></div>
        </div>
        <div class="workshop-grid">
          <div class="card workshop-task">
            <label for="workshop-draft" class="card-title">我的作答</label>
            <textarea id="workshop-draft" class="textarea-control" rows="10" placeholder="在此作答…">${escapeHtml(record.draft)}</textarea>
            <div id="workshop-count"></div>
            ${task.min_words || task.max_words ? '<progress id="workshop-progress" aria-label="推荐词数进度"></progress>' : ""}
            <fieldset class="workshop-rubric">
              <legend>评分要点自查</legend>
              ${rubric.map((item, index) => `<label><input type="checkbox" value="${index}"${record.rubric_checks.includes(index) ? " checked" : ""}> ${escapeHtml(item)}</label>`).join("")}
            </fieldset>
            <div class="row">
              <button id="workshop-complete" class="btn-secondary" type="button">完成练习</button>
              <button id="workshop-grade" class="btn-primary" type="button">提交 AI 精批</button>
              <button id="workshop-export" class="btn-secondary" type="button">导出 Markdown</button>
            </div>
          </div>
          <div class="card workshop-task">
            <h3 class="card-title">参考与精批</h3>
            ${task.reference ? `<details open><summary>参考范文 / 译文</summary><p class="workshop-pre">${escapeHtml(task.reference)}</p></details>` : ""}
            <div id="workshop-feedback" data-uid="${escapeHtml(task.uid)}" class="markdown">${assistant.renderMarkdown(record.ai_feedback)}</div>
          </div>
        </div>`;
      const find = (id) => root.querySelector("#" + id);
      const draft = find("workshop-draft");
      const count = find("workshop-count");
      const progress = find("workshop-progress");
      const grade = find("workshop-grade");
      const complete = find("workshop-complete");
      const clock = find("workshop-clock");
      const label = find("workshop-countdown");
      const boxes = [...root.querySelectorAll(".workshop-rubric input")];
      function showCounts() {
        const { words, characters } = tools.wordCounts(draft.value);
        const { min_words: min, max_words: max } = task;
        const target = min && max ? min + "–" + max : min ? "至少 " + min : max ? "至多 " + max : "";
        const metric = `${words} 词${task.type === "translation" || /\p{Script=Han}/u.test(draft.value) ? " · " + characters + " 字符" : ""}`;
        const verdict = max && words > max ? "超出上限" : min && words < min ? "未达下限" : "已达标";
        count.textContent = metric + (target ? " · 推荐 " + target + " 词 · " + verdict : "");
        if (progress) {
          progress.max = min || max;
          progress.value = Math.min(words, progress.max);
        }
        grade.disabled = complete.disabled = !draft.value.trim();
      }
      function showClock() {
        const remaining = timer.endsAt === null ? timer.remaining : Math.max(0, timer.endsAt - Date.now());
        if (!remaining) { timer.remaining = 0; timer.endsAt = null; }
        label.textContent = remaining ? "剩余 " + elapsedLabel(remaining) : "已到时";
        clock.textContent = timer.endsAt !== null ? "暂停" : remaining ? (remaining === (task.time_limit_minutes || 30) * 60000 ? "开始" : "继续") : "重新计时";
      }
      find("workshop-task").onchange = (event) => { workshopTask = event.target.value; renderPage(); };
      draft.oninput = () => {
        showCounts();
        const previous = workshopRecord(paper, task);
        if (draft.value === previous.draft) return;
        updateWorkshop(paper, task, { draft: draft.value, ai_feedback: "" });
        find("workshop-feedback").replaceChildren();
      };
      for (const box of boxes) box.onchange = () => updateWorkshop(paper, task,
        { rubric_checks: boxes.filter((item) => item.checked).map((item) => Number(item.value)) });
      clock.onclick = () => {
        if (timer.endsAt === null) timer.endsAt = Date.now() + (timer.remaining || (task.time_limit_minutes || 30) * 60000);
        else {
          timer.remaining = Math.max(0, timer.endsAt - Date.now());
          timer.endsAt = null;
        }
        showClock();
      };
      complete.onclick = () => {
        updateWorkshop(paper, task, { completed_at: Date.now() / 1000 });
        showToast("已完成本篇练习");
      };
      grade.onclick = () => {
        const text = draft.value;
        openAssistant("composition", paper.paper_key, assistant.compositionPrompt(paper, task, text, rubric), {
          auto: true, backToWorkshop: true, feedback: (reply) => {
            const saved = updateWorkshop(paper, task, { ai_feedback: reply, completed_at: Date.now() / 1000 }, text);
            const target = document.getElementById("workshop-feedback");
            if (saved && target?.dataset.uid === task.uid && state.activePaperKey === paper.paper_key) {
              target.innerHTML = assistant.renderMarkdown(saved.ai_feedback);
            }
          },
        });
      };
      find("workshop-export").onclick = () => tools.download(tools.compositionExport(paper, task, workshopRecord(paper, task)), "verba-composition.md");
      showCounts();
      showClock();
      workshopTimer = setInterval(showClock, 250);
    }
    return {
      render: renderWorkbench,
      leave() { pauseMock(); collectorSpeech.stop(); listeningPanel?.pause(); },
      clearClock() { clearInterval(workshopTimer); },
      showObjectives() { workshopOpen = false; },
    };
  }

  root.VerbaWorkbenchPage = { create };
})(window);
