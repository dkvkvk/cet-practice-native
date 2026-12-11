// Answer records, targeted retries, and the reading phrasebook.
(function (root) {
  "use strict";

  function create({ state, tools, allPapers, paperByKey, questionLookup, showToast, saveState, navigate,
                    renderPage, escapeHtml, questionAiButtons, bindQuestionAI, openHighlight, openQuestion }) {
    let mistakesTab = "mistakes";
    const phraseFilters = { color: "", paper: "", query: "" };
    let redo = null;
    const mistakeFilters = { kind: "all", paper: "", query: "", pending: true };

    function setMastery(uid, resolved) {
      const sync = window.VerbaSync;
      const previous = state.webRecords.mastery.find((row) => row.uid === uid);
      const native = state.snapshot.study?.wrong_book?.find((row) => row.uid === uid);
      const prior = previous?.updated_at ?? (Date.parse(native?.updated_at || native?.last_wrong_at) / 1000 || 0);
      const updated_at = Math.max(Date.now() / 1000, prior + 0.001);
      state.webRecords.mastery = sync.mergeMastery(state.webRecords.mastery, [{ uid, resolved, updated_at }]);
    }

    function recordAnswer(row, chosen, roundFinished = false) {
      state.webRecords.attempts.push({ uid: row.uid, paper_key: row.paper_key, q_no: row.q_no,
        chosen, answer: row.answer, is_correct: Number(chosen === row.answer), submitted_at: Date.now() / 1000,
        ...(roundFinished && chosen ? { round_finished: true } : {}) });
      const explicit = state.webRecords.mastery.find((entry) => entry.uid === row.uid);
      const resolved = explicit?.resolved ?? state.snapshot.study?.wrong_book?.find((entry) => entry.uid === row.uid)?.resolved;
      if (chosen !== row.answer && resolved) {
        setMastery(row.uid, false);
      }
    }

    function currentMistakes(filters = mistakeFilters) {
      const native = state.snapshot.study?.wrong_book || [];
      const explicit = new Set(state.webRecords.mastery.map((row) => row.uid));
      const fromNative = native.filter((row) => !explicit.has(row.uid)).map((row) => ({
        uid: row.uid, resolved: Boolean(row.resolved), updated_at: (Date.parse(row.updated_at || row.last_wrong_at) || 0) / 1000,
      }));
      const records = {
        ...state.webRecords,
        mastery: window.VerbaSync.mergeMastery(state.webRecords.mastery, fromNative),
      };
      return tools.mistakeRows(records, questionLookup(), { ...filters, nativeWrong: native.map((row) => row.uid) });
    }

    function startRedo(rows) {
      const playable = rows.filter((row) => row.options?.length && row.answer);
      if (!playable.length) { showToast("当前没有可重练的题目。"); return; }
      redo = { rows: playable, index: 0, answers: Object.create(null), started: performance.now() };
      navigate("mistakes");
    }

    function renderRedo(root) {
      const current = redo.rows[redo.index];
      if (!current) {
        const result = tools.gradeRound(redo.rows, redo.answers, performance.now() - redo.started);
        root.innerHTML = `
          <h1 class="page-title">错题重练</h1>
          <section class="card"><h2 class="card-title">本轮结算</h2>
            <p>攻克率 ${result.accuracy}% · 答对 ${result.correct} / ${result.total} 题</p>
            <button class="btn-primary" id="redo-exit">返回错题拾遗</button></section>`;
      } else {
        const chosen = redo.answers[current.uid];
        const correct = chosen === current.answer;
        root.innerHTML = `
          <h1 class="page-title">错题重练</h1>
          <section class="card">
            <h2 class="card-title">${redo.index + 1} / ${redo.rows.length} · ${escapeHtml(current.paper_title || paperByKey(current.paper_key).title)}</h2>
            <p>${escapeHtml(current.stem)}</p>
            ${current.options.map((option) => `<button class="option-btn ${chosen && option[0] === current.answer ? "correct" :
              chosen === option[0] ? "wrong" : ""}" data-redo-option="${escapeHtml(option[0])}" ${chosen ? "disabled" : ""}>${escapeHtml(option)}</button>`).join("")}
            ${chosen ? `<p role="status">${correct ? "回答正确" : "回答有误 · 正确答案 " + escapeHtml(current.answer)}</p>
              <p>${escapeHtml(current.explanation)}</p>` : ""}
            <div class="row">
              ${correct ? '<button id="redo-mastered" class="btn-primary">标记为已掌握</button>' : ""}
              ${chosen ? '<button id="redo-next" class="btn-secondary">下一题</button>' : ""}
              ${chosen ? questionAiButtons(escapeHtml(current.uid)) : ""}
              <button id="redo-exit" class="btn-quiet">返回错题拾遗</button>
            </div>
          </section>`;
        root.querySelectorAll("[data-redo-option]").forEach((button) => {
          button.onclick = () => {
            redo.answers[current.uid] = button.dataset.redoOption;
            recordAnswer(current, button.dataset.redoOption);
            saveState();
            renderPage();
          };
        });
        bindQuestionAI(root, [current], undefined, chosen);
        const next = () => {
          redo.index += 1;
          if (redo.index === redo.rows.length) {
            const attempt = state.webRecords.attempts.findLast((row) => row.uid === current.uid && row.chosen);
            if (attempt) { attempt.round_finished = true; saveState(); }
          }
          renderPage();
        };
        const mastered = root.querySelector("#redo-mastered");
        if (mastered) mastered.onclick = () => { setMastery(current.uid, true); saveState(); next(); };
        const nextButton = root.querySelector("#redo-next");
        if (nextButton) nextButton.onclick = next;
      }
      root.querySelector("#redo-exit").onclick = () => { redo = null; renderPage(); };
    }

    function renderMistakes(root) {
      if (redo) { renderRedo(root); return; }
      const activeHighlights = window.VerbaHighlights.filterHighlights(state.webRecords.highlights, allPapers());
      root.innerHTML = `
        <div class="page-header">
          <div><h1 class="page-title">错题拾遗</h1></div>
          <div class="phrasebook-tabs" role="tablist" aria-label="错题与精读摘抄切换">
            <button type="button" class="${mistakesTab === "mistakes" ? "btn-primary" : "btn-quiet"}" data-mistakes-tab="mistakes" aria-pressed="${mistakesTab === "mistakes"}">错题与收藏</button>
            <button type="button" class="${mistakesTab === "phrases" ? "btn-primary" : "btn-quiet"}" data-mistakes-tab="phrases" aria-pressed="${mistakesTab === "phrases"}">精读摘抄本（${activeHighlights.length}）</button>
          </div>
        </div>
        <div id="mistakes-tab-body"></div>`;
      root.querySelectorAll("[data-mistakes-tab]").forEach((button) => {
        button.onclick = () => { mistakesTab = button.dataset.mistakesTab; renderMistakes(root); };
      });
      const body = root.querySelector("#mistakes-tab-body");
      if (mistakesTab === "phrases") {
        body.innerHTML = `
          <div class="card row mistake-filters">
            <select class="select-control" id="phrase-color" aria-label="标注颜色">
              <option value="">全部颜色</option><option value="yellow">黄色标注</option><option value="green">绿色标注</option><option value="blue">蓝色标注</option>
            </select>
            <select class="select-control" id="phrase-paper" aria-label="摘抄试卷筛选">
              <option value="">全部试卷</option>${allPapers().map((paper) =>
                `<option value="${escapeHtml(paper.paper_key)}">${escapeHtml(paper.title)}</option>`).join("")}
            </select>
            <input id="phrase-query" class="input-control" type="search" placeholder="搜索摘抄或札记" aria-label="搜索摘抄或札记">
            <button id="phrase-export" class="btn-secondary" type="button">导出全部摘抄 Markdown</button>
          </div><div id="phrase-results"></div>`;
        const result = body.querySelector("#phrase-results");
        const redrawPhrases = () => {
          const rows = window.VerbaHighlights.filterHighlights(state.webRecords.highlights, allPapers(), phraseFilters);
          body.querySelector("#phrase-export").disabled = !rows.length;
          result.innerHTML = rows.length ? rows.map((row, index) => `
            <article class="card phrasebook-card" data-highlight-color="${escapeHtml(row.color)}">
              <div class="row space-between">
                <strong>${escapeHtml(row.paper_title)} · ${row.target === "transcript" ? "听力原文" : "正文"}</strong>
                <span class="muted">${window.VerbaHighlights.COLORS[row.color] || ""}色标注</span>
              </div>
              <blockquote>${escapeHtml(row.text)}</blockquote>
              ${row.note ? `<p class="muted">札记：${escapeHtml(row.note)}</p>` : ""}
              <div class="row">
                <button type="button" class="btn-quiet" data-phrase-copy="${index}">复制佳句</button>
                <button type="button" class="btn-quiet" data-phrase-open="${index}">打开原卷</button>
              </div>
            </article>`).join("") : '<p class="card muted">暂无符合筛选的精读摘抄。在研习案台划词并选择颜色标注后，此处会自动汇总。</p>';
          result.querySelectorAll("[data-phrase-copy]").forEach((button) => {
            button.onclick = () => {
              const text = rows[Number(button.dataset.phraseCopy)]?.text || "";
              if (navigator.clipboard?.writeText) navigator.clipboard.writeText(text).then(() => showToast("已复制佳句。")).catch(() => showToast("复制失败，请手动选中。"));
              else showToast("当前环境不支持一键复制。");
            };
          });
          result.querySelectorAll("[data-phrase-open]").forEach((button) => {
            button.onclick = () => {
              const row = rows[Number(button.dataset.phraseOpen)];
              if (row) openHighlight(row);
            };
          });
        };
        for (const key of ["color", "paper", "query"]) {
          const input = body.querySelector("#phrase-" + key);
          input.value = phraseFilters[key];
          input[key === "query" ? "oninput" : "onchange"] = () => { phraseFilters[key] = input.value; redrawPhrases(); };
        }
        body.querySelector("#phrase-export").onclick = () => tools.download(
          window.VerbaHighlights.exportAllNotes(window.VerbaHighlights.filterHighlights(state.webRecords.highlights, allPapers(), phraseFilters), allPapers()),
          "精读摘抄本.md"
        );
        redrawPhrases();
        return;
      }
      body.innerHTML = `
        <div class="card row mistake-filters">
          <select class="select-control" id="mistake-kind" aria-label="记录类型">
            <option value="all">全部</option><option value="wrong">错题</option><option value="favorite">收藏</option>
          </select>
          <select class="select-control" id="mistake-paper" aria-label="试卷筛选">
            <option value="">全部试卷</option>${allPapers().map((paper) =>
              `<option value="${escapeHtml(paper.paper_key)}">${escapeHtml(paper.title)}</option>`).join("")}
          </select>
          <input id="mistake-query" class="input-control" type="search" placeholder="搜索题目" aria-label="搜索题目">
          <label><input id="mistake-pending" type="checkbox"> 只看待攻克</label>
          <button id="mistake-redo" class="btn-primary">重做当前错题</button>
          <button id="mistake-export" class="btn-secondary">导出 Markdown</button>
        </div><div id="mistake-results"></div>`;
      const result = body.querySelector("#mistake-results");
      const redraw = () => {
        const rows = currentMistakes();
        body.querySelector("#mistake-redo").disabled = !rows.some((row) => row.wrong && row.options?.length);
        body.querySelector("#mistake-export").disabled = !rows.length;
        result.innerHTML = rows.length ? rows.map((row, index) => `
          <article class="card">
            <div class="row space-between"><strong>${escapeHtml(row.paper_title || row.uid)}
              ${row.q_no ? " · 第 " + row.q_no + " 题" : ""}</strong>
              <span class="muted">${row.wrong ? (row.resolved ? "已掌握" : "待攻克") : "收藏"}</span></div>
            <p>${escapeHtml(row.stem)}</p>
            ${row.explanation ? `<div class="explain-box">${escapeHtml(row.explanation)}</div>` : ""}
            ${row.options?.length ? questionAiButtons(escapeHtml(row.uid)) : ""}
            ${row.paper_key && allPapers().some((paper) => paper.paper_key === row.paper_key) ?
              `<button class="btn-quiet" type="button" data-open-question="${index}">查看原题</button>` : ""}
            ${row.wrong ? `<button class="btn-quiet" data-mistake-index="${index}">${row.resolved ? "恢复" : "标记为已掌握"}</button>` : ""}
          </article>`).join("") : '<p class="card muted">暂无符合筛选的记录。</p>';
        bindQuestionAI(result, rows);
        for (const button of result.querySelectorAll("[data-open-question]")) button.onclick = () => {
          const row = rows[Number(button.dataset.openQuestion)];
          openQuestion(row.paper_key, row.uid);
        };
        result.querySelectorAll("[data-mistake-index]").forEach((button) => {
          button.onclick = () => {
            const row = rows[Number(button.dataset.mistakeIndex)];
            setMastery(row.uid, !row.resolved);
            saveState();
            redraw();
          };
        });
      };
      for (const key of ["kind", "paper", "query", "pending"]) {
        const input = body.querySelector("#mistake-" + key);
        if (key === "pending") input.checked = mistakeFilters[key];
        else input.value = mistakeFilters[key];
        input[key === "query" ? "oninput" : "onchange"] = () => {
          mistakeFilters[key] = key === "pending" ? input.checked : input.value;
          redraw();
        };
      }
      body.querySelector("#mistake-redo").onclick = () => startRedo(currentMistakes().filter((row) => row.wrong));
      body.querySelector("#mistake-export").onclick = () => tools.download(tools.mistakeExport(currentMistakes()
        .map((row) => ({ ...row, q_no: row.q_no || "—", paper_key: row.paper_key || row.uid }))), "错题整理稿.md");
      redraw();
    }

    return { recordAnswer, currentMistakes, startRedo, renderMistakes };
  }

  root.VerbaAppReview = { create };
})(window);
