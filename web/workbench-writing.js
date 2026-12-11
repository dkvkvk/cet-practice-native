// Writing and translation tasks, drafts, timers and feedback.
(function (root) {
  "use strict";

  function create({ state, saveState, scheduleSave, renderPage, escapeHtml, showToast, openAssistant,
                    tools, assistant, mergeSavedProgress }, elapsedLabel) {
    let workshopTask = "";
    let workshopTimer = null;
    const workshopClocks = new Map();

    function workshopRecord(paper, task) {
      return state.webRecords.compositions.find((row) => row.paper_key === paper.paper_key && row.uid === task.uid)
        || { paper_key: paper.paper_key, uid: task.uid, type: task.type, draft: "", rubric_checks: [], ai_feedback: "", updated_at: 0 };
    }

    function updateWorkshop(paper, task, patch, { expectedDraft, deferred = false } = {}) {
      mergeSavedProgress();
      const previous = workshopRecord(paper, task);
      if (expectedDraft !== undefined && previous.draft !== expectedDraft) return;
      const updated_at = Math.max(Date.now() / 1000, previous.updated_at + 0.001);
      const record = { ...previous, ...patch, updated_at };
      const rows = state.webRecords.compositions;
      const index = rows.findIndex((row) => row.paper_key === paper.paper_key && row.uid === task.uid);
      if (index >= 0) rows[index] = record;
      else rows.push(record);
      if (deferred) scheduleSave();
      else try { saveState(); } catch (error) { showToast("习作自动保存失败：" + error.message); }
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
          ${window.VerbaWebContent.imagesMarkup(task.images, escapeHtml, "作文题图")}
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
            <details class="writing-reference">
              <summary>学术连接词与常用表达</summary>
              <dl>
                <div><dt>补充论点</dt><dd>Furthermore · In addition · Equally important</dd></div>
                <div><dt>对比让步</dt><dd>However · By contrast · Although …</dd></div>
                <div><dt>阐明因果</dt><dd>As a result · Consequently · This contributes to …</dd></div>
                <div><dt>举例收束</dt><dd>For instance · Taken together · These findings suggest that …</dd></div>
                <div><dt>准确措辞</dt><dd>a significant change（显著变化）· address a problem（应对问题）· an effective approach（有效方法）</dd></div>
              </dl>
            </details>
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
        const verdict = max && words > max ? `超出 ${words - max} 词` : min && words < min ? `还需 ${min - words} 词` : "已达标";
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
        updateWorkshop(paper, task, { draft: draft.value, ai_feedback: "" }, { deferred: true });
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
        if (paper.sections?.length) renderPage();
      };
      grade.onclick = () => {
        const text = draft.value;
        openAssistant("composition", paper.paper_key, assistant.compositionPrompt(paper, task, text, rubric), {
          auto: true, backToWorkshop: true, feedback: (reply) => {
            const saved = updateWorkshop(paper, task, { ai_feedback: reply, completed_at: Date.now() / 1000 }, { expectedDraft: text });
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
      render: renderWorkshop,
      select(uid) { workshopTask = uid; },
      overview(paper, tasks, title) {
        return `<section class="card workshop-overview"><h2 class="card-title">${escapeHtml(title)}</h2>
          ${tasks.map((task) => {
            const record = workshopRecord(paper, task);
            return `<article><h3>第 ${task.q_no} 题</h3><p class="workshop-pre">${escapeHtml(task.prompt)}</p>
              ${window.VerbaWebContent.imagesMarkup(task.images, escapeHtml, "作文题图")}
              ${record.draft ? `<h4>我的作答</h4><p class="workshop-pre">${escapeHtml(record.draft)}</p>` : ""}
              ${task.reference ? `<details><summary>参考作答</summary><p class="workshop-pre">${escapeHtml(task.reference)}</p></details>` : ""}
              <button type="button" class="btn-secondary" data-overview-task="${escapeHtml(task.uid)}">打开第 ${task.q_no} 题</button></article>`;
          }).join("")}</section>`;
      },
      clearClock() { clearInterval(workshopTimer); workshopTimer = null; },
    };
  }

  root.VerbaWorkbenchWriting = { create };
})(window);
