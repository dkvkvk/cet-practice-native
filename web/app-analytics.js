// Preparation, review forecasting and activity reports.
(function (root) {
  "use strict";

  function create({ state, tools, statsSummary, currentMistakes, focusSummary, openReviewQueue }) {
    let spellingDays = 14;
    let goalDays = 14;
    let reviewDays = 7;

    function renderAnalytics(root) {
      const s = statsSummary();
      const reviewedCards = (state.snapshot.vocabulary || []).filter((c) => Number(c.reviewed_at || 0) > 0).length;
      const skills = window.VerbaVocabStudy;
      const study = state.snapshot.vocab_study || skills.normalize({});
      const spelling = skills.dailySummary(study, spellingDays);
      const activity = skills.spellingDays(study, spellingDays);
      const goals = skills.goalCalendar(study, goalDays);
      const mastery = window.VerbaSync.mergeMastery(state.webRecords.mastery, (state.snapshot.study?.wrong_book || []).map((row) => ({
        uid: row.uid, resolved: Boolean(row.resolved), updated_at: (tools.activityTime(row.updated_at || row.last_wrong_at) || 0) / 1000,
      })));
      const review = skills.periodReport(study, reviewDays, new Date(), { mastery, compositions: state.webRecords.compositions });
      const goalStatus = { none: "未练习", active: "进行中", met: "已达标" };
      const mistakes = skills.topMissedLetters(study);
      const allMissed = skills.allMissedLetters(study);
      const maxMissed = Math.max(0, ...Object.values(allMissed));
      const keyLevel = (count) => !count || !maxMissed ? 0 : count / maxMissed <= 0.34 ? 1 : count / maxMissed <= 0.67 ? 2 : 3;
      const qwertyRows = ["QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"];
      const wrong = currentMistakes({ pending: false, kind: "wrong", query: "", paper: "" });
      const after = new Date();
      after.setHours(0, 0, 0, 0);
      after.setDate(after.getDate() - 29);
      const attempts = state.webRecords.attempts.filter((row) => row.submitted_at * 1000 >= +after);
      const native = (state.snapshot.study?.sessions || []).filter((row) => tools.activityTime(row.submitted_at) >= +after).map((row) => {
        try { return JSON.parse(row.result_json) || {}; } catch { return {}; }
      });
      const [mastered, resolved, accuracy, essays] = tools.readiness({
        cards: s.cards, mastered: state.snapshot.vocabulary.filter((card) => card.stage >= 3).length,
        wrong: wrong.length, resolved: wrong.filter((row) => row.resolved).length,
        answers: attempts.length + native.reduce((n, row) => n + (row.correct || 0) + (row.wrong || 0) + (row.unanswered || 0), 0),
        correct: attempts.filter((row) => Number(row.is_correct) === 1).length + native.reduce((n, row) => n + (row.correct || 0), 0),
        essays: state.webRecords.compositions.filter((row) => row.draft.trim() || row.ai_feedback.trim()).length,
      });
      const forecast = window.VerbaVocabCore.srsForecast(state.snapshot.vocabulary);
      const maxForecast = Math.max(1, ...forecast.next_7_days.map((item) => item.count));
      const rateLabel = (value) => value === null ? "—" : value + "%";
      const level = (keys) => keys === 0 ? 0 : keys < 20 ? 1 : keys < 60 ? 2 : 3;
      root.innerHTML = `
        <div class="page-header">
          <div>
            <h1 class="page-title">学情析微</h1>
            <p class="page-sub">汇总本机与云端互通后的做题正确率、复习打卡与札记沉淀。</p>
          </div>
        </div>
        <div class="metrics-grid">
          <div class="metric-card"><div class="metric-value">${s.attempts}</div><div class="metric-label">网页作答</div></div>
          <div class="metric-card"><div class="metric-value">${s.acc}</div><div class="metric-label">网页正确率</div></div>
          <div class="metric-card"><div class="metric-value">${reviewedCards}</div><div class="metric-label">已温故词卡</div></div>
          <div class="metric-card"><div class="metric-value">${s.desktopSessions}</div><div class="metric-label">同步到的桌面练习</div></div>
        </div>
        <section class="card" aria-labelledby="analytics-focus">
          <h2 class="card-title" id="analytics-focus">专注时长</h2><p>${focusSummary(study)}</p>
        </section>
        <section class="card" aria-labelledby="readiness-title">
          <h2 class="card-title" id="readiness-title">备考准备度总览</h2>
          <p>写译专项 · ${window.Writing.stats(state.webRecords.compositions)}</p>
          <dl class="readiness-grid">
            ${[[rateLabel(mastered), "词库掌握率"], [rateLabel(resolved), "错题清零率"],
              [rateLabel(accuracy), "近 30 天正确率"], [essays, "写译沉淀篇数"]].map(([value, title]) =>
                `<div><dt>${title}</dt><dd>${value}</dd></div>`).join("")}
          </dl>
        </section>
        <section class="card" aria-labelledby="srs-forecast-title">
          <div class="row space-between">
            <h2 class="card-title" id="srs-forecast-title">记忆曲线与未来 7 天复习负荷</h2>
            <button type="button" id="srs-review-now" class="btn-secondary"${s.due ? "" : " disabled"}>立即复习到期词卡（${s.due}）</button>
          </div>
          <dl class="srs-stage-grid">
            ${[["new", "新词 (阶段 0)"], ["learning", "巩固中 (阶段 1–2)"],
              ["familiar", "熟悉 (阶段 3–4)"], ["mastered", "已掌握 (阶段 5+)"]].map(([stage, title]) =>
                `<div><dt>${title}</dt><dd><button type="button" class="btn-quiet forecast-queue"
                  data-review-stage="${stage}" aria-label="复习${title} · ${forecast[stage]} 词"${forecast[stage] ? "" : " disabled"}>${forecast[stage]}</button></dd></div>`).join("")}
          </dl>
          <ul class="srs-days" aria-label="未来 7 天预计到期词卡">
            ${forecast.next_7_days.map(({ day, count }, index) => {
              const label = index === 0 ? "今日" : day.slice(5).replace("-", "/");
              const pct = count ? Math.max(14, Math.round(count * 100 / maxForecast)) : 0;
              const detail = `${day} · 预计到期 ${count} 词`;
              return `<li title="${detail}" aria-label="${detail}"><span class="srs-bar-wrap"><span class="srs-bar" style="height:${pct}%"></span></span>
                <button class="btn-quiet forecast-queue" type="button" data-review-day="${day}" aria-label="复习 ${detail}"${count ? "" : " disabled"}>${count}</button><small>${label}</small></li>`;
            }).join("")}
          </ul>
        </section>
        <section class="card" aria-labelledby="period-report-title">
          <div class="row space-between">
            <h2 class="card-title" id="period-report-title">学习复盘</h2>
            <div class="row period-report-actions" role="group" aria-label="复盘范围">
              ${[[7, "本周复盘"], [30, "本月复盘"]].map(([days, title]) => `<button class="${days === reviewDays ? "btn-primary" : "btn-quiet"}"
                data-review-days="${days}" aria-pressed="${days === reviewDays}">${title}</button>`).join("")}
            </div>
          </div>
          <p class="muted"><span>${review.current.start} 至 ${review.current.end}</span> · 对比上期 <span>${review.previous.start} 至 ${review.previous.end}</span></p>
          <dl class="period-report-grid">
            ${Object.entries(tools.REPORT_LABELS).map(([key, label]) => `<div><dt>${label}</dt><dd>${review.current[key]}
              <small>${tools.reportChange(review.delta[key])}</small></dd></div>`).join("")}
          </dl>
          <h3 class="spelling-mistakes-title">本期易错字母</h3>
          <p>${review.current.top_letters.map(([letter, count]) => letter + " " + count + " 次").join(" · ") || "暂无记录"}</p>
          <button type="button" id="period-report-export" class="btn-secondary">导出复盘 Markdown</button>
        </section>
        <section class="card" aria-labelledby="goal-calendar-title">
          <div class="row space-between">
            <h2 class="card-title" id="goal-calendar-title">每日目标达成日历</h2>
            <div class="row" role="group" aria-label="目标统计时间范围">
              ${[14, 30].map((days) => `<button class="${days === goalDays ? "btn-primary" : "btn-quiet"}"
                data-goal-days="${days}" aria-label="目标近 ${days} 天" aria-pressed="${days === goalDays}">近 ${days} 天</button>`).join("")}
            </div>
          </div>
          <p>每天 ${goals.goal} 词 · 达标 ${goals.attained} 天（${goals.rate}%）· 当前连续 ${goals.current} 天 · 最长连续 ${goals.longest} 天</p>
          <ul class="spelling-heatmap goal-calendar" aria-label="每日词汇目标">
            ${goals.entries.map(({ day, words, status }) => {
              const detail = day + " · " + goalStatus[status] + " · " + words + " / " + goals.goal + " 词";
              return `<li data-status="${status}" title="${detail}" aria-label="${detail}">${day.slice(5).replace("-", "/")}</li>`;
            }).join("")}
          </ul>
          <div class="row goal-legend">${Object.entries(goalStatus).map(([key, label]) =>
            `<span data-status="${key}">${label}</span>`).join("")}</div>
        </section>
        <section class="card" aria-labelledby="spelling-title">
          <div class="row space-between">
            <h2 class="card-title" id="spelling-title">词汇拼写</h2>
            <div class="row" role="group" aria-label="拼写统计时间范围">
              ${[14, 30].map((days) => `<button class="${days === spellingDays ? "btn-primary" : "btn-quiet"}"
                data-spelling-days="${days}" aria-pressed="${days === spellingDays}">近 ${days} 天</button>`).join("")}
            </div>
          </div>
          <p class="muted">${spelling.keystrokes || spelling.rounds
            ? `拼对 ${spelling.words} 词 · 完成 ${spelling.rounds} 轮 · 按键正确率 ${window.VerbaVocabPage.accuracy(spelling.accuracy)} · ${spelling.wpm} WPM`
            : "完成拼写或默写后，这里会汇总练习量与按键正确率。"}</p>
          <ul class="spelling-heatmap" aria-label="拼写打卡，颜色越深代表按键越多">
            ${activity.map(({ day, keystrokes }) => {
              const detail = `${day} · ${keystrokes} 次按键`;
              return `<li data-level="${level(keystrokes)}" title="${detail}" aria-label="${detail}">${day.slice(5).replace("-", "/")}</li>`;
            }).join("")}
          </ul>
          <h3 class="spelling-mistakes-title">累计易错字母</h3>
          ${mistakes.length ? `<ol class="spelling-mistakes">${mistakes.map(([letter, count]) =>
            `<li><button type="button" class="btn-quiet" data-review-letter="${letter}" aria-label="练习易错字母 ${letter}">
              <strong>${letter}</strong> <span>${count} 次</span></button></li>`).join("")}</ol>` : '<p class="muted">暂无错按字母。</p>'}
          <h3 class="spelling-mistakes-title" style="margin-top:14px;">QWERTY 键位错按热力图</h3>
          <div class="qwerty-heatmap" role="group" aria-label="QWERTY 键盘键位错按热力图">
            ${qwertyRows.map((row) => `<div class="qwerty-row">${Array.from(row, (ch) => {
              const count = allMissed[ch] || 0;
              const detail = `${ch} 键 · 累计错按 ${count} 次`;
              return `<span class="qwerty-key" data-level="${keyLevel(count)}" title="${detail}" aria-label="${detail}"><span>${ch}</span>${count ? `<small>${count}</small>` : ""}</span>`;
            }).join("")}</div>`).join("")}
          </div>
        </section>
        <div class="card">
          <h2 class="card-title">跨端数据状态</h2>
          <p class="muted">当前浏览器含 ${s.cards} 张共同步词卡、${s.notes} 篇网页札记，及 ${s.desktopSessions} 条桌面端保留练习场次。可在「云端互通」页面随时双向合并。</p>
        </div>
      `;
      root.querySelector("#srs-review-now").onclick = () => openReviewQueue({});
      for (const [filter, selector] of [["stage", "[data-review-stage]"], ["day", "[data-review-day]"], ["letter", "[data-review-letter]"]]) {
        for (const button of root.querySelectorAll(selector)) {
          button.onclick = () => openReviewQueue({ [filter]: button.dataset["review" + filter[0].toUpperCase() + filter.slice(1)] });
        }
      }
      root.querySelectorAll("[data-review-days]").forEach((button) => {
        button.onclick = () => {
          reviewDays = Number(button.dataset.reviewDays);
          renderAnalytics(root);
          root.querySelector(`[data-review-days="${reviewDays}"]`).focus({ preventScroll: true });
        };
      });
      root.querySelector("#period-report-export").onclick = () =>
        tools.download(tools.periodReportMarkdown(review), (reviewDays === 7 ? "学习周报" : "学习月报") + ".md");
      root.querySelectorAll("[data-spelling-days]").forEach((button) => {
        button.onclick = () => {
          spellingDays = Number(button.dataset.spellingDays);
          renderAnalytics(root);
          root.querySelector(`[data-spelling-days="${spellingDays}"]`).focus({ preventScroll: true });
        };
      });
      root.querySelectorAll("[data-goal-days]").forEach((button) => {
        button.onclick = () => {
          goalDays = Number(button.dataset.goalDays);
          renderAnalytics(root);
          root.querySelector(`[data-goal-days="${goalDays}"]`).focus({ preventScroll: true });
        };
      });
    }

    return { renderAnalytics };
  }

  root.VerbaAppAnalytics = { create };
})(window);
