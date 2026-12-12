// Verba Folio Web Edition SPA
(function () {
  const STORAGE_KEY = "verba_folio_web_state_v1";
  const tools = window.VerbaStudyTools;
  const assistant = window.VerbaAssistant;
  const skills = window.VerbaVocabStudy;
  const paperLibrary = window.VerbaWebContent.create({ enabled: window.VerbaAssetsConfig.papers, revision: window.VerbaAssetsConfig.paperRevision });
  let loadingCatalog = window.VerbaAssetsConfig.papers;
  const ambient = new window.VerbaAmbientAudio.AmbientAudio();
  const ambientPresets = window.VerbaAmbientAudio.PRESETS;
  const collectorSpeech = new window.VerbaPronunciation((message) => showToast(message));
  const study = () => state.snapshot.vocab_study ||= skills.normalize({});
  function defaultState() {
    return {
      exam: "cet6",
      page: "today",
      preset: "oxford",
      dark: false,
      onboardingVersion: 0,
      starterVocabLoaded: false,
      starterPhonesVersion: 0,
      fonts: { ui: "", display: "", reading: "", mono: "" },
      activePaperKey: "cet6-2025-12-sample",
      customPapers: [],
      snapshot: {
        format: window.VerbaSync.LAN_FORMAT,
        study: null,
        vocabulary: [],
      },
      webRecords: {
        bookmarks: [],
        notes: [],
        attempts: [],
        mastery: [],
        compositions: [],
        highlights: [],
      },
      ai: {
        baseUrl: "https://api.openai.com/v1",
        apiKey: "",
        model: "gpt-4o-mini",
        mode: "general",
        activeThread: "general",
        threads: { general: [] },
      },
      cloud: {
        mode: "gist",
        token: "",
        gistId: "",
        repo: "",
        branch: "main",
        user: "",
        lastSyncAt: 0,
      },
    };
  }

  let focusControls;
  let hadStoredState = false;
  let paperChosen = false;
  let lastSavedState = null;
  let lastWriteParent;
  let storageMergeCount = 0;
  let state = loadState();
  const storageWriter = window.VerbaStateStorage.createWriter(writeState);
  const syncSignature = () => {
    const { vocab_study, ...snapshot } = state.snapshot;
    return JSON.stringify([snapshot, state.webRecords,
      vocab_study && Object.values(vocab_study).some((part) => Object.keys(part).length) ? vocab_study : null]);
  };
  let savedStudy = syncSignature();
  const experience = window.VerbaExperience;
  const appearance = window.VerbaAppAppearance.create({
    state, skills, study, mergeSavedProgress, saveState, experience,
    navigate: (page) => navigate(page), renderPage: () => renderPage(),
    openWelcomeGuide: () => openWelcomeGuide(), openSyncHelp: (topic) => openSyncHelp(topic),
  });
  const { applyAppearance, applyZen, toggleZen, cycleTheme, readingScale, renderSettings } = appearance;
  const { openAssistant, renderAssistant, questionAiButtons, bindQuestionAI } = window.VerbaAppAssistant.create({
    state, allPapers, tools, assistant, experience, escapeHtml, showToast, saveState,
    navigate: (page) => navigate(page), renderPage: () => renderPage(),
  });
  const { recordAnswer, currentMistakes, startRedo, renderMistakes } = window.VerbaAppReview.create({
    state, tools, allPapers, paperByKey, questionLookup, showToast, saveState, escapeHtml, questionAiButtons, bindQuestionAI,
    navigate: (page) => navigate(page), renderPage: () => renderPage(),
    openQuestion: openPaperQuestion,
    openHighlight: async (row) => {
      const paper = allPapers().find((paper) => paper.paper_key === row.paper_key);
      if (!paper) { showToast("此设备没有对应试卷。"); return; }
      if (await openPaperCommand(paper)) workbenchPage.locateHighlight(row);
    },
  });
  const { renderAnalytics } = window.VerbaAppAnalytics.create({
    state, tools, statsSummary, currentMistakes, focusSummary, openReviewQueue,
  });
  const syncController = window.VerbaSyncPage.createController(state, { saveState, applyAppearance, updateSyncBadge });
  const vocabularyPage = new window.VerbaVocabPage.VocabularyPage({
    snapshot: () => state.snapshot,
    escape: escapeHtml,
    save: saveState,
    mergeSavedProgress,
    toast: showToast,
    paperKnown: (key) => allPapers().some((paper) => paper.paper_key === key),
    openPaper: openPaperQuestion,
    ask: (card, source = window.VerbaSync.wordContexts(card.contexts)[0]) =>
      openAssistant("vocabulary", source?.paper_key, assistant.wordPrompt(card, source), { title: source?.title }),
    askSimilar: (card, rows) => {
      const source = window.VerbaSync.wordContexts(card.contexts)[0];
      const words = [card, ...rows].map((row) => row.term + " · " + (row.meaning || "暂无释义"));
      openAssistant("vocabulary", source?.paper_key, "请辨析这组形近易混词，说明词义、拼写和典型用法。\n" + words.join("\n"), { title: source?.title });
    },
  });

  const workbenchPage = window.VerbaWorkbenchPage.create({
    state, allPapers, allPapersForExam, paperByKey, readingScale, experience, saveState, scheduleSave, flushSave,
    renderPage: () => renderPage(),
    escapeHtml, showToast, openPaperCommand, openAssistant, questionAiButtons, bindQuestionAI, recordAnswer, startRedo,
    tools, skills, study, assistant, collectorSpeech, mergeSavedProgress,
  });


  const { navigate, setExam, renderPage, openWelcomeGuide, openSyncHelp, setSidebar, requestedRoute } =
    window.VerbaAppRouter.create({
      state, saveState: saveInMemoryOnFailure, allPapersForExam, applyZen,
      clearPageClock: () => workbenchPage.clearClock(),
      leaveVocab: () => vocabularyPage.leave(), leaveWorkbench: () => workbenchPage.leave(),
      renderers: {
        today: renderToday, vocab: (root) => vocabularyPage.render(root),
        studio: (root) => window.Writing.render(root, { state, saveState: saveInMemoryOnFailure, scheduleSave, mergeSavedProgress, openAssistant, escapeHtml, showToast }),
        workbench: renderWorkbench, mistakes: renderMistakes, analytics: renderAnalytics,
        assistant: renderAssistant, settings: renderSettings,
        sync: (root) => window.VerbaSyncPage.render(root,
          { state, openSyncHelp, saveState, showToast, applyAppearance, exportBackup, syncController,
            progressVersion: () => `${state.cloud.revision || 0}:${storageMergeCount}` }),
      },
    });

  function loadState() {
    const base = defaultState();
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return base;
      hadStoredState = true;
      const parsed = JSON.parse(raw);
      if (!window.VerbaVocabCore.isObject(parsed)) throw new Error("本地学习档案格式无效。");
      lastSavedState = raw;
      const saved = {
        ...base,
        ...parsed,
        fonts: { ...base.fonts, ...(parsed.fonts || {}) },
        snapshot: window.VerbaSync.normalizeSnapshot(parsed.snapshot),
        webRecords: window.VerbaSync.normalizeWebRecords(parsed.webRecords),
        ai: { ...base.ai, ...(parsed.ai || {}), threads: { ...base.ai.threads, ...((parsed.ai && parsed.ai.threads) || {}) } },
        cloud: { ...base.cloud, ...(parsed.cloud || {}) },
      };
      const { global: legacy, ...threads } = saved.ai.threads;
      saved.ai.threads = { ...threads, general: threads.general?.length ? threads.general : legacy || [] };
      if (saved.ai.activeThread === "global") saved.ai.activeThread = "general";
      saved.ai.mode = { hint: "options", passage: "sentence", grade: "composition", vocab: "vocabulary" }[saved.ai.mode]
        || (Object.hasOwn(assistant.MODES, saved.ai.mode) ? saved.ai.mode : "general");
      saved.customPapers = (Array.isArray(parsed.customPapers) ? parsed.customPapers : []).flatMap((paper) => {
        try { return [tools.normalizePaper(paper)]; } catch { return []; }
      });
      if (saved.dark && !saved.snapshot.vocab_study?.settings?.theme_mode) {
        saved.snapshot.vocab_study ||= window.VerbaVocabStudy.normalize({});
        window.VerbaVocabStudy.setSetting(saved.snapshot.vocab_study, "theme_mode", "dark");
      }
      return saved;
    } catch {
      return base;
    }
  }

  function reportStorageFailure(error) {
    const warning = document.getElementById("storage-warning");
    const message = error.name === "QuotaExceededError"
      ? "浏览器存储空间已满。未保存的学习记录仍在此页，请先导出备份，释放空间后重试。"
      : "浏览器暂时无法保存。未保存的学习记录仍在此页，请先导出备份或重试保存。";
    if (!warning) { showToast(message); return; }
    warning.querySelector("span").textContent = message;
    warning.hidden = false;
  }

  function reconcileStored(before, raw) {
    const outside = JSON.parse(raw);
    if (!window.VerbaVocabCore.isObject(outside)) throw new Error("本地学习档案格式无效。");
    const result = window.VerbaStateStorage.reconcile(state, JSON.parse(before || "{}"), outside, tools.normalizePaper);
    if (result.changed) storageMergeCount++;
    if (result.conflict) showToast("另一标签页同时修改了同一条记录。已合并学习进度，请检查该记录。");
    return result.changed;
  }

  function mergeSavedProgress(event, requireRead = false) {
    try {
      const stored = localStorage.getItem(STORAGE_KEY);
      let changed = false;
      if (stored && stored !== lastSavedState) {
        changed = reconcileStored(lastSavedState, stored);
        lastSavedState = stored;
      }
      // If two tabs wrote from the same storage value, the event can carry a
      // branch that was overwritten before we could read it from localStorage.
      if (event?.newValue && event.newValue !== stored && event.oldValue === lastWriteParent) {
        if (reconcileStored(event.oldValue, event.newValue)) {
          showToast("检测到两个标签页同时保存，已保留并重新保存合并后的学习记录。");
          scheduleSave();
          changed = true;
        }
      }
      return changed;
    } catch (error) {
      if (requireRead) throw error;
      reportStorageFailure(error);
      return false;
    }
  }

  function writeState() {
    const previousRevision = state.cloud.revision;
    let signature, serialized;
    try {
      mergeSavedProgress(undefined, true);
      signature = syncSignature();
      window.VerbaSync.trackChanges(state.cloud, savedStudy, signature);
      serialized = JSON.stringify(state);
      if (serialized !== lastSavedState) localStorage.setItem(STORAGE_KEY, serialized);
    } catch (error) {
      state.cloud.revision = previousRevision;
      reportStorageFailure(error);
      throw error;
    }
    if (serialized !== lastSavedState) lastWriteParent = lastSavedState;
    savedStudy = signature;
    lastSavedState = serialized;
    const warning = document.getElementById("storage-warning");
    if (warning) warning.hidden = true;
    updateSyncBadge();
    refreshAmbient();
    if (state.cloud.revision !== previousRevision) syncController.schedule();
  }

  function saveState() { return storageWriter.flush(true); }
  function saveInMemoryOnFailure() {
    try { saveState(); } catch { /* The shell warning keeps a retry available. */ }
  }
  function scheduleSave() { storageWriter.schedule(); }
  function flushSave() {
    try { storageWriter.flush(); } catch { /* Keep pending edits in memory for manual retry. */ }
  }

  function showToast(msg) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.add("hidden"), 2800);
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }


  function allPapers() {
    return [...paperLibrary.entries(), ...window.VERBA_SAMPLE_PAPERS, ...state.customPapers];
  }

  function renderWorkbench(root) {
    const paper = paperLibrary.get(state.activePaperKey);
    const waitingForDefault = !hadStoredState && !paperChosen;
    const waitingForSelected = !paper && !allPapers().some((entry) => entry.paper_key === state.activePaperKey);
    if (loadingCatalog && (waitingForDefault || waitingForSelected)) {
      root.innerHTML = '<h1 class="page-title">研习案台</h1><section class="card"><p role="status">正在读取真题目录…</p></section>';
      return;
    }
    if (!paper?.online) { workbenchPage.render(root); return; }
    workbenchPage.leave();
    const key = paper.paper_key;
    const active = () => state.page === "workbench" && state.activePaperKey === key && status.isConnected;
    root.innerHTML = `
      <div class="page-header"><div><h1 class="page-title">研习案台</h1><p class="page-sub">${escapeHtml(paper.title)}</p></div>
        <select id="paper-picker" class="select-control" aria-label="研习试卷">${allPapers().map((entry) =>
          `<option value="${escapeHtml(entry.paper_key)}" ${entry.paper_key === key ? "selected" : ""}>${escapeHtml(entry.title)}</option>`).join("")}</select>
      </div>
      <section class="card"><p id="paper-load-status" role="status">正在加载本套真题…</p>
        <div class="row"><button type="button" class="btn-secondary" id="paper-retry" hidden>重新加载</button>
        <button type="button" class="btn-quiet" id="paper-sample">打开示例卷</button></div></section>`;
    const status = root.querySelector("#paper-load-status");
    const retry = root.querySelector("#paper-retry");
    root.querySelector("#paper-sample").onclick = () => openPaperCommand(
      window.VERBA_SAMPLE_PAPERS.find((entry) => entry.exam === paper.exam) || window.VERBA_SAMPLE_PAPERS[0]);
    root.querySelector("#paper-picker").onchange = (event) => openPaperCommand(paperByKey(event.target.value));
    const load = () => {
      retry.hidden = true;
      status.textContent = "正在加载本套真题…";
      return paperLibrary.loadPaper(key).then(() => { if (active()) renderPage(); }).catch(() => {
        if (!active()) return;
        status.textContent = "无法加载本套真题。联网打开后，这套题可供离线练习。";
        retry.hidden = false;
      });
    };
    retry.onclick = load;
    load();
  }

  function updateSyncBadge() {
    const sync = window.VerbaSync;
    const target = sync.cloudTarget(sync.cloudConfig(state.cloud));
    const pending = sync.hasUnsynced(state.cloud, target);
    const offline = !navigator.onLine;
    const failed = Boolean(target && state.cloud.autoSync && state.cloud.autoError === target);
    const text = offline ? "离线模式 · 本地可用" : failed ? "自动同步未完成" : pending ? "有未同步变更"
      : target ? (state.cloud.checkpoints?.[target] ? "云端同步完成" : "云端已配置") : "本地学习 · 未配置云端";
    for (const id of ["sync-badge", "mobile-sync-badge"]) {
      const badge = document.getElementById(id);
      if (badge.textContent !== text) badge.textContent = text;
      badge.classList.toggle("sync-pending", pending || failed);
    }
    document.getElementById("mobile-sync-badge").hidden = !pending && !offline && !failed;
    document.querySelector("#sidebar [data-quick-sync]").hidden = (!pending && !failed) || offline;
  }

  async function loadStarterVocab() {
    const STARTER_PHONES_VERSION = 1;
    if (state.starterVocabLoaded && Number(state.starterPhonesVersion || 0) >= STARTER_PHONES_VERSION) return false;
    try {
      const res = await fetch("./words.tsv");
      if (!res.ok) return false;
      const text = await res.text();
      const core = window.VerbaVocabCore;
      const rows = core.parseWordList(text).map((row) => core.normalizeWord(row)).filter(Boolean);
      if (!rows.length) return false;
      const cards = state.snapshot.vocabulary;
      let changed = false;
      if (!state.starterVocabLoaded && !cards.length) {
        changed = window.VerbaVocabPage.addWords(cards, rows) > 0;
      } else if (cards.length) {
        const index = new Map(rows.map((row) => [core.wordKey(row.term), row]));
        for (const card of cards) {
          const starter = index.get(core.wordKey(card.term));
          if (!starter) continue;
          for (const key of ["usphone", "ukphone"]) {
            if (!card[key] && starter[key]) {
              card[key] = starter[key];
              changed = true;
            }
          }
        }
      }
      state.starterVocabLoaded = true;
      state.starterPhonesVersion = STARTER_PHONES_VERSION;
      saveInMemoryOnFailure();
      return changed;
    } catch {
      // Ignore if offline without words.tsv
      return false;
    }
  }

  function paperByKey(key) {
    return allPapers().find((p) => p.paper_key === key) || window.VERBA_SAMPLE_PAPERS[0];
  }

  function allPapersForExam() {
    const papers = allPapers();
    const list = papers.filter((p) => p.exam === state.exam);
    return list.length ? list : papers;
  }

  function questionLookup() {
    const map = new Map();
    allPapers().forEach((paper) => {
      paper.questions.forEach((q) => map.set(q.uid, { ...q, paper_key: paper.paper_key, paper_title: paper.title }));
    });
    return map;
  }

  function statsSummary() {
    const now = Math.floor(Date.now() / 1000);
    const cards = state.snapshot.vocabulary || [];
    const dueCards = cards.filter((c) => Number(c.due || 0) <= now);
    const attempts = state.webRecords.attempts || [];
    const desktopSessions = (state.snapshot.study && state.snapshot.study.sessions) || [];
    const correct = attempts.filter((a) => Number(a.is_correct) === 1 || a.chosen === a.answer).length;
    const acc = attempts.length ? `${Math.round((correct / attempts.length) * 100)}%` : "—";
    return {
      cards: cards.length,
      due: dueCards.length,
      attempts: attempts.length,
      desktopSessions: desktopSessions.length,
      acc,
      notes: state.webRecords.notes.length,
    };
  }

  function renderToday(root) {
    const s = statsSummary();
    const papers = allPapersForExam();
    const scores = window.VerbaVocabStudy;
    const study = state.snapshot.vocab_study || scores.normalize({});
    const today = new Date();
    const goal = scores.setting(study, "daily_goal");
    const daily = scores.dailySummary(study, 1, today);
    const words = daily.words + daily.reviews;
    const goalCaption = daily.reviews ? "今日已练" : "今日已拼";
    const target = scores.setting(study, "exam_target");
    const examDate = scores.setting(study, "exam_date");
    const day = scores.localDay(today);
    const days = tools.countdown(examDate, day);
    const countdown = days === null ? "设置日期后显示倒计时" : days > 0 ? `距考试还有 ${days} 天`
      : days === 0 ? "今天考试" : `考试日期已过 ${-days} 天`;
    const questions = currentMistakes({ pending: true, kind: "wrong", query: "", paper: "" }).length;
    const errors = scores.errorWords(study, state.snapshot.vocabulary).filter((row) => !row.cleared).length;
    const dueTags = new Map();
    for (const card of window.VerbaVocabCore.reviewQueue(state.snapshot.vocabulary)) {
      for (const tag of card.tags || []) dueTags.set(tag, (dueTags.get(tag) || 0) + 1);
    }
    const topTags = [...dueTags].sort(([a, x], [b, y]) => y - x || a.localeCompare(b)).slice(0, 8);
    const practice = tools.completedPractice(state.webRecords.attempts, state.snapshot.study?.sessions || [],
      state.webRecords.compositions, allPapers(), day, scores.localDay);
    const done = tools.checklist({ words, goal, due: s.due, cards: s.cards, questions, errors, practice });
    const tasks = [
      ["词汇温故", `${s.due} 张到期 · ${goalCaption} ${words} / ${goal} 词`, "开始温故"],
      ["错题与错词", `${questions} 道待攻克错题 · ${errors} 个待攻克错词`, questions ? "重练错题" : errors ? "打开错词本" : "查看错题"],
      ["真题与写译", practice ? "今天已完成练习" : "完成一套真题或一篇写译", "进入案台"],
    ];
    root.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">今日日课</h1>
          <p class="page-sub">素笺研习 · 网页端与 Windows 桌面端通过 GitHub 私密仓库/Gist 无缝接力。</p>
        </div>
        <div class="row">
          <button class="btn-secondary" id="go-sync-top">云端同步</button>
          <button class="btn-primary" id="go-practice-top">进入研习案台</button>
        </div>
      </div>

      <section class="card sprint-card">
        <div><h2 class="card-title">考试倒计时</h2><p id="sprint-countdown" role="status">${countdown}</p></div>
        <div class="row sprint-fields">
          <label for="sprint-target">目标考试</label>
          <select id="sprint-target" class="select-control">
            ${Object.entries(tools.EXAMS).map(([id, title]) =>
              `<option value="${id}" ${target === id ? "selected" : ""}>${title}</option>`).join("")}
          </select>
          <label for="sprint-date">考试日期</label>
          ${window.VerbaDateField.markup("sprint-date", examDate, escapeHtml)}
        </div>
      </section>
      <section class="card sprint-card">
        <div class="row space-between">
          <h2 class="card-title">今日三步日课</h2>
          <button class="btn-quiet" type="button" data-today-analytics>查看备考准备度</button>
        </div>
        <ul class="sprint-list">
          ${tasks.map(([title, detail, action], i) => `<li class="row space-between" data-step="${i}" data-done="${done[i]}">
            <div><span class="sprint-check" role="img" aria-label="${done[i] ? "已完成" : "待完成"}">${done[i] ? "✓" : "○"}</span>
              <strong>${title}</strong><div class="muted">${detail}</div></div>
            <button class="btn-secondary" data-sprint-action="${i}">${action}</button></li>`).join("")}
        </ul>
        ${topTags.length ? `<div class="row" aria-label="按标签复习到期词卡">${topTags.map(([tag, count]) =>
          `<button class="btn-secondary" type="button" data-due-tag="${escapeHtml(tag)}">${escapeHtml(tag)} · ${count}</button>`).join("")}</div>` : ""}
      </section>
      <div class="card daily-goal-card">
        <label for="daily-goal-progress">${goalCaption} ${words} / ${goal} 词 · 连续 ${scores.studyStreak(study, today)} 天</label>
        <progress id="daily-goal-progress" max="${goal}" value="${Math.min(words, goal)}"></progress>
        <p id="today-focus">${focusSummary(study)}</p>
      </div>

      <div class="metrics-grid">
        <div class="metric-card"><div class="metric-value">${s.due}</div><div class="metric-label">待温故词卡</div></div>
        <div class="metric-card"><div class="metric-value">${s.cards}</div><div class="metric-label">词本总词量</div></div>
        <div class="metric-card"><div class="metric-value">${s.attempts}</div><div class="metric-label">累计作答题数</div></div>
        <div class="metric-card"><div class="metric-value">${s.acc}</div><div class="metric-label">正确率</div></div>
      </div>

      <div class="card">
        <h2 class="card-title">推荐研习篇目</h2>
        ${papers
          .map(
            (p) => `
          <div class="row space-between" style="padding:10px 0; border-bottom:1px solid var(--border);">
            <div>
              <strong>${escapeHtml(p.title)}</strong>
              <div class="muted">${p.count ?? p.questions.length + (p.tasks?.length || 0)} 道题</div>
            </div>
            <button class="btn-primary open-paper-btn" data-paper="${escapeHtml(p.paper_key)}">打开案台</button>
          </div>`
          )
          .join("")}
      </div>
    `;
    root.querySelector("#sprint-target").onchange = (event) => {
      skills.setSetting(state.snapshot.vocab_study ||= scores.normalize({}), "exam_target", event.target.value);
      saveState();
    };
    window.VerbaDateField.bind(root.querySelector("#sprint-date"), (value) => {
      skills.setSetting(state.snapshot.vocab_study ||= scores.normalize({}), "exam_date", value);
      saveState();
      const left = tools.countdown(value, scores.localDay());
      root.querySelector("#sprint-countdown").textContent = left === null ? "设置日期后显示倒计时" :
        left > 0 ? `距考试还有 ${left} 天` : left === 0 ? "今天考试" : `考试日期已过 ${-left} 天`;
    });
    const actions = [() => {
      if (s.due) { openReviewQueue({}); return; }
      vocabularyPage.library = false;
      vocabularyPage.practicePaper = "";
      skills.setSetting(state.snapshot.vocab_study ||= scores.normalize({}), "active_book", "");
      navigate("vocab");
      vocabularyPage.setMode("flash");
    }, () => {
      const rows = currentMistakes({ pending: true, kind: "wrong", query: "", paper: "" });
      if (rows.some((row) => row.options?.length && row.answer)) startRedo(rows);
      else if (questions) navigate("mistakes");
      else if (errors) { navigate("vocab"); vocabularyPage.openErrorBook(); }
      else navigate("mistakes");
    }, () => {
      const exam = scores.setting(state.snapshot.vocab_study || study, "exam_target");
      const paper = allPapers().find((row) => row.exam === (exam.startsWith("kaoyan") ? "kaoyan" : exam));
      if (paper) openPaperCommand(paper);
      else navigate("workbench");
    }];
    root.querySelectorAll("[data-sprint-action]").forEach((button) => { button.onclick = actions[Number(button.dataset.sprintAction)]; });
    root.querySelector("[data-today-analytics]").onclick = () => navigate("analytics");
    root.querySelectorAll("[data-due-tag]").forEach((button) => {
      button.onclick = () => openReviewQueue({ tag: button.dataset.dueTag });
    });
    document.getElementById("go-sync-top").onclick = () => navigate("sync");
    document.getElementById("go-practice-top").onclick = () => navigate("workbench");
    root.querySelectorAll(".open-paper-btn").forEach((btn) => {
      btn.onclick = () => openPaperCommand(paperByKey(btn.dataset.paper));
    });
  }

  function exportBackup() {
    const payload = window.VerbaSync.buildPayload(state.snapshot, state.webRecords, "");
    tools.download(JSON.stringify(payload, null, 2),
      "verba-folio-backup-" + skills.localDay() + ".json", "application/json");
    showToast("已导出本地学习档案");
  }

  function openReviewQueue(filters) {
    const letter = filters.letter;
    const rows = letter ? skills.errorWords(study(), state.snapshot.vocabulary).filter((card) =>
      !card.cleared && Object.entries(card.letter_mistakes || {}).some(([pair, count]) => pair[0]?.toUpperCase() === letter && count > 0))
      : window.VerbaVocabCore.reviewQueue(state.snapshot.vocabulary, filters);
    if (!rows.length) { showToast("这个范围没有可复习的词卡。"); return; }
    vocabularyPage.library = false;
    skills.setSetting(study(), "active_book", "");
    vocabularyPage.source = null;
    vocabularyPage.practicePaper = "";
    vocabularyPage.practiceTag = "";
    navigate("vocab");
    vocabularyPage.setMode(letter ? "spelling" : "quick-flash", rows.slice(0, window.VerbaVocabCore.CHAPTER_SIZE));
  }

  async function openPaperCommand(paper) {
    paperChosen = true;
    state.exam = paper.exam;
    document.getElementById("exam-select").value = paper.exam;
    workbenchPage.showObjectives();
    state.activePaperKey = paper.paper_key;
    navigate("workbench");
    if (!paper.online) return true;
    try {
      await paperLibrary.loadPaper(paper.paper_key);
      return state.page === "workbench" && state.activePaperKey === paper.paper_key;
    } catch {
      return false;
    }
  }

  async function loadPaperCatalog() {
    if (!loadingCatalog) return;
    const rows = await paperLibrary.loadIndex();
    loadingCatalog = false;
    if (!rows.length) {
      if (state.page === "workbench") renderPage();
      return;
    }
    if (!hadStoredState && !paperChosen) {
      state.activePaperKey = rows.find((row) => row.exam === state.exam)?.paper_key || state.activePaperKey;
      saveInMemoryOnFailure();
    }
    if (["today", "workbench", "mistakes", "analytics"].includes(state.page)) renderPage();

    const known = new Set([
      ...state.webRecords.attempts, ...state.webRecords.bookmarks, ...state.webRecords.highlights,
      ...(state.snapshot.study?.wrong_book || []),
    ].map((row) => row.paper_key).filter((key) => paperLibrary.get(key)?.online));
    if (known.size) {
      await Promise.allSettled([...known].map((key) => paperLibrary.loadPaper(key, true)));
      if (["today", "mistakes", "analytics"].includes(state.page)) renderPage();
    }
  }

  async function openPaperQuestion(key, uid) {
    const paper = allPapers().find((item) => item.paper_key === key);
    if (!paper) { showToast("此设备没有对应试卷。"); return; }
    if (await openPaperCommand(paper)) workbenchPage.navigateQuestion(uid);
  }

  function ambientSettings() {
    const data = state.snapshot.vocab_study || skills.normalize({});
    return [skills.setting(data, "ambient_sound"), skills.setting(data, "ambient_volume")];
  }

  function refreshAmbient() {
    const [sound, volume] = ambientSettings();
    if (ambient.playing !== "off" && ambient.playing !== sound) ambient.stop();
    if (ambient.volume !== volume) ambient.setVolume(volume);
    for (const button of document.querySelectorAll("[data-ambient]")) {
      button.classList.toggle("ambient-active", ambient.playing !== "off");
      button.title = ambient.playing === "off" ? "专注白噪音" : ambientPresets[ambient.playing];
      if (button.closest("#zen-toolbar")) button.textContent = ambient.playing === "off" ? "专注音" : button.title;
    }
    const dialog = document.getElementById("ambient-dialog");
    dialog.querySelector("#ambient-preset").value = sound;
    dialog.querySelector("#ambient-volume").value = volume;
    dialog.querySelector("#ambient-level").textContent = volume + "%";
    dialog.querySelector("#ambient-toggle").textContent = ambient.playing === "off" ? "开始播放" : "停止播放";
  }

  async function playAmbient(preset) {
    skills.setSetting(study(), "ambient_sound", preset);
    // Start the requested track directly in the activation handler.
    saveState();
    const played = await ambient.play(preset, ambientSettings()[1]);
    const status = document.getElementById("ambient-status");
    status.textContent = preset !== "off" && !played && ambient.playing === "off" ? "当前音频设备不可用。" : "";
    if (status.textContent && !document.getElementById("ambient-dialog").open) showToast(status.textContent);
    refreshAmbient();
  }

  function toggleAmbient() {
    if (ambient.playing !== "off") { ambient.stop(); refreshAmbient(); return; }
    const [sound] = ambientSettings();
    return playAmbient(sound === "off" ? "rain" : sound);
  }

  function focusSummary(data) {
    return `今日专注 ${skills.dailySummary(data, 1).focus_minutes} 分钟 · 近 14 天 ${skills.dailySummary(data, 14).focus_minutes} 分钟 · 近 30 天 ${skills.dailySummary(data, 30).focus_minutes} 分钟`;
  }

  function commandEntries() {
    const redoPending = () => {
      const rows = currentMistakes({ kind: "wrong", paper: "", query: "", pending: true });
      if (!rows.some((row) => row.options?.length)) navigate("mistakes");
      else startRedo(rows);
    };
    const columns = [...document.querySelectorAll(".nav-item")].map((item) => ({
      title: item.textContent.trim(), tags: item.dataset.page + (item.dataset.page === "assistant" ? " AI 助教" : ""),
      kind: "栏目", run: () => navigate(item.dataset.page),
    }));
    const action = (title, tags, run) => ({ title, tags, run, kind: "动作" });
    return [
      ...columns,
      action("番茄专注钟", "focus pomodoro 计时", () => focusControls.open()),
      action("切换沉浸书斋", "Zen 沉浸 专注", toggleZen),
      action("切换主题", "theme 暗色 浅色", cycleTheme),
      action("开始错题重练", "redo", redoPending),
      action("开关专注白噪音", "ambient white noise", toggleAmbient),
      action("专注白噪音音量", "ambient volume 调节", () => experience.openDialog(document.getElementById("ambient-dialog"), "#ambient-preset")),
      action("导出本地 JSON 备份", "backup export", exportBackup),
      ...Object.entries(ambientPresets).map(([preset, label]) =>
        action(preset === "off" ? "关闭专注白噪音" : label, "白噪音 " + preset, () => playAmbient(preset))),
      ...allPapers().map((paper) => ({
        title: paper.title, tags: paper.paper_key + " " + paper.exam + " 试卷", kind: "试卷", run: () => openPaperCommand(paper),
      })),
      ...[...questionLookup().values()].map((question) => ({
        title: `第 ${question.q_no} 题 · ${question.stem.slice(0, 90)}`,
        tags: `${question.paper_title} ${question.section_title || ""} ${question.uid}`,
        kind: "题目", run: () => openPaperQuestion(question.paper_key, question.uid),
      })),
      ...state.snapshot.vocabulary.map((card) => ({
        title: card.term, tags: card.meaning + " 生词", kind: "词条", run: () => {
          vocabularyPage.library = true;
          vocabularyPage.libraryQuery = card.term;
          vocabularyPage.libraryPage = 0;
          vocabularyPage.libraryPaper = "";
          vocabularyPage.libraryTag = "";
          navigate("vocab");
          document.querySelector("#vocab-library-search")?.focus({ preventScroll: true });
        },
      })),
    ];
  }

  function bindGlobalControls() {
    window.VerbaPalette.bind(commandEntries, tools.searchCommands, escapeHtml);

    const ambientDialog = document.getElementById("ambient-dialog");
    const preset = document.getElementById("ambient-preset");
    preset.innerHTML = Object.entries(ambientPresets).map(([id, name]) => `<option value="${id}">${name}</option>`).join("");
    for (const button of document.querySelectorAll("[data-ambient]")) button.onclick = () => {
      document.getElementById("ambient-status").textContent = "";
      experience.openDialog(ambientDialog, "#ambient-preset", button);
    };
    preset.onchange = () => playAmbient(preset.value);
    document.getElementById("ambient-toggle").onclick = toggleAmbient;
    document.getElementById("ambient-volume").oninput = (event) => {
      const volume = event.target.valueAsNumber;
      skills.setSetting(study(), "ambient_volume", volume);
      ambient.setVolume(volume);
      document.getElementById("ambient-level").textContent = volume + "%";
      scheduleSave();
    };
    ambientDialog.addEventListener("close", flushSave);
    refreshAmbient();
  }

  function init() {
    applyAppearance();
    bindGlobalControls();
    experience.bindUpdates();
    experience.bindPrint(() => { if (state.page === "workbench") workbenchPage.preparePrint(); }, workbenchPage.finishPrint);
    window.addEventListener("online", () => { updateSyncBadge(); syncController.schedule(); });
    document.addEventListener("visibilitychange", syncController.schedule);
    document.addEventListener("visibilitychange", () => { if (document.hidden) flushSave(); });
    window.addEventListener("pagehide", flushSave);
    const storageRetry = document.querySelector("[data-storage-retry]");
    if (storageRetry) storageRetry.onclick = () => {
      try { saveState(); showToast("学习记录已保存。"); } catch { /* The error remains visible. */ }
    };
    const storageExport = document.querySelector("[data-storage-export]");
    if (storageExport) storageExport.onclick = exportBackup;
    syncController.schedule();
    window.addEventListener("offline", updateSyncBadge);
    document.addEventListener("click", (event) => {
      if (event.target.closest("[data-zen-toggle]")) toggleZen();
    });
    document.addEventListener("change", (event) => {
      if (!event.target.matches("[data-reading-scale]")) return;
      mergeSavedProgress();
      skills.setSetting(study(), "reading_scale", event.target.value);
      saveState();
      applyAppearance();
    });
    focusControls = window.VerbaFocusTimer.bind({
      setting: (key) => skills.setting(study(), key),
      saveSettings: (values) => {
        for (const [key, value] of Object.entries(values)) skills.setSetting(study(), key, value);
        saveState();
      },
      record: (minutes) => {
        mergeSavedProgress();
        skills.record(study(), vocabularyPage.device, skills.PERSONAL_BOOK, null, false, "", { focus_minutes: minutes });
        try { saveState(); } catch (error) { showToast("专注记录暂存在当前页面：" + error.message); }
        if (state.page === "today" || state.page === "analytics") renderPage();
      },
      stopAmbient: () => { ambient.stop(); refreshAmbient(); },
      notify: showToast,
    });
    let currentDay = skills.localDay();
    const refreshDay = () => {
      const day = skills.localDay();
      if (day === currentDay) return;
      currentDay = day;
      if (state.page === "today") renderPage();
    };
    setInterval(refreshDay, 60_000);
    document.addEventListener("visibilitychange", refreshDay);
    window.addEventListener("storage", (event) => {
      if (event.key === STORAGE_KEY && mergeSavedProgress(event) && state.page === "today") renderPage();
    });
    appearance.bindTheme();
    document.querySelectorAll("[data-theme-toggle]").forEach((button) => { button.onclick = cycleTheme; });
    document.addEventListener("selectionchange", () => document.getElementById("page-root").scanSelection?.());
    document.addEventListener("pointerdown", (event) => {
      const collector = document.getElementById("workbench-collector");
      if (collector && !document.querySelector("dialog[open]") && !collector.contains(event.target)
          && !event.target.closest?.("[data-word-source], #grab-selection-btn")) {
        collector.hidden = true;
      }
    });
    updateSyncBadge();
    const examSelect = document.getElementById("exam-select");
    examSelect.value = state.exam;
    examSelect.onchange = () => setExam(examSelect.value);

    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.onclick = () => navigate(btn.dataset.page);
    });
    document.getElementById("menu-toggle").onclick = () => {
      setSidebar(!document.getElementById("sidebar").classList.contains("open"));
    };
    for (const button of document.querySelectorAll("[data-quick-sync]")) button.onclick = () => {
      navigate("sync");
      const sync = window.VerbaSync;
      if (navigator.onLine && sync.cloudTarget(sync.cloudConfig(state.cloud))) {
        document.getElementById("cloud-sync-btn").click();
      }
    };
    document.getElementById("open-guide-btn").onclick = () => openWelcomeGuide();
    document.getElementById("open-sync-help-btn").onclick = () => openSyncHelp("overview");
    const shortcuts = document.getElementById("shortcuts");
    document.getElementById("open-shortcuts-btn").onclick = () => {
      const sidebar = document.getElementById("sidebar");
      if (sidebar.classList.contains("open")) {
        setSidebar(false);
        document.getElementById("menu-toggle").focus({ preventScroll: true });
      }
      experience.openDialog(shortcuts, "button");
    };
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !event.isComposing && !event.defaultPrevented && !document.querySelector("dialog[open]")) {
        if (document.getElementById("sidebar").classList.contains("open")) {
          event.preventDefault();
          setSidebar(false);
          return;
        }
        const collector = document.getElementById("workbench-collector");
        if (collector && !collector.hidden) collector.hidden = true;
      }
      if ((event.ctrlKey || event.metaKey) && event.shiftKey && !event.altKey && event.code === "KeyZ"
          && !event.defaultPrevented && !event.isComposing && !document.querySelector("dialog[open]")
          && !event.target.closest?.("input, textarea, select, [contenteditable]")) {
        event.preventDefault();
        if (!event.repeat) toggleZen();
        return;
      }
      if (event.key !== "?" || event.defaultPrevented || event.repeat || event.isComposing ||
          event.ctrlKey || event.altKey || event.metaKey || document.querySelector("dialog[open]") ||
          event.target.closest?.("input, textarea, select, [contenteditable]") || event.target.isContentEditable) return;
      event.preventDefault();
      experience.openDialog(shortcuts, "button");
    });

    loadStarterVocab().then((added) => {
      if (added && state.page === "today") renderPage();
      if (added && state.page === "vocab") vocabularyPage.refreshPersonal();
    });
    const requestedPage = requestedRoute(window.location);
    navigate(state.page);
    loadPaperCatalog();
    if (window.VerbaGuide) {
      if (!hadStoredState && !requestedPage) {
        openWelcomeGuide();
      } else if (!hadStoredState && requestedPage) {
        state.onboardingVersion = window.VerbaGuide.GUIDE_VERSION;
        saveInMemoryOnFailure();
      } else if (Number(state.onboardingVersion || 0) < window.VerbaGuide.GUIDE_VERSION) {
        state.onboardingVersion = window.VerbaGuide.GUIDE_VERSION;
        saveInMemoryOnFailure();
      }
    }
  }

  init();
})();
