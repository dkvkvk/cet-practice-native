// Verba Folio Web Edition SPA
(function () {
  const STORAGE_KEY = "verba_folio_web_state_v1";
  const tools = window.VerbaStudyTools;
  const assistant = window.VerbaAssistant;
  const skills = window.VerbaVocabStudy;
  const ambient = new window.VerbaAmbientAudio.AmbientAudio();
  const ambientPresets = window.VerbaAmbientAudio.PRESETS;
  const collectorSpeech = new window.VerbaPronunciation((message) => showToast(message));
  const study = () => state.snapshot.vocab_study ||= skills.normalize({});
  const themeQuery = window.matchMedia("(prefers-color-scheme: dark)");
  const themeNames = { system: "跟随系统", light: "浅色", dark: "墨砚暗色" };

  const FONT_ROLES = {
    ui: {
      ibm: ['"IBM Plex Sans","Microsoft YaHei UI","PingFang SC",sans-serif', "IBM Plex Sans + 微软雅黑"],
      inter: ['"Inter","Microsoft YaHei UI","PingFang SC",sans-serif', "Inter + 微软雅黑"],
      system: ['"Segoe UI","Microsoft YaHei UI","PingFang SC",sans-serif', "系统默认无衬线"],
    },
    display: {
      newsreader: ['"Newsreader","Noto Serif SC","Microsoft YaHei UI",serif', "Newsreader + 思源宋体"],
      inter: ['"Inter","Microsoft YaHei UI","PingFang SC",sans-serif', "Inter + 微软雅黑"],
      lora: ['"Lora","Noto Serif SC",serif', "Lora + 思源宋体"],
    },
    reading: {
      newsreader: ['"Newsreader","Noto Serif SC","Microsoft YaHei UI",serif', "Newsreader 期刊衬线"],
      literata: ['"Literata","Noto Serif SC",serif', "Literata 电子书衬线"],
      source_serif: ['"Source Serif 4","Noto Serif SC",serif', "Source Serif 4 人文衬线"],
    },
    mono: {
      ibm_mono: ['"IBM Plex Mono","Consolas",monospace', "IBM Plex Mono"],
      jetbrains: ['"JetBrains Mono","Consolas",monospace', "JetBrains Mono"],
    },
  };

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
  let lastSavedState = null;
  let state = loadState();
  const syncSignature = () => {
    const { vocab_study, ...snapshot } = state.snapshot;
    return JSON.stringify([snapshot, state.webRecords,
      vocab_study && Object.values(vocab_study).some((part) => Object.keys(part).length) ? vocab_study : null]);
  };
  let savedStudy = syncSignature();
  const experience = window.VerbaExperience;
  let spellingDays = 14;
  let goalDays = 14;
  let mock = null;
  let mockTimer = null;
  let redo = null;
  const mistakeFilters = { kind: "all", paper: "", query: "", pending: true };
  let assistantRequest = null;
  let pendingAssistant = null;
  let workshopOpen = false;
  let workshopTask = "";
  let workshopTimer = null;
  const workshopClocks = new Map();
  let listeningPanel = null;
  const vocabularyPage = new window.VerbaVocabPage.VocabularyPage({
    snapshot: () => state.snapshot,
    escape: escapeHtml,
    save: saveState,
    mergeSavedProgress,
    toast: showToast,
    paperKnown: (key) => allPapers().some((paper) => paper.paper_key === key),
    openPaper: (key, uid) => {
      state.activePaperKey = key;
      navigate("workbench");
      const question = Array.from(document.querySelectorAll(".question-box")).find((card) => card.dataset.uid === uid);
      if (question) question.scrollIntoView({ block: "start" });
    },
    ask: (card, source = window.VerbaSync.wordContexts(card.contexts)[0]) =>
      openAssistant("vocabulary", source?.paper_key, assistant.wordPrompt(card, source), { title: source?.title }),
  });

  function loadState() {
    const base = defaultState();
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return base;
      lastSavedState = raw;
      hadStoredState = true;
      const parsed = JSON.parse(raw);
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

  function mergeSavedProgress() {
    let stored;
    try { stored = localStorage.getItem(STORAGE_KEY); } catch { return; }
    if (stored && stored !== lastSavedState) {
      try {
        const outside = JSON.parse(stored);
        const progress = outside.snapshot?.vocab_study;
        if (progress) state.snapshot.vocab_study = window.VerbaVocabStudy.merge(state.snapshot.vocab_study, progress);
        const records = window.VerbaSync.normalizeWebRecords(outside.webRecords);
        state.webRecords.compositions = window.VerbaSync.mergeCompositions(state.webRecords.compositions, records.compositions);
        state.webRecords.highlights = window.VerbaSync.mergeHighlights(state.webRecords.highlights, records.highlights);
      } catch { /* The current state remains available if external storage is unreadable. */ }
    }
  }

  function saveState() {
    mergeSavedProgress();
    const signature = syncSignature();
    const previousRevision = state.cloud.revision;
    window.VerbaSync.trackChanges(state.cloud, savedStudy, signature);
    const serialized = JSON.stringify(state);
    try { localStorage.setItem(STORAGE_KEY, serialized); }
    catch (error) { state.cloud.revision = previousRevision; throw error; }
    savedStudy = signature;
    lastSavedState = serialized;
    updateSyncBadge();
    refreshAmbient();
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


  function applyAppearance() {
    const root = document.documentElement;
    const mode = themeMode();
    const scale = readingScale();
    root.dataset.readingScale = scale;
    document.querySelectorAll("[data-reading-scale]").forEach((control) => { control.value = scale; });
    root.dataset.preset = state.preset || "oxford";
    root.dataset.theme = mode === "system" ? (themeQuery.matches ? "dark" : "light") : mode;
    document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
      button.textContent = button.closest(".mobile-bar") ? "◐" : themeNames[mode];
      button.setAttribute("aria-label", "切换主题 · " + themeNames[mode]);
    });
    ["ui", "display", "reading", "mono"].forEach((role) => {
      const key = state.fonts[role];
      if (key && FONT_ROLES[role][key]) {
        root.style.setProperty(`--font-${role}`, FONT_ROLES[role][key][0]);
      } else {
        root.style.removeProperty(`--font-${role}`);
      }
    });
  }

  function vocabStudy() {
    return state.snapshot.vocab_study ||= window.VerbaVocabStudy.normalize({});
  }

  function themeMode() {
    return skills.setting(state.snapshot.vocab_study || { settings: {} }, "theme_mode");
  }

  function setTheme(mode) {
    mergeSavedProgress();
    window.VerbaVocabStudy.setSetting(vocabStudy(), "theme_mode", mode);
    state.dark = false;
    saveState();
    applyAppearance();
  }

  function readingScale() {
    return skills.setting(state.snapshot.vocab_study || { settings: {} }, "reading_scale");
  }

  function applyZen() {
    const active = Boolean(state.zen && ["workbench", "vocab"].includes(state.page));
    document.documentElement.toggleAttribute("data-zen", active);
    document.getElementById("zen-toolbar").hidden = !active;
    document.querySelectorAll("#page-root [data-zen-toggle]").forEach((control) => {
      control.setAttribute("aria-pressed", String(active));
      control.textContent = active ? "退出沉浸" : "沉浸书斋";
    });
  }

  function toggleZen() {
    if (!["workbench", "vocab"].includes(state.page)) navigate("vocab");
    state.zen = !state.zen;
    saveState();
    const focusWasExit = document.getElementById("zen-toolbar").contains(document.activeElement);
    applyZen();
    if (state.zen) document.querySelector("#zen-toolbar [data-zen-toggle]").focus({ preventScroll: true });
    else if (focusWasExit) document.querySelector("#page-root [data-zen-toggle]")?.focus({ preventScroll: true });
  }

  function allPapers() {
    return [...window.VERBA_SAMPLE_PAPERS, ...state.customPapers];
  }

  function updateSyncBadge() {
    const sync = window.VerbaSync;
    const target = sync.cloudTarget(sync.cloudConfig(state.cloud));
    const pending = sync.hasUnsynced(state.cloud, target);
    const offline = !navigator.onLine;
    const text = offline ? "离线模式 · 本地可用" : pending ? "有未同步变更"
      : target ? (state.cloud.checkpoints?.[target] ? "云端同步完成" : "云端已配置") : "本地学习 · 未配置云端";
    for (const id of ["sync-badge", "mobile-sync-badge"]) {
      const badge = document.getElementById(id);
      if (badge.textContent !== text) badge.textContent = text;
      badge.classList.toggle("sync-pending", pending);
    }
    document.getElementById("mobile-sync-badge").hidden = !pending && !offline;
    document.querySelector("#sidebar [data-quick-sync]").hidden = !pending || offline;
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
      saveState();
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

  function navigate(page) {
    if (state.page === "vocab" && page !== "vocab") vocabularyPage.leave();
    if (state.page === "workbench" && page !== "workbench") { pauseMock(); collectorSpeech.stop(); }
    state.page = page;
    saveState();
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.page === page);
    });
    document.getElementById("sidebar").classList.remove("open");
    renderPage();
  }

  function setExam(exam) {
    state.exam = exam;
    const examSelect = document.getElementById("exam-select");
    if (examSelect && examSelect.value !== exam) examSelect.value = exam;
    const candidate = allPapersForExam()[0];
    if (candidate) state.activePaperKey = candidate.paper_key;
    saveState();
    renderPage();
  }

  function guideContext() {
    return {
      getExam: () => state.exam,
      setExam,
      navigate,
      markSeen: () => {
        if (window.VerbaGuide) {
          state.onboardingVersion = window.VerbaGuide.GUIDE_VERSION;
          saveState();
        }
      },
    };
  }

  function openWelcomeGuide() {
    if (window.VerbaGuide) window.VerbaGuide.openWelcomeGuide(guideContext());
  }

  function openSyncHelp(topic = "overview") {
    if (window.VerbaGuide) window.VerbaGuide.openSyncHelp(guideContext(), topic);
  }

  function renderPage() {
    clearInterval(workshopTimer);
    const root = document.getElementById("page-root");
    root.onpointerup = root.ondblclick = root.onkeydown = root.scanSelection = null;
    if (state.page !== "workbench" && listeningPanel) listeningPanel.pause();
    const renderers = {
      today: renderToday,
      vocab: renderVocab,
      workbench: renderWorkbench,
      mistakes: renderMistakes,
      analytics: renderAnalytics,
      assistant: renderAssistant,
      sync: (page) => window.VerbaSyncPage.render(page,
        { state, openSyncHelp, saveState, showToast, applyAppearance, exportBackup }),
      settings: renderSettings,
    };
    (renderers[state.page] || renderToday)(root);
    applyZen();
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
          <input id="sprint-date" class="input-control" type="date" min="0001-01-01" max="9999-12-31" value="${escapeHtml(examDate)}">
        </div>
      </section>
      <section class="card sprint-card">
        <h2 class="card-title">今日三步日课</h2>
        <ul class="sprint-list">
          ${tasks.map(([title, detail, action], i) => `<li class="row space-between" data-step="${i}" data-done="${done[i]}">
            <div><span class="sprint-check" role="img" aria-label="${done[i] ? "已完成" : "待完成"}">${done[i] ? "✓" : "○"}</span>
              <strong>${title}</strong><div class="muted">${detail}</div></div>
            <button class="btn-secondary" data-sprint-action="${i}">${action}</button></li>`).join("")}
        </ul>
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
              <div class="muted">${p.questions.length} 道精读题 · 可随时向 AI 研习助教按卷追问</div>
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
    root.querySelector("#sprint-date").onchange = (event) => {
      if (!event.target.validity.valid) return;
      skills.setSetting(state.snapshot.vocab_study ||= scores.normalize({}), "exam_date", event.target.value);
      saveState();
      const left = tools.countdown(event.target.value, scores.localDay());
      root.querySelector("#sprint-countdown").textContent = left === null ? "设置日期后显示倒计时" :
        left > 0 ? `距考试还有 ${left} 天` : left === 0 ? "今天考试" : `考试日期已过 ${-left} 天`;
    };
    const actions = [() => {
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
    document.getElementById("go-sync-top").onclick = () => navigate("sync");
    document.getElementById("go-practice-top").onclick = () => navigate("workbench");
    root.querySelectorAll(".open-paper-btn").forEach((btn) => {
      btn.onclick = () => {
        state.activePaperKey = btn.dataset.paper;
        navigate("workbench");
      };
    });
  }

  function renderVocab(root) {
    vocabularyPage.render(root);
  }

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
      listeningPanel = paper.listening_file || paper.audio_url ? window.VerbaListening.createListeningPanel(paper, escapeHtml) : null;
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
    input.onchange = async () => {
      const file = input.files[0];
      input.value = "";
      if (!file) return;
      try {
        if (file.size > 4 * 1024 * 1024) throw new Error("试卷文件超过 4 MiB。");
        let raw;
        try { raw = JSON.parse((await file.text()).replace(/^\uFEFF/, "")); }
        catch { throw new Error("文件不是有效的 JSON。"); }
        const imported = tools.normalizePaper(raw);
        if (state.customPapers.some((entry) => entry.id === imported.id)) throw new Error("id：本机已有此试卷。");
        const prior = state.activePaperKey;
        state.customPapers.push(imported);
        state.activePaperKey = imported.paper_key;
        try { saveState(); } catch (error) {
          state.customPapers.pop();
          state.activePaperKey = prior;
          throw error;
        }
        if (state.page === "workbench") renderPage();
        showToast("已导入试卷 · " + (imported.questions.length + (imported.tasks?.length || 0)) + " 道题");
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
    root.innerHTML = `
      <div class="page-header"><h1 class="page-title">错题拾遗</h1></div>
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
    const result = root.querySelector("#mistake-results");
    const redraw = () => {
      const rows = currentMistakes();
      root.querySelector("#mistake-redo").disabled = !rows.some((row) => row.wrong && row.options?.length);
      root.querySelector("#mistake-export").disabled = !rows.length;
      result.innerHTML = rows.length ? rows.map((row, index) => `
        <article class="card">
          <div class="row space-between"><strong>${escapeHtml(row.paper_title || row.uid)}
            ${row.q_no ? " · 第 " + row.q_no + " 题" : ""}</strong>
            <span class="muted">${row.wrong ? (row.resolved ? "已掌握" : "待攻克") : "收藏"}</span></div>
          <p>${escapeHtml(row.stem)}</p>
          ${row.explanation ? `<div class="explain-box">${escapeHtml(row.explanation)}</div>` : ""}
          ${row.options?.length ? questionAiButtons(escapeHtml(row.uid)) : ""}
          ${row.wrong ? `<button class="btn-quiet" data-mistake-index="${index}">${row.resolved ? "恢复" : "标记为已掌握"}</button>` : ""}
        </article>`).join("") : '<p class="card muted">暂无符合筛选的记录。</p>';
      bindQuestionAI(result, rows);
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
      const input = root.querySelector("#mistake-" + key);
      if (key === "pending") input.checked = mistakeFilters[key];
      else input.value = mistakeFilters[key];
      input[key === "query" ? "oninput" : "onchange"] = () => {
        mistakeFilters[key] = key === "pending" ? input.checked : input.value;
        redraw();
      };
    }
    root.querySelector("#mistake-redo").onclick = () => startRedo(currentMistakes().filter((row) => row.wrong));
    root.querySelector("#mistake-export").onclick = () => tools.download(tools.mistakeExport(currentMistakes()
      .map((row) => ({ ...row, q_no: row.q_no || "—", paper_key: row.paper_key || row.uid }))), "错题整理稿.md");
    redraw();
  }

  function renderAnalytics(root) {
    const s = statsSummary();
    const reviewedCards = (state.snapshot.vocabulary || []).filter((c) => Number(c.reviewed_at || 0) > 0).length;
    const skills = window.VerbaVocabStudy;
    const study = state.snapshot.vocab_study || skills.normalize({});
    const spelling = skills.dailySummary(study, spellingDays);
    const activity = skills.spellingDays(study, spellingDays);
    const goals = skills.goalCalendar(study, goalDays);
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
        <div class="metric-card"><div class="metric-value">${s.attempts}</div><div class="metric-label">网页样卷作答</div></div>
        <div class="metric-card"><div class="metric-value">${s.acc}</div><div class="metric-label">网页样卷正确率</div></div>
        <div class="metric-card"><div class="metric-value">${reviewedCards}</div><div class="metric-label">已温故词卡</div></div>
        <div class="metric-card"><div class="metric-value">${s.desktopSessions}</div><div class="metric-label">同步到的桌面练习</div></div>
      </div>
      <section class="card" aria-labelledby="analytics-focus">
        <h2 class="card-title" id="analytics-focus">专注时长</h2><p>${focusSummary(study)}</p>
      </section>
      <section class="card" aria-labelledby="readiness-title">
        <h2 class="card-title" id="readiness-title">备考准备度总览</h2>
        <dl class="readiness-grid">
          ${[[rateLabel(mastered), "词库掌握率"], [rateLabel(resolved), "错题清零率"],
            [rateLabel(accuracy), "近 30 天正确率"], [essays, "写译沉淀篇数"]].map(([value, title]) =>
              `<div><dt>${title}</dt><dd>${value}</dd></div>`).join("")}
        </dl>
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
          `<li><strong>${letter}</strong> <span>${count} 次</span></li>`).join("")}</ol>` : '<p class="muted">暂无错按字母。</p>'}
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

  function questionAiButtons(uid) {
    return `<button class="btn-quiet" data-ai-question="${uid}" data-ai-mode="options">AI 析错</button>
      <button class="btn-quiet" data-ai-question="${uid}" data-ai-mode="sentence">拆长难句</button>`;
  }

  function bindQuestionAI(root, questions, source, chosen) {
    const byUid = new Map(questions.map((question) => [question.uid, question]));
    let selected = "";
    root.querySelectorAll("[data-ai-question]").forEach((button) => {
      button.onpointerdown = () => {
        const selection = window.getSelection();
        selected = root.contains(selection?.anchorNode) && root.contains(selection?.focusNode)
          ? selection.toString().trim().slice(0, 1500) : "";
      };
      button.onclick = (event) => {
        const question = byUid.get(button.dataset.aiQuestion);
        const paper = source || allPapers().find((entry) => entry.paper_key === question.paper_key);
        if (!paper) return;
        const previous = state.webRecords.attempts.reduce((latest, row) =>
          row.uid === question.uid && (!latest || row.submitted_at >= latest.submitted_at) ? row : latest, null);
        const passage = paper.passage || paper.transcript || "";
        const index = selected ? passage.indexOf(selected) : -1;
        const sentence = event.detail && index >= 0 ? tools.selectionSentence(passage, index, index + selected.length)
          : event.detail && selected ? selected : "";
        const mode = button.dataset.aiMode;
        openAssistant(mode, paper.paper_key, assistant.questionPrompt(mode, paper, question, chosen ?? previous?.chosen, sentence));
      };
    });
  }

  function openAssistant(mode, key, prompt, options = {}) {
    if (assistantRequest) { showToast("请先停止或完成当前生成。"); return; }
    state.ai.mode = mode;
    state.ai.activeThread = key || "general";
    if (options.title && key) {
      state.ai.threadTitles ||= {};
      state.ai.threadTitles[key] = options.title;
    }
    pendingAssistant = { prompt, ...options };
    navigate("assistant");
    if (options.auto && state.ai.apiKey) document.getElementById("send-ai-btn").click();
    else document.getElementById("ai-prompt-input").focus({ preventScroll: true });
  }

  function renderAssistant(root) {
    const config = state.ai;
    const key = config.activeThread;
    const paper = allPapers().find((entry) => entry.paper_key === key);
    const titles = new Map([["general", "通用对话"], ...allPapers().map((entry) => [entry.paper_key, entry.title])]);
    for (const id of [key, ...Object.keys(config.threads)]) {
      if (!titles.has(id)) titles.set(id, Object.hasOwn(config.threadTitles || {}, id) ? config.threadTitles[id] : id);
    }
    const messages = Object.hasOwn(config.threads, key) ? config.threads[key] : [];
    const running = assistantRequest;
    const pending = pendingAssistant;
    const markup = (message) => message.role === "user" ? escapeHtml(message.content) : assistant.renderMarkdown(message.content);
    root.innerHTML = `
      <div class="page-header">
        <h1 class="page-title">AI 研习助教</h1>
        <div class="row">
          <button id="ai-workshop-back" class="btn-quiet" ${pending?.backToWorkshop ? "" : "hidden"}>返回写作 / 翻译</button>
          <button id="export-thread-btn" class="btn-secondary" ${messages.length ? "" : "disabled"}>导出对话</button>
          <button id="clear-thread-btn" class="btn-quiet" ${running || !messages.length ? "disabled" : ""}>清空当前会话</button>
        </div>
      </div>
      <div class="ai-layout">
        <section class="card assistant-settings">
          <label for="ai-thread">会话</label>
          <select id="ai-thread" class="select-control" ${running ? "disabled" : ""}>
            ${[...titles].map(([id, title]) => `<option value="${escapeHtml(id)}"${id === key ? " selected" : ""}>${escapeHtml(title)}</option>`).join("")}
          </select>
          <label for="ai-mode-select">专项任务</label>
          <select id="ai-mode-select" class="select-control" ${running ? "disabled" : ""}>
            ${Object.entries(assistant.MODES).map(([id, [title]]) =>
              `<option value="${id}"${id === config.mode ? " selected" : ""}>${title}</option>`).join("")}
          </select>
          <details ${config.apiKey ? "" : "open"}>
            <summary>模型接口</summary>
            <div class="assistant-settings">
              <label for="ai-base-url">接口地址</label>
              <input id="ai-base-url" class="input-control" value="${escapeHtml(config.baseUrl)}" />
              <label for="ai-model">模型名</label>
              <input id="ai-model" class="input-control" value="${escapeHtml(config.model)}" />
              <label for="ai-api-key">API Key</label>
              <input id="ai-api-key" aria-label="API Key" type="password" class="input-control" autocomplete="off" />
              <button id="save-ai-cfg" class="btn-secondary" type="button">保存模型配置</button>
            </div>
          </details>
        </section>
        <section class="assistant-conversation">
          <div id="chat-log" class="chat-log" aria-label="当前对话" tabindex="0">
            ${messages.map((message) => `<div class="chat-msg ${message.role === "user" ? "user" : "assistant markdown"}">${markup(message)}</div>`).join("")}
            ${running?.key === key ? `<div id="ai-live-reply" class="chat-msg assistant markdown">${assistant.renderMarkdown(running.text)}</div>` : ""}
          </div>
          <form class="card" id="ai-form">
            <textarea id="ai-prompt-input" aria-label="提问内容" class="textarea-control" placeholder="输入问题、长难句或作文片段…">${escapeHtml(pending?.prompt || "")}</textarea>
            <div class="row space-between assistant-controls">
              <span id="ai-status" role="status">${running ? "正在生成…" : ""}</span>
              <button id="stop-ai-btn" class="btn-secondary" type="button" ${running ? "" : "hidden"}>停止生成</button>
              <button id="send-ai-btn" class="btn-primary" ${running ? "disabled" : ""}>发送提问</button>
            </div>
          </form>
        </section>
      </div>`;
    const find = (id) => root.querySelector("#" + id);
    const input = find("ai-prompt-input");
    find("ai-api-key").value = config.apiKey;
    const log = find("chat-log");
    input.readOnly = Boolean(running);
    log.scrollTop = log.scrollHeight;
    find("ai-workshop-back").onclick = () => navigate("workbench");
    find("ai-thread").onchange = (event) => {
      pendingAssistant = null;
      config.activeThread = event.target.value;
      saveState();
      renderPage();
    };
    find("ai-mode-select").onchange = (event) => {
      config.mode = event.target.value;
      saveState();
    };
    const updateConfig = () => {
      config.baseUrl = find("ai-base-url").value.trim() || config.baseUrl;
      config.model = find("ai-model").value.trim() || config.model;
      config.apiKey = find("ai-api-key").value.trim();
    };
    find("save-ai-cfg").onclick = () => {
      updateConfig();
      saveState();
      showToast("AI 模型配置已保存");
    };
    find("clear-thread-btn").onclick = () => {
      if (assistantRequest || !window.confirm("清空当前会话的本机记录？")) return;
      config.threads = { ...config.threads, [key]: [] };
      saveState();
      renderPage();
    };
    find("export-thread-btn").onclick = () => tools.download(assistant.threadExport(titles.get(key), messages), "verba-assistant.md");
    find("stop-ai-btn").onclick = () => assistantRequest?.controller.abort();
    find("ai-form").onsubmit = async (event) => {
      event.preventDefault();
      const prompt = input.value.trim();
      if (!prompt || assistantRequest) return;
      updateConfig();
      if (!config.apiKey) {
        showToast("请先填写模型接口的 API Key。");
        find("ai-api-key").focus();
        return;
      }
      const mode = config.mode;
      const context = pendingAssistant;
      pendingAssistant = context?.backToWorkshop ? { backToWorkshop: true } : null;
      const user = { role: "user", content: prompt };
      const history = [...messages, user];
      const saveThread = (entries) => { config.threads = { ...config.threads, [key]: entries.slice(-100) }; };
      saveThread(history);
      const run = { key, text: "", controller: new AbortController() };
      assistantRequest = run;
      saveState();
      renderPage();
      let frame = 0;
      const draw = () => {
        const bubble = document.getElementById("ai-live-reply");
        const chat = document.getElementById("chat-log");
        if (!bubble || !chat) return;
        const follows = chat.scrollHeight - chat.clientHeight - chat.scrollTop < 42;
        bubble.innerHTML = assistant.renderMarkdown(run.text);
        if (follows) chat.scrollTop = chat.scrollHeight;
      };
      try {
        const currentExam = paper?.exam || state.exam;
        await assistant.complete(config, [{ role: "system", content: assistant.systemPrompt(mode, currentExam) },
          ...(context?.feedback && mode === "composition" ? [user] : history.slice(-12))], run.controller.signal, (delta) => {
          run.text += delta;
          if (!frame) frame = requestAnimationFrame(() => { frame = 0; draw(); });
        });
        if (context?.feedback && mode === "composition") context.feedback(run.text);
        saveThread([...history, { role: "assistant", content: run.text }]);
      } catch (error) {
        const status = run.controller.signal.aborted ? "已停止生成" : "请求失败：" + error.message;
        if (run.text) saveThread([...history, { role: "assistant", content: run.text + "\n\n〔" + status + "〕" }]);
        else saveThread(messages);
        if (config.activeThread === key) pendingAssistant = { ...context, prompt };
        showToast(status);
      } finally {
        cancelAnimationFrame(frame);
        assistantRequest = null;
        saveState();
        if (state.page === "assistant") {
          const chat = document.getElementById("chat-log");
          const keep = chat && chat.scrollHeight - chat.clientHeight - chat.scrollTop >= 42 ? chat.scrollTop : null;
          renderPage();
          if (keep !== null) document.getElementById("chat-log").scrollTop = keep;

        }
      }
    };
    input.onkeydown = (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        find("ai-form").requestSubmit();
      }
    };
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

  function renderSettings(root) {
    root.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">书斋设置</h1>
          <p class="page-sub">定制视觉预设与 4 类开源字体搭配，与桌面版一致。</p>
        </div>
      </div>

      <div class="card">
        <h2 class="card-title">外观与配色预设</h2>
        <div class="form-grid">
          <label for="set-preset">视觉预设</label>
          <select id="set-preset" class="select-control">
            <option value="oxford" ${state.preset === "oxford" ? "selected" : ""}>牛津研习 · 纸感靛蓝（方案 A）</option>
            <option value="modern" ${state.preset === "modern" ? "selected" : ""}>晨曦极简 · 矢车菊蓝（方案 B）</option>
            <option value="notebook" ${state.preset === "notebook" ? "selected" : ""}>青黛手账 · 鼠尾草绿（方案 C）</option>
          </select>

          <label for="settings-reading-scale">阅读字号</label>
          ${experience.readingPicker(readingScale(), "settings-reading-scale")}

          <label for="set-dark">明暗模式</label>
          <select id="set-dark" class="select-control">
            ${Object.entries(themeNames).map(([key, name]) => `<option value="${key}" ${themeMode() === key ? "selected" : ""}>${name}</option>`).join("")}
          </select>
        </div>
      </div>

      <div class="card">
        <div class="row space-between">
          <h2 class="card-title" style="margin:0;">自定义字体搭配</h2>
          <button id="reset-fonts-btn" class="btn-quiet">恢复跟随预设</button>
        </div>
        <div class="form-grid" style="margin-top:12px;">
          ${[
            ["ui", "界面与选项字体"],
            ["display", "页面标题与大字头"],
            ["reading", "真题阅读与译文"],
            ["mono", "计时数字与代码"],
          ]
            .map(
              ([role, labelText]) => `
            <label for="font-${role}">${labelText}</label>
            <select id="font-${role}" class="select-control font-picker" data-role="${role}">
              <option value="">跟随当前预设</option>
              ${Object.entries(FONT_ROLES[role])
                .map(
                  ([k, [, title]]) =>
                    `<option value="${k}" ${state.fonts[role] === k ? "selected" : ""}>${title}</option>`
                )
                .join("")}
            </select>`
            )
            .join("")}
        </div>
        <div class="preview-box">
          <div style="font-family:var(--font-display); font-size:20px; font-weight:700; color:var(--accent);">素笺研习 · Verba Folio</div>
          <div style="font-family:var(--font-reading); font-size:15.5px; margin:6px 0;">The pursuit of clarity begins with attentive reading. 拾词温故，慎思笃行。</div>
          <div class="mono muted">00:45 / 25:00 · 正确率 92.5% · 第 47 题</div>
        </div>
      </div>

      <div class="card">
        <h2 class="card-title">帮助与关于</h2>
        <p class="muted" style="margin-top:0;">随时重新查看首次引导，或了解如何通过 GitHub / JSON 与 Windows 桌面版互通记录。</p>
        <div class="row">
          <button id="settings-open-guide" class="btn-secondary" type="button">使用指引</button>
          <button id="settings-open-sync-help" class="btn-secondary" type="button">数据互传帮助</button>
          <button id="settings-go-sync" class="btn-quiet" type="button">前往云端互通 →</button>
        </div>
      </div>
    `;

    document.getElementById("settings-open-guide").onclick = () => openWelcomeGuide();
    document.getElementById("settings-open-sync-help").onclick = () => openSyncHelp("overview");
    document.getElementById("settings-go-sync").onclick = () => navigate("sync");

    document.getElementById("set-preset").onchange = (e) => {
      state.preset = e.target.value;
      saveState();
      applyAppearance();
    };
    document.getElementById("set-dark").onchange = (e) => setTheme(e.target.value);
    root.querySelectorAll(".font-picker").forEach((sel) => {
      sel.onchange = () => {
        state.fonts[sel.dataset.role] = sel.value;
        saveState();
        applyAppearance();
      };
    });
    document.getElementById("reset-fonts-btn").onclick = () => {
      state.fonts = { ui: "", display: "", reading: "", mono: "" };
      saveState();
      applyAppearance();
      renderPage();
    };
  }

  function exportBackup() {
    const payload = window.VerbaSync.buildPayload(state.snapshot, state.webRecords, "");
    tools.download(JSON.stringify(payload, null, 2),
      "verba-folio-backup-" + skills.localDay() + ".json", "application/json");
    showToast("已导出本地学习档案");
  }

  function cycleTheme() {
    const modes = ["system", "light", "dark"];
    setTheme(modes[(modes.indexOf(themeMode()) + 1) % modes.length]);
    const select = document.getElementById("set-dark");
    if (select) select.value = themeMode();
  }

  function openPaperCommand(paper) {
    state.exam = paper.exam;
    document.getElementById("exam-select").value = paper.exam;
    workshopOpen = false;
    state.activePaperKey = paper.paper_key;
    navigate("workbench");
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
      ...state.snapshot.vocabulary.map((card) => ({
        title: card.term, tags: card.meaning + " 生词", kind: "词条", run: () => {
          vocabularyPage.library = true;
          vocabularyPage.libraryQuery = card.term;
          vocabularyPage.libraryPage = 0;
          vocabularyPage.libraryPaper = "";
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
      saveState();
    };
    refreshAmbient();
  }

  function init() {
    applyAppearance();
    bindGlobalControls();
    experience.bindUpdates();
    experience.bindPrint();
    window.addEventListener("online", updateSyncBadge);
    window.addEventListener("offline", updateSyncBadge);
    document.addEventListener("click", (event) => {
      if (event.target.closest("[data-zen-toggle]")) toggleZen();
    });
    document.addEventListener("change", (event) => {
      if (!event.target.matches("[data-reading-scale]")) return;
      mergeSavedProgress();
      skills.setSetting(vocabStudy(), "reading_scale", event.target.value);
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
      if (event.key === STORAGE_KEY && state.page === "today") {
        mergeSavedProgress();
        renderPage();
      }
    });
    themeQuery.addEventListener("change", applyAppearance);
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
      document.getElementById("sidebar").classList.toggle("open");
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
        sidebar.classList.remove("open");
        document.getElementById("menu-toggle").focus({ preventScroll: true });
      }
      experience.openDialog(shortcuts, "button");
    };
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !document.querySelector("dialog[open]")) {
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
    const params = new URLSearchParams(window.location.search);
    const requestedPage = params.get("page") || window.location.hash.replace(/^#/, "");
    const validPages = new Set(["today", "vocab", "workbench", "mistakes", "analytics", "assistant", "sync", "settings"]);
    if (requestedPage && validPages.has(requestedPage)) {
      state.page = requestedPage;
    }
    navigate(state.page);
    if (window.VerbaGuide) {
      if (!hadStoredState && !requestedPage) {
        openWelcomeGuide();
      } else if (!hadStoredState && requestedPage) {
        state.onboardingVersion = window.VerbaGuide.GUIDE_VERSION;
        saveState();
      } else if (Number(state.onboardingVersion || 0) < window.VerbaGuide.GUIDE_VERSION) {
        state.onboardingVersion = window.VerbaGuide.GUIDE_VERSION;
        saveState();
      }
    }
  }

  init();
})();
