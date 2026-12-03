// Verba Folio Web Edition SPA
(function () {
  const STORAGE_KEY = "verba_folio_web_state_v1";
  const tools = window.VerbaStudyTools;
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

  const AI_MODES = {
    general: ["自由问答", "先给直接结论，再列核心考点与 2 个精简例句。"],
    hint: ["解题提示", "严禁直接透露正确答案！只给 2~3 条定位线索与排错提问。"],
    passage: ["题目与真题精讲", "定位原文依据、拆解长难句并排雷主要干扰项。"],
    grade: ["译写批改", "按四六级/考研 15 分制点评切题度、表达亮点与升级修改版。"],
    vocab: ["词汇速记", "给出词根词缀联想、熟词僻义、典型搭配与记忆口诀。"],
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
      },
      ai: {
        baseUrl: "https://api.openai.com/v1",
        apiKey: "",
        model: "gpt-4o-mini",
        mode: "general",
        activeThread: "global",
        threads: { global: [] },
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

  let hadStoredState = false;
  let lastSavedState = null;
  let state = loadState();
  let spellingDays = 14;
  let goalDays = 14;
  let mock = null;
  let mockTimer = null;
  let redo = null;
  const mistakeFilters = { kind: "all", paper: "", query: "", pending: true };
  let aiBusy = false;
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
    ask: (card) => {
      const context = window.VerbaSync.wordContexts(card.contexts)[0];
      state.ai.mode = "vocab";
      state.ai.activeThread = "global";
      state.ai.pendingPrompt = `请帮我速记词汇「${card.term}」（释义：${card.meaning || "请补充"}），附上词根联想与四六级高频搭配。${
        context ? "\n真题例句：" + context.sentence : ""}`;
      navigate("assistant");
    },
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
      let progress;
      try {
        const outside = JSON.parse(stored);
        progress = outside.snapshot && outside.snapshot.vocab_study;
      } catch {}
      if (progress) {
        state.snapshot.vocab_study = window.VerbaVocabStudy.merge(state.snapshot.vocab_study, progress);
      }
    }
  }

  function saveState() {
    mergeSavedProgress();
    const serialized = JSON.stringify(state);
    localStorage.setItem(STORAGE_KEY, serialized);
    lastSavedState = serialized;
    updateSyncBadge();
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

  function renderSimpleMarkdown(md) {
    const lines = String(md || "").split(/\r?\n/);
    const out = [];
    let listOpen = false;
    for (const line of lines) {
      const escaped = escapeHtml(line)
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/`([^`]+)`/g, '<code class="mono">$1</code>');
      if (/^###\s+(.+)/.test(escaped)) {
        if (listOpen) { out.push("</ul>"); listOpen = false; }
        out.push(`<h4>${escaped.replace(/^###\s+/, "")}</h4>`);
      } else if (/^\s*[-*]\s+(.+)/.test(escaped) || /^\s*\d+\.\s+(.+)/.test(escaped)) {
        if (!listOpen) { out.push("<ul>"); listOpen = true; }
        out.push(`<li>${escaped.replace(/^\s*(?:[-*]|\d+\.)\s+/, "")}</li>`);
      } else if (!escaped.trim()) {
        if (listOpen) { out.push("</ul>"); listOpen = false; }
      } else {
        if (listOpen) { out.push("</ul>"); listOpen = false; }
        out.push(`<p>${escaped}</p>`);
      }
    }
    if (listOpen) out.push("</ul>");
    return out.join("");
  }

  function applyAppearance() {
    const root = document.documentElement;
    const mode = themeMode();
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
    return window.VerbaVocabStudy.setting(vocabStudy(), "theme_mode");
  }

  function setTheme(mode) {
    mergeSavedProgress();
    window.VerbaVocabStudy.setSetting(vocabStudy(), "theme_mode", mode);
    state.dark = false;
    saveState();
    applyAppearance();
  }

  function allPapers() {
    return [...window.VERBA_SAMPLE_PAPERS, ...state.customPapers];
  }

  function updateSyncBadge() {
    const badge = document.getElementById("sync-badge");
    if (!badge) return;
    const text = state.cloud.user
      ? `GitHub @${state.cloud.user} · ${state.cloud.lastSyncAt
        ? new Date(state.cloud.lastSyncAt * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
        : "未同步"}`
      : "本地学习 · 未登录云端";
    if (badge.textContent !== text) badge.textContent = text;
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
    if (state.page === "workbench" && page !== "workbench") pauseMock();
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
      sync: renderSync,
      settings: renderSettings,
    };
    (renderers[state.page] || renderToday)(root);
  }

  function renderToday(root) {
    const s = statsSummary();
    const papers = allPapersForExam();
    const scores = window.VerbaVocabStudy;
    const study = state.snapshot.vocab_study || scores.normalize({});
    const today = new Date();
    const goal = scores.setting(study, "daily_goal");
    const words = scores.dailySummary(study, 1, today).words;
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

      <div class="card daily-goal-card">
        <label for="daily-goal-progress">今日已拼 ${words} / ${goal} 词 · 连续 ${scores.studyStreak(study, today)} 天</label>
        <progress id="daily-goal-progress" max="${goal}" value="${Math.min(words, goal)}"></progress>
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

  function createListeningPanel(paper) {
    const panel = document.createElement("section");
    panel.className = "card listening-panel";
    panel.innerHTML = `
      <h2 class="card-title">听力精听</h2>
      <div class="row">
        <button type="button" data-audio-open class="btn-secondary">打开听力音频</button>
        <input type="file" accept="audio/*,.m4a" hidden>
        ${paper.listening_file ? `<a class="sidebar-help-btn" href="https://github.com/dkvkvk/cet-practice-native/releases/tag/cet-content-v1.5.0"
          target="_blank" rel="noopener">下载听力素材</a>
        <span class="mono listening-file">${escapeHtml(paper.listening_file)}</span>` : ""}
      </div>
      <audio controls preload="metadata" aria-label="听力音频"></audio>
      <div class="row listening-controls">
        <label>倍速 <select class="select-control" aria-label="听力播放速度" data-rate>
          <option value="0.75">0.75×</option><option value="1" selected>1.0×</option><option value="1.25">1.25×</option>
        </select></label>
        <button type="button" class="btn-quiet" data-seek="-3">快退 3 秒</button>
        <button type="button" class="btn-quiet" data-seek="3">快进 3 秒</button>
        <button type="button" class="btn-secondary" data-marker="a">设 A 点</button>
        <button type="button" class="btn-secondary" data-marker="b">设 B 点</button>
        <button type="button" class="btn-quiet" data-clear>清除复读</button>
        <span class="mono" data-range></span>
      </div>
      <div role="status" data-audio-status></div>`;
    const audio = panel.querySelector("audio");
    if (paper.audio_url) audio.src = paper.audio_url;
    const file = panel.querySelector("input");
    const rate = panel.querySelector("[data-rate]");
    const jumps = Array.from(panel.querySelectorAll("[data-seek]"));
    const setA = panel.querySelector('[data-marker="a"]');
    const setB = panel.querySelector('[data-marker="b"]');
    const clear = panel.querySelector("[data-clear]");
    const range = panel.querySelector("[data-range]");
    const status = panel.querySelector("[data-audio-status]");
    const ready = () => Number.isFinite(audio.duration) && audio.duration > 0;
    let a = null;
    let b = null;
    let url = "";
    let frame = 0;
    const active = () => ready() && a !== null && b !== null && b <= audio.duration;
    const position = (point) => Math.max(0, Math.min(point, audio.duration));
    const stamp = (time) => {
      if (time === null) return "—";
      const tenths = Math.floor(time * 10);
      return String(Math.floor(tenths / 600)).padStart(2, "0") + ":" + ((tenths % 600) / 10).toFixed(1).padStart(4, "0");
    };
    function refresh() {
      for (const control of [...jumps, setA]) control.disabled = !ready();
      setB.disabled = !ready() || a === null;
      clear.disabled = a === null;
      range.textContent = `A ${stamp(a)} · B ${stamp(b)}`;
    }
    function repeat() {
      if (active() && !audio.seeking && audio.currentTime >= b) audio.currentTime = a;
    }
    function tick() {
      repeat();
      frame = active() && !audio.paused ? requestAnimationFrame(tick) : 0;
    }
    function syncLoop() {
      cancelAnimationFrame(frame);
      frame = active() && !audio.paused ? requestAnimationFrame(tick) : 0;
    }
    function clearMarkers() {
      a = b = null;
      status.textContent = "";
      refresh();
      syncLoop();
    }
    panel.querySelector("[data-audio-open]").onclick = () => file.click();
    file.onchange = () => {
      const selected = file.files[0];
      if (!selected) return;
      file.value = "";
      audio.pause();
      if (url) URL.revokeObjectURL(url);
      url = URL.createObjectURL(selected);
      audio.src = url;
      audio.playbackRate = Number(rate.value);
      clearMarkers();
    };
    rate.onchange = () => {
      audio.defaultPlaybackRate = audio.playbackRate = Number(rate.value);
    };
    for (const jump of jumps) {
      jump.onclick = () => { if (ready()) audio.currentTime = position(audio.currentTime + Number(jump.dataset.seek)); };
    }
    setA.onclick = () => {
      a = audio.currentTime;
      if (b !== null && b - a < 0.3) b = null;
      status.textContent = "";
      refresh();
      syncLoop();
    };
    setB.onclick = () => {
      if (audio.currentTime - a < 0.3) {
        status.textContent = "B 点须至少晚于 A 点 0.3 秒。";
        return;
      }
      b = audio.currentTime;
      audio.currentTime = a;
      status.textContent = "";
      refresh();
      syncLoop();
    };
    clear.onclick = clearMarkers;
    audio.addEventListener("loadedmetadata", refresh);
    audio.addEventListener("durationchange", refresh);
    audio.addEventListener("timeupdate", () => { if (!audio.paused) repeat(); });
    audio.addEventListener("play", () => {
      if (active() && (audio.currentTime < a || audio.currentTime >= b)) audio.currentTime = a;
      syncLoop();
    });
    audio.addEventListener("pause", syncLoop);
    audio.addEventListener("ended", () => {
      if (active()) {
        audio.currentTime = a;
        audio.play().catch(() => {});
      }
    });
    audio.addEventListener("error", () => { status.textContent = "无法播放此音频，请选择其他文件。"; });
    refresh();
    return {
      panel,
      key: paper.paper_key,
      pause: () => audio.pause(),
      dispose: () => {
        audio.pause();
        cancelAnimationFrame(frame);
        if (url) URL.revokeObjectURL(url);
      },
    };
  }

  function setMastery(uid, resolved) {
    const sync = window.VerbaSync;
    const previous = state.webRecords.mastery.find((row) => row.uid === uid);
    const native = state.snapshot.study?.wrong_book?.find((row) => row.uid === uid);
    const prior = previous?.updated_at ?? (Date.parse(native?.updated_at || native?.last_wrong_at) / 1000 || 0);
    const updated_at = Math.max(Date.now() / 1000, prior + 0.001);
    state.webRecords.mastery = sync.mergeMastery(state.webRecords.mastery, [{ uid, resolved, updated_at }]);
  }

  function recordAnswer(row, chosen) {
    state.webRecords.attempts.push({ uid: row.uid, paper_key: row.paper_key, q_no: row.q_no,
      chosen, answer: row.answer, is_correct: Number(chosen === row.answer), submitted_at: Date.now() / 1000 });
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
    for (const item of mock.report.details) recordAnswer(item.row, item.chosen);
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

  function bindWordCollector(root, paper) {
    const panel = root.querySelector("#workbench-collector");
    const meaning = panel.querySelector("input");
    let current = null;
    let frame = 0;
    const hide = () => { current = null; panel.hidden = true; };
    const collect = () => {
      const selection = window.getSelection();
      if (!selection.rangeCount || selection.isCollapsed) {
        if (!panel.contains(document.activeElement)) hide();
        return;
      }
      const range = selection.getRangeAt(0);
      const element = (node) => node.nodeType === Node.TEXT_NODE ? node.parentElement : node;
      const source = element(range.startContainer).closest("[data-word-source]");
      const term = selection.toString().replace(/\s+/g, " ").trim();
      if (!source || !root.contains(source) || !source.contains(element(range.endContainer)) ||
          !/^[A-Za-z][A-Za-z0-9'’ -]{0,159}$/.test(term)) return;
      const leading = range.cloneRange();
      leading.selectNodeContents(source);
      leading.setEnd(range.startContainer, range.startOffset);
      const from = leading.toString().length;
      const question = source.closest(".question-box");
      const context = { paper_key: paper.paper_key, title: paper.title, uid: question?.dataset.uid || paper.paper_key,
        sentence: tools.selectionSentence(source.textContent, from, from + range.toString().length), section: paper.section };
      if (!panel.hidden && current?.term === term && current.context.sentence === context.sentence && current.context.uid === context.uid) return;
      const card = current = { term, context };
      const box = range.getBoundingClientRect();
      panel.querySelector("strong").textContent = term;
      panel.querySelector("[data-phones]").textContent = "";
      meaning.value = "";
      panel.hidden = false;
      const width = panel.offsetWidth, height = panel.offsetHeight;
      panel.style.left = Math.max(8, Math.min(innerWidth - width - 8, box.left)) + "px";
      panel.style.top = (box.bottom + height + 8 <= innerHeight ? box.bottom + 6 : Math.max(8, box.top - height - 6)) + "px";
      const key = window.VerbaVocabCore.wordKey(term);
      const local = state.snapshot.vocabulary.find((row) => window.VerbaVocabCore.wordKey(row.term) === key);
      const fill = (entry) => {
        if (!entry || current !== card) return;
        card.usphone ||= entry.usphone;
        card.ukphone ||= entry.ukphone;
        if (!meaning.value && !card.edited) meaning.value = entry.meaning || "";
        panel.querySelector("[data-phones]").textContent = [card.usphone && "美 /" + card.usphone + "/",
          card.ukphone && "英 /" + card.ukphone + "/"].filter(Boolean).join(" · ");
      };
      fill(local);
      if (!local?.meaning || (!local.usphone && !local.ukphone)) window.VerbaDicts.lookupCachedTerm(term).then(fill, () => {});
    };
    meaning.oninput = () => { if (current) current.edited = true; };
    panel.onsubmit = (event) => {
      event.preventDefault();
      if (!current) return;
      const { context, term, usphone, ukphone } = current;
      const core = window.VerbaVocabCore;
      const existing = state.snapshot.vocabulary.find((row) => core.wordKey(row.term) === core.wordKey(term));
      const result = { term, meaning: meaning.value, usphone, ukphone, contexts: [context] };
      window.VerbaVocabPage.addWords(state.snapshot.vocabulary, [result]);
      if (existing && meaning.value.trim() !== existing.meaning) {
        existing.meaning = meaning.value.trim();
        existing.updated_at = Date.now() / 1000;
      }
      saveState();
      hide();
      window.getSelection().removeAllRanges();
      showToast("已收入生词本");
    };
    root.onpointerup = (event) => {
      if (panel.contains(event.target)) return;
      if (!event.target.closest("[data-word-source]")) { hide(); return; }
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(collect);
    };
    root.ondblclick = (event) => {
      if (event.target.closest("[data-word-source]")) collect();
    };
    root.onkeydown = (event) => {
      if (event.key === "Escape" && !panel.hidden) {
        hide();
        event.stopPropagation();
      }
    };
    root.querySelector("#grab-selection-btn").onclick = collect;
    root.scanSelection = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(collect);
    };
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
          <button id="grab-selection-btn" class="btn-secondary">划词入本</button>
          <button id="ask-paper-ai" class="btn-primary">按本卷问 AI</button>
        </div>
      </div>

      <div class="row workbench-mode" role="group" aria-label="研习模式">
        <button id="free-study" class="btn-secondary" aria-pressed="${!mock}">自由研习</button>
        <button id="timed-study" class="btn-secondary" aria-pressed="${Boolean(mock)}">模拟计时</button>
      </div>
      ${mockMarkup()}
      <form id="workbench-collector" class="selection-card" aria-label="收入生词本" hidden>
        <div class="row"><strong></strong><span data-phones></span></div>
        <div class="row"><input class="input-control" aria-label="中文释义" maxlength="3000" placeholder="中文释义（可选）">
          <button class="btn-primary" type="submit">收入生词本</button></div>
      </form>
      <div id="workbench-listening" hidden></div>
      <div class="workbench-grid">
        <div class="card">
          <h2 class="card-title">原文精读</h2>
          <div id="passage-area" class="passage-body" data-word-source>${escapeHtml(paper.passage)}</div>
          ${paper.transcript ? `<details><summary>听力原文</summary><div data-word-source class="passage-body">${escapeHtml(paper.transcript)}</div></details>` : ""}
          <hr class="divider" />
          <label class="nav-group-label" for="paper-note">随篇札记</label>
          <textarea id="paper-note" class="textarea-control" placeholder="记录句式拆解或生词搭配…">${escapeHtml(
            (noteObj && noteObj.note) || ""
          )}</textarea>
          <div class="row" style="margin-top:8px;">
            <button id="save-note-btn" class="btn-secondary">保存札记</button>
          </div>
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
                      <button class="btn-quiet ask-q-ai" data-uid="${escapeHtml(q.uid)}">问 AI 本题</button>
                    </div>
                    ${latest ? `<span class="mono muted">已作答：${escapeHtml(chosen || "未答")} / 答案 ${escapeHtml(q.answer)}</span>` : ""}
                  </div>
                  ${latest ? `<div class="explain-box">${escapeHtml(q.explanation)}</div>` : ""}
                </div>`;
            })
            .join("")}
        </div>
      </div>
    `;

    if (listeningPanel?.key !== paper.paper_key) {
      listeningPanel?.dispose();
      listeningPanel = paper.listening_file || paper.audio_url ? createListeningPanel(paper) : null;
    }
    if (listeningPanel) {
      const shelf = document.getElementById("workbench-listening");
      shelf.hidden = false;
      shelf.appendChild(listeningPanel.panel);
    }

    document.getElementById("paper-picker").onchange = (e) => {
      state.activePaperKey = e.target.value;
      saveState();
      renderPage();
    };

    bindWordCollector(root, paper);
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
        showToast("已导入试卷 · " + imported.questions.length + " 道题");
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
      state.ai.activeThread = paper.paper_key;
      state.ai.mode = "passage";
      state.ai.pendingPrompt = `请针对试卷《${paper.title}》精讲原文主旨与长难句脉络：\n\n${paper.passage}`;
      navigate("assistant");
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
        recordAnswer({ ...q, paper_key: paper.paper_key }, chosen);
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

    root.querySelectorAll(".ask-q-ai").forEach((btn) => {
      btn.onclick = () => {
        const q = paper.questions.find((item) => item.uid === btn.dataset.uid);
        state.ai.activeThread = paper.paper_key;
        state.ai.mode = "hint";
        state.ai.pendingPrompt = `请围绕【${paper.title} · 第 ${q.q_no} 题】给解题思路：\n题干：${q.stem}\n选项：\n${q.options.join("\n")}\n\n原文：\n${paper.passage}`;
        navigate("assistant");
      };
    });
  }

  function currentMistakes() {
    const native = state.snapshot.study?.wrong_book || [];
    const explicit = new Set(state.webRecords.mastery.map((row) => row.uid));
    const fromNative = native.filter((row) => !explicit.has(row.uid)).map((row) => ({
      uid: row.uid, resolved: Boolean(row.resolved), updated_at: (Date.parse(row.updated_at || row.last_wrong_at) || 0) / 1000,
    }));
    const records = {
      ...state.webRecords,
      mastery: window.VerbaSync.mergeMastery(state.webRecords.mastery, fromNative),
    };
    return tools.mistakeRows(records, questionLookup(), { ...mistakeFilters, nativeWrong: native.map((row) => row.uid) });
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
      const next = () => { redo.index += 1; renderPage(); };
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
          ${row.wrong ? `<button class="btn-quiet" data-mistake-index="${index}">${row.resolved ? "恢复" : "标记为已掌握"}</button>` : ""}
        </article>`).join("") : '<p class="card muted">暂无符合筛选的记录。</p>';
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
      <section class="card" aria-labelledby="goal-calendar-title">
        <div class="row space-between">
          <h2 class="card-title" id="goal-calendar-title">每日目标达成日历</h2>
          <div class="row" role="group" aria-label="目标统计时间范围">
            ${[14, 30].map((days) => `<button class="${days === goalDays ? "btn-primary" : "btn-quiet"}"
              data-goal-days="${days}" aria-label="目标近 ${days} 天" aria-pressed="${days === goalDays}">近 ${days} 天</button>`).join("")}
          </div>
        </div>
        <p>每天 ${goals.goal} 词 · 达标 ${goals.attained} 天（${goals.rate}%）· 当前连续 ${goals.current} 天 · 最长连续 ${goals.longest} 天</p>
        <ul class="spelling-heatmap goal-calendar" aria-label="每日拼写目标">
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

  function renderAssistant(root) {
    const threadKeys = ["global", ...Array.from(new Set(allPapers().map((p) => p.paper_key)))];
    const activeKey = state.ai.activeThread || "global";
    const messages = state.ai.threads[activeKey] || [];
    const draft = state.ai.pendingPrompt || "";
    state.ai.pendingPrompt = "";

    root.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">AI 研习助教</h1>
          <p class="page-sub">按试卷号独立管理对话，附带「总对话」随时提问；支持任意 OpenAI 兼容接口（密钥仅存本地浏览器）。</p>
        </div>
        <div class="row">
          <select id="ai-mode-select" class="select-control">
            ${Object.entries(AI_MODES)
              .map(([k, [title]]) => `<option value="${k}" ${state.ai.mode === k ? "selected" : ""}>${title}</option>`)
              .join("")}
          </select>
          <button id="clear-thread-btn" class="btn-quiet">清空当前对话</button>
        </div>
      </div>

      <div class="ai-layout">
        <div class="card" style="padding:12px;">
          <div class="nav-group-label" style="margin-bottom:8px;">对话目录</div>
          <div class="thread-list">
            ${threadKeys
              .map((key) => {
                const labelText = key === "global" ? "总对话 · 随时询问" : paperByKey(key).title;
                return `<button class="thread-item ${key === activeKey ? "active" : ""}" data-thread="${escapeHtml(key)}">${escapeHtml(labelText)}</button>`;
              })
              .join("")}
          </div>
          <hr class="divider" />
          <label class="nav-group-label">模型接口（OpenAI 兼容）</label>
          <input id="ai-base-url" class="input-control" style="margin-top:6px;" value="${escapeHtml(state.ai.baseUrl)}" placeholder="https://api.openai.com/v1" />
          <input id="ai-model" class="input-control" style="margin-top:6px;" value="${escapeHtml(state.ai.model)}" placeholder="模型名，如 gpt-4o-mini / deepseek-chat" />
          <input id="ai-api-key" type="password" class="input-control" style="margin-top:6px;" value="${escapeHtml(state.ai.apiKey)}" placeholder="API Key (sk-...)" />
          <button id="save-ai-cfg" class="btn-secondary" style="margin-top:8px; width:100%;">保存模型配置</button>
        </div>

        <div>
          <div id="chat-log" class="chat-log">
            ${
              messages.length
                ? messages
                    .map(
                      (m) =>
                        `<div class="chat-msg ${m.role === "user" ? "user" : "assistant"}">${
                          m.role === "user" ? escapeHtml(m.content).replace(/\n/g, "<br/>") : renderSimpleMarkdown(m.content)
                        }</div>`
                    )
                    .join("")
                : `<div class="muted">当前对话为空。当前辅导模式：<strong>${(AI_MODES[state.ai.mode] || AI_MODES.general)[0]}</strong> — ${(AI_MODES[state.ai.mode] || AI_MODES.general)[1]}</div>`
            }
          </div>
          <div class="card">
            <textarea id="ai-prompt-input" class="textarea-control" placeholder="输入问题、长难句或作文片段…">${escapeHtml(draft)}</textarea>
            <div class="row space-between" style="margin-top:10px;">
              <span class="muted">${aiBusy ? "AI 正在思考…" : "由你配置的大模型接口直接响应"}</span>
              <button id="send-ai-btn" class="btn-primary" ${aiBusy ? "disabled" : ""}>发送提问</button>
            </div>
          </div>
        </div>
      </div>
    `;

    root.querySelectorAll(".thread-item").forEach((btn) => {
      btn.onclick = () => {
        state.ai.activeThread = btn.dataset.thread;
        saveState();
        renderPage();
      };
    });
    document.getElementById("ai-mode-select").onchange = (e) => {
      state.ai.mode = e.target.value;
      saveState();
    };
    document.getElementById("save-ai-cfg").onclick = () => {
      state.ai.baseUrl = document.getElementById("ai-base-url").value.trim() || "https://api.openai.com/v1";
      state.ai.model = document.getElementById("ai-model").value.trim() || "gpt-4o-mini";
      state.ai.apiKey = document.getElementById("ai-api-key").value.trim();
      saveState();
      showToast("AI 模型配置已保存");
    };
    document.getElementById("clear-thread-btn").onclick = () => {
      state.ai.threads[activeKey] = [];
      saveState();
      renderPage();
    };
    const sendAiPrompt = async () => {
      const prompt = document.getElementById("ai-prompt-input").value.trim();
      if (!prompt || aiBusy) return;
      state.ai.baseUrl = document.getElementById("ai-base-url").value.trim() || state.ai.baseUrl;
      state.ai.model = document.getElementById("ai-model").value.trim() || state.ai.model;
      state.ai.apiKey = document.getElementById("ai-api-key").value.trim();
      if (!state.ai.apiKey) {
        showToast("请先在左侧填写兼容 OpenAI 的 API Key。");
        return;
      }
      const list = (state.ai.threads[activeKey] = state.ai.threads[activeKey] || []);
      list.push({ role: "user", content: prompt });
      aiBusy = true;
      saveState();
      renderPage();

      try {
        const [modeName, modeRule] = AI_MODES[state.ai.mode] || AI_MODES.general;
        const sysMsg =
          `你是「素笺研习（Verba Folio）」资深英语备考教师，语言精炼直接，使用 ### 小标题与递增序号列表作答。` +
          `当前任务模式【${modeName}】：${modeRule}`;
        const endpoint = `${state.ai.baseUrl.replace(/\/+$/, "")}/chat/completions`;
        const recent = list.slice(-12);
        const contextMsgs =
          list.length > 12 && list[0] && list[0].role === "user" && String(list[0].content || "").length <= 16000
            ? [list[0], ...recent]
            : recent;
        const res = await fetch(endpoint, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${state.ai.apiKey}`,
          },
          body: JSON.stringify({
            model: state.ai.model,
            messages: [{ role: "system", content: sysMsg }, ...contextMsgs],
            temperature: 0.4,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error((data.error && data.error.message) || `HTTP ${res.status}`);
        const reply = (data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content) || "未返回有效内容。";
        list.push({ role: "assistant", content: reply });
      } catch (err) {
        list.push({ role: "assistant", content: `**请求失败**：${err.message}` });
      } finally {
        aiBusy = false;
        saveState();
        renderPage();
        if (state.page === "assistant") {
          const chatBox = document.getElementById("chat-log");
          if (chatBox) chatBox.scrollTop = chatBox.scrollHeight;
        }
      }
    };
    document.getElementById("send-ai-btn").onclick = sendAiPrompt;
    document.getElementById("ai-prompt-input").onkeydown = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        sendAiPrompt();
      }
    };
  }

  function renderSync(root) {
    const c = state.cloud;
    root.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">云端互通</h1>
          <p class="page-sub">使用 GitHub Personal Access Token 登录，借用免费私密 Gist 或私有仓库与桌面端双向互通学习数据。</p>
        </div>
        <div class="row">
          <button id="open-sync-help-page-btn" class="btn-secondary" type="button">数据互传教程</button>
        </div>
      </div>

      <div class="sync-guide-strip">
        <div>
          <strong>第一次在多端同步？</strong>
          <span class="muted">选「私密 Gist」无需建仓库，生成一个 Token 即可与桌面版合并单词本与记录；也可不登录直接导出/导入 JSON。</span>
        </div>
        <div class="row">
          <button id="sync-strip-cloud-btn" class="btn-quiet" type="button">5 步配置 GitHub 同步</button>
          <button id="sync-strip-file-btn" class="btn-quiet" type="button">离线文件说明</button>
        </div>
      </div>

      <div class="card">
        <h2 class="card-title">1. GitHub 账号与存储仓库设置</h2>
        <div class="form-grid">
          <label for="cloud-mode">存储后端</label>
          <select id="cloud-mode" class="select-control">
            <option value="gist" ${c.mode === "gist" ? "selected" : ""}>GitHub 私密 Gist（零配置，自动读写 verba-folio-sync.json）</option>
            <option value="repo" ${c.mode === "repo" ? "selected" : ""}>GitHub 私有仓库（owner/repo，与桌面端共用）</option>
          </select>

          <label for="cloud-token">GitHub Token</label>
          <div>
            <input id="cloud-token" type="password" class="input-control" value="${escapeHtml(c.token)}" placeholder="ghp_... 或 github_pat_...（需勾选 gist 或 repo 权限）" />
            <div class="row space-between" style="margin-top:6px;">
              <span class="muted">只需在 GitHub 生成一次令牌，自动预设好权限。</span>
              <div class="row" style="gap:12px;">
                <a id="token-help-link" class="repo-link" href="https://github.com/settings/tokens/new?scopes=gist&description=Verba%20Folio%20Sync" target="_blank" rel="noopener">一键创建 Gist Token (gist) ↗</a>
                <a class="repo-link" href="https://github.com/settings/tokens" target="_blank" rel="noopener">管理已有 Token ↗</a>
              </div>
            </div>
          </div>

          <label id="gist-row-label" for="cloud-gist-id">Gist ID</label>
          <input id="cloud-gist-id" class="input-control" value="${escapeHtml(c.gistId)}" placeholder="可留空，首次同步自动定位/创建私密 Gist" />

          <label id="repo-row-label" for="cloud-repo">私有仓库</label>
          <div id="repo-input-wrap">
            <input id="cloud-repo" class="input-control" value="${escapeHtml(c.repo)}" placeholder="owner/repo（例如 alice/verba-folio-data）" />
            <div class="row space-between" style="margin-top:6px;">
              <span class="muted">需先在 GitHub 建好 Private 仓库。</span>
              <a class="repo-link" href="https://github.com/new" target="_blank" rel="noopener">前往新建私有仓库 ↗</a>
            </div>
          </div>

          <label id="branch-row-label" for="cloud-branch">分支</label>
          <input id="cloud-branch" class="input-control" value="${escapeHtml(c.branch || "main")}" placeholder="main" />
        </div>

        <p id="cloud-status-line" class="muted" style="margin-top:12px;">
          ${c.user ? `当前已绑定 GitHub 账号：@${escapeHtml(c.user)}` : "Token 仅保存在当前浏览器 localStorage 中，不经过任何第三方服务器。"}
        </p>

        <div class="row" style="margin-top:12px;">
          <button id="cloud-verify-btn" class="btn-secondary">登录验证</button>
          <button id="cloud-sync-btn" class="btn-primary">双向同步（推荐）</button>
          <button id="cloud-pull-btn" class="btn-secondary">仅拉取云端</button>
          <button id="cloud-push-btn" class="btn-secondary">仅上传网页端</button>
        </div>
      </div>

      <div class="card">
        <div class="row space-between" style="margin-bottom:8px;">
          <h2 class="card-title" style="margin:0;">2. 离线文件互传（兼容桌面端 JSON 备份）</h2>
          <button id="sync-file-help-btn" class="btn-quiet" type="button">文件互传注意事项</button>
        </div>
        <p class="muted">如暂不配置 Token，也可直接导出互通 JSON 或导入 Windows 桌面端「导出备份」的 .json 文件（所有导入均为合并）。</p>
        <div class="row">
          <button id="export-json-btn" class="btn-secondary">导出本地备份 JSON</button>
          <label class="btn-secondary" style="display:inline-block; cursor:pointer;">
            导入桌面端备份 JSON
            <input id="import-json-input" type="file" accept=".json" class="hidden" />
          </label>
        </div>
      </div>
    `;

    document.getElementById("open-sync-help-page-btn").onclick = () => openSyncHelp("overview");
    document.getElementById("sync-strip-cloud-btn").onclick = () => openSyncHelp("cloud");
    document.getElementById("sync-strip-file-btn").onclick = () => openSyncHelp("file");
    document.getElementById("sync-file-help-btn").onclick = () => openSyncHelp("file");

    const toggleRows = () => {
      const mode = document.getElementById("cloud-mode").value;
      const isRepo = mode === "repo";
      document.getElementById("gist-row-label").classList.toggle("hidden", isRepo);
      document.getElementById("cloud-gist-id").classList.toggle("hidden", isRepo);
      document.getElementById("repo-row-label").classList.toggle("hidden", !isRepo);
      document.getElementById("repo-input-wrap").classList.toggle("hidden", !isRepo);
      document.getElementById("branch-row-label").classList.toggle("hidden", !isRepo);
      document.getElementById("cloud-branch").classList.toggle("hidden", !isRepo);
      const tokenLink = document.getElementById("token-help-link");
      if (tokenLink && window.VerbaGuide) {
        tokenLink.href = window.VerbaGuide.tokenCreateUrl(mode);
        tokenLink.textContent = isRepo ? "一键创建仓库 Token (repo) ↗" : "一键创建 Gist Token (gist) ↗";
      }
    };
    const saveCloudInputs = () => {
      state.cloud.mode = document.getElementById("cloud-mode").value;
      state.cloud.token = document.getElementById("cloud-token").value.trim();
      state.cloud.gistId = document.getElementById("cloud-gist-id").value.trim();
      state.cloud.repo = document.getElementById("cloud-repo").value.trim();
      state.cloud.branch = document.getElementById("cloud-branch").value.trim() || "main";
      saveState();
    };
    document.getElementById("cloud-mode").onchange = () => { saveCloudInputs(); toggleRows(); };
    toggleRows();

    const statusLine = document.getElementById("cloud-status-line");
    const gistField = document.getElementById("cloud-gist-id");
    const setStatus = (msg) => {
      statusLine.textContent = msg;
      if (statusLine.isConnected) showToast(msg);
    };

    document.getElementById("cloud-verify-btn").onclick = async () => {
      try {
        saveCloudInputs();
        const user = await window.VerbaSync.verifyToken(state.cloud.token);
        state.cloud.user = user.login;
        saveState();
        setStatus(`验证成功：@${user.login}`);
      } catch (e) {
        setStatus(e.message);
      }
    };

    document.getElementById("cloud-pull-btn").onclick = async () => {
      try {
        saveCloudInputs();
        const res = state.cloud.mode === "repo"
          ? await window.VerbaSync.pullRepo(state.cloud.token, state.cloud.repo, state.cloud.branch)
          : await window.VerbaSync.pullGist(state.cloud.token, state.cloud.gistId);
        if (res.gist_id) {
          state.cloud.gistId = res.gist_id;
          gistField.value = res.gist_id;
        }
        if (!res.payload) {
          setStatus("云端尚无同步文件，可点击「双向同步」首次创建。");
          return;
        }
        const merged = window.VerbaSync.mergeState(state.snapshot, state.webRecords, res.payload);
        state.snapshot = merged.snapshot;
        state.webRecords = merged.web_records;
        applyAppearance();
        state.cloud.lastSyncAt = Math.floor(Date.now() / 1000);
        saveState();
        setStatus(`已拉取并合并：词卡 ${state.snapshot.vocabulary.length} 条 · 桌面练习 ${(state.snapshot.study && state.snapshot.study.sessions ? state.snapshot.study.sessions.length : 0)} 次。`);
      } catch (e) {
        setStatus(e.message);
      }
    };

    document.getElementById("cloud-push-btn").onclick = async () => {
      try {
        saveCloudInputs();
        const payload = window.VerbaSync.buildPayload(state.snapshot, state.webRecords, state.cloud.user);
        const res = state.cloud.mode === "repo"
          ? await window.VerbaSync.pushRepo(state.cloud.token, state.cloud.repo, payload, state.cloud.branch)
          : await window.VerbaSync.pushGist(state.cloud.token, payload, state.cloud.gistId);
        if (res.gist_id) {
          state.cloud.gistId = res.gist_id;
          gistField.value = res.gist_id;
        }
        state.cloud.lastSyncAt = Math.floor(Date.now() / 1000);
        saveState();
        setStatus("已将网页端最新进度上传至 GitHub。");
      } catch (e) {
        setStatus(e.message);
      }
    };

    document.getElementById("cloud-sync-btn").onclick = async () => {
      try {
        saveCloudInputs();
        if (!state.cloud.user) {
          const user = await window.VerbaSync.verifyToken(state.cloud.token);
          state.cloud.user = user.login;
        }
        const remote = state.cloud.mode === "repo"
          ? await window.VerbaSync.pullRepo(state.cloud.token, state.cloud.repo, state.cloud.branch)
          : await window.VerbaSync.pullGist(state.cloud.token, state.cloud.gistId);
        if (remote.gist_id) {
          state.cloud.gistId = remote.gist_id;
          gistField.value = remote.gist_id;
        }
        const merged = window.VerbaSync.mergeState(state.snapshot, state.webRecords, remote.payload);
        state.snapshot = merged.snapshot;
        state.webRecords = merged.web_records;
        applyAppearance();
        const mergedPayload = window.VerbaSync.buildPayload(state.snapshot, state.webRecords, state.cloud.user);
        const saved = state.cloud.mode === "repo"
          ? await window.VerbaSync.pushRepo(state.cloud.token, state.cloud.repo, mergedPayload, state.cloud.branch, undefined, remote.sha)
          : await window.VerbaSync.pushGist(state.cloud.token, mergedPayload, state.cloud.gistId);
        if (saved.gist_id) {
          state.cloud.gistId = saved.gist_id;
          gistField.value = saved.gist_id;
        }
        state.cloud.lastSyncAt = Math.floor(Date.now() / 1000);
        saveState();
        setStatus(`双向互通完成：共 ${state.snapshot.vocabulary.length} 条词卡 · 桌面练习 ${(state.snapshot.study && state.snapshot.study.sessions ? state.snapshot.study.sessions.length : 0)} 次 · 网页作答 ${state.webRecords.attempts.length} 次。`);
      } catch (e) {
        setStatus(e.message);
      }
    };

    document.getElementById("export-json-btn").onclick = () => {
      const payload = window.VerbaSync.buildPayload(state.snapshot, state.webRecords, "");
      tools.download(JSON.stringify(payload, null, 2),
        "verba-folio-backup-" + window.VerbaVocabStudy.localDay() + ".json", "application/json");
      showToast("已导出本地学习档案");
    };

    document.getElementById("import-json-input").onchange = async (e) => {
      const file = e.target.files && e.target.files[0];
      e.target.value = "";
      if (!file) return;
      try {
        if (file.size > 32 * 1024 * 1024) throw new Error("备份文件超过 32 MiB。");
        const parsed = window.VerbaSync.parseBackup(await file.text());
        const before = state.snapshot, records = state.webRecords;
        const merged = window.VerbaSync.mergeState(before, records, parsed);
        const cards = new Map(before.vocabulary.map((card) => [window.VerbaVocabCore.wordKey(card.term), JSON.stringify(card)]));
        const changed = merged.snapshot.vocabulary.filter((card) => cards.get(window.VerbaVocabCore.wordKey(card.term)) !== JSON.stringify(card)).length;
        state.snapshot = merged.snapshot;
        state.webRecords = merged.web_records;
        try { saveState(); } catch (error) {
          state.snapshot = before;
          state.webRecords = records;
          if (error.name === "QuotaExceededError") throw new Error("浏览器存储空间不足，原有学习记录已保留。");
          throw error;
        }
        applyAppearance();
        setStatus(`已合并导入备份 · 新增或更新 ${changed} 张词卡 · 桌面练习 ${state.snapshot.study?.sessions.length || 0} 次 · 网页作答 ${state.webRecords.attempts.length} 次 · 掌握状态 ${state.webRecords.mastery.length} 条`);
      } catch (err) {
        setStatus(`导入失败：${err.message}`);
      }
    };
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

  function init() {
    applyAppearance();
    themeQuery.addEventListener("change", applyAppearance);
    document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
      button.onclick = () => {
        const modes = ["system", "light", "dark"];
        setTheme(modes[(modes.indexOf(themeMode()) + 1) % modes.length]);
        const select = document.getElementById("set-dark");
        if (select) select.value = themeMode();
      };
    });
    document.addEventListener("selectionchange", () => document.getElementById("page-root").scanSelection?.());
    document.addEventListener("pointerdown", (event) => {
      const collector = document.getElementById("workbench-collector");
      if (collector && !collector.contains(event.target) && !event.target.closest?.("[data-word-source], #grab-selection-btn")) {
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
    document.getElementById("quick-sync-btn").onclick = () => navigate("sync");
    document.getElementById("open-guide-btn").onclick = () => openWelcomeGuide();
    document.getElementById("open-sync-help-btn").onclick = () => openSyncHelp("overview");
    const shortcuts = document.getElementById("shortcuts");
    document.getElementById("open-shortcuts-btn").onclick = () => {
      const sidebar = document.getElementById("sidebar");
      if (sidebar.classList.contains("open")) {
        sidebar.classList.remove("open");
        document.getElementById("menu-toggle").focus({ preventScroll: true });
      }
      shortcuts.showModal();
    };
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        const collector = document.getElementById("workbench-collector");
        if (collector && !collector.hidden) collector.hidden = true;
      }
      if (event.key !== "?" || event.defaultPrevented || event.repeat || event.isComposing ||
          event.ctrlKey || event.altKey || event.metaKey || document.querySelector("dialog[open]") ||
          event.target.closest?.("input, textarea, select") || event.target.isContentEditable) return;
      event.preventDefault();
      shortcuts.showModal();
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
