// Native DOM interface for flashcards, the on-demand catalog and keyboard practice.
(function () {
  "use strict";

  const core = window.VerbaVocabCore;
  const scores = window.VerbaVocabStudy;
  const dicts = window.VerbaDicts;
  const MODES = [["flash", "闪卡回忆"], ["spelling", "拼写练习"], ["dictation", "默写模式"],
    ["meaning", "选义速刷"], ["quick-flash", "闪卡速刷"]];
  const LOOP_OPTIONS = [[1, "1 次"], [3, "3 次"], [5, "5 次"], [0, "无限循环"]];
  const OPTIONS = [
    ["auto_read", "自动朗读下一词"], ["repeat_audio", "循环朗读"], ["key_sound", "打字按键音效"],
    ["error_sound", "错误提示音"], ["peek", "按住 Tab 或悬停偷看"], ["ignore_case", "忽略大小写"],
    ["shuffle", "章内乱序"], ["dictation_show_phonetics", "全隐藏默写时显示美英音标"],
    ["dictation_cloze", "默写时显示真题挖空例句"],
  ];
  const DEVICE_KEY = "verba_folio_device_id_v1";
  const MIRROR_KEY = "verba-folio-dictionary-mirror";
  const LIBRARY_PAGE_SIZE = 30;
  const ROUND_LABELS = { typing: "", wrong: "按键有误，稍后请重输整词", correct: "拼写正确" };
  const contains = (map, key) => Object.prototype.hasOwnProperty.call(map, key);

  function shuffle(rows) {
    for (let i = rows.length - 1; i > 0; i -= 1) {
      const j = Math.floor(Math.random() * (i + 1));
      [rows[i], rows[j]] = [rows[j], rows[i]];
    }
    return rows;
  }

  function replicaId(platform = window) {
    try {
      const id = platform.localStorage.getItem(DEVICE_KEY);
      if (/^[a-z0-9-]{1,32}$/.test(id || "") && id !== "archived") return id;
    } catch {}
    const bytes = platform.crypto.getRandomValues(new Uint8Array(8));
    const id = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    try { platform.localStorage.setItem(DEVICE_KEY, id); } catch {}
    return id;
  }

  function readMirror(storage) {
    let value = "", directory = "";
    try {
      value = storage.getItem(MIRROR_KEY) || "";
      directory = core.parseMirror(value).directory;
    } catch {}
    if (value && !directory) {
      try { storage.removeItem(MIRROR_KEY); } catch {}
    }
    return directory;
  }

  async function restoreCachedBook(id, study, cache = dicts) {
    const result = await cache.loadCached(id);
    if (!result) return null;
    const info = scores.book(study, id).local || cache.cachedCatalog().find((book) => book.id === id);
    return { book: { id, name: id.startsWith("local-") ? "本地词书" : id, ...info }, words: result.words };
  }

  function addWords(cards, rows) {
    const index = new Map(cards.map((card) => [core.wordKey(card.term), card]));
    const additions = [];
    const now = Date.now() / 1000;
    for (const raw of rows) {
      const row = core.normalizeWord(raw);
      if (!row) continue;
      const key = core.wordKey(row.term);
      const old = index.get(key);
      const contexts = window.VerbaSync.wordContexts(raw.contexts, old && old.contexts);
      if (old) {
        for (const field of ["meaning", "usphone", "ukphone", "book_id"]) {
          if ((!old[field] || (field === "meaning" && old.meaning === "待补充释义")) && row[field]) old[field] = row[field];
        }
        if (contexts.length) old.contexts = contexts;
      } else {
        const entry = { ...row, stage: 0, due: now, updated_at: now, reviewed_at: 0 };
        if (contexts.length) entry.contexts = contexts;
        additions.push(entry);
        index.set(key, entry);
      }
    }
    cards.unshift(...additions);
    return additions.length;
  }

  function searchWords(cards, query) {
    query = core.wordKey(query);
    return cards.filter((card) => core.wordKey(card.term).includes(query) || core.wordKey(card.meaning || "").includes(query));
  }

  function editWord(cards, previous, raw, now = Date.now() / 1000) {
    const row = core.normalizeWord(raw);
    if (!row) throw new Error("请输入英文单词或短语。");
    const key = core.wordKey(row.term);
    const index = previous === null ? -1 : cards.findIndex((card) => core.wordKey(card.term) === previous);
    if (cards.some((card, i) => i !== index && core.wordKey(card.term) === key)) {
      throw new Error("生词本已有这个词，可搜索并编辑现有词条。");
    }
    if (previous !== null && index < 0) throw new Error("该词条已移除，请新建词条。");
    if (index < 0) cards.unshift({ ...row, stage: 0, due: 0, reviewed_at: 0, updated_at: now });
    else cards[index] = { ...cards[index], ...row, updated_at: now };
  }

  function deleteWord(cards, key) {
    const index = cards.findIndex((card) => core.wordKey(card.term) === key);
    return index >= 0 ? cards.splice(index, 1)[0] : null;
  }

  function accuracy(value) { return value === null ? "—" : value + "%"; }

  class VocabularyPage {
    constructor(api) {
      this.api = api;
      this.escape = api.escape;
      this.device = replicaId();
      this.root = null;
      this.mode = "flash";
      this.quick = null;
      this.listenOnly = false;
      this.source = null;
      this.chapter = 1;
      this.flashIndex = 0;
      this.flashRows = [];
      this.revealed = false;
      this.fullRound = [];
      this.round = null;
      this.timer = null;
      this.speedTimer = null;
      this.slotNodes = null;
      this.slotWord = "";
      this.slotMask = "";
      this.slotHidden = null;
      this._peeking = false;
      this.notification = "";
      this.restoreToken = 0;
      this.backgrounded = document.hidden;
      this.library = false;
      this.libraryQuery = "";
      this.libraryPage = 0;
      this.libraryPaper = "";
      this.practicePaper = "";
      this.editing = null;
      this.audio = new window.VerbaPronunciation((text) => {
        const status = this.el("vocab-audio-status");
        if (status) status.textContent = text;
      });
      document.addEventListener("keydown", (event) => this.keydown(event));
      document.addEventListener("keyup", (event) => { if (event.key === "Tab") this.peek(false); });
      window.addEventListener("blur", () => this.suspend());
      window.addEventListener("focus", () => this.resume());
      window.addEventListener("pagehide", () => this.suspend());
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) this.suspend();
        else if (document.hasFocus()) this.resume();
      });
    }

    get snapshot() { return this.api.snapshot(); }
    get study() { return this.snapshot.vocab_study || (this.snapshot.vocab_study = scores.normalize({})); }
    get id() { return this.source ? this.source.book.id : scores.PERSONAL_BOOK; }

    el(id) { return this.root && this.root.querySelector("#" + id); }
    setting(key) { return scores.setting(this.study, key); }

    save() {
      try {
        this.api.save();
        return true;
      } catch {
        this.notice("本机存储空间不足，最新学习记录暂存在当前页面。");
        return false;
      }
    }

    notice(text) {
      this.notification = text;
      const info = this.el("vocab-notice");
      if (info) info.textContent = text;
      else this.api.toast(text);
    }

    leave() {
      if (!this.root) return;
      this.restoreToken += 1;
      this.parkRound();
      this.audio.releaseKeySounds();
      this.notification = "";
      this.library = false;
      this.root = null;
    }

    parkRound() {
      clearTimeout(this.timer);
      this.stopSpeedTimer();
      if (this.round) this.round.pause();
      if (this.round && this.round.phase === "wrong") this.round.retry();
      if (this.round && this.round.phase === "correct") this.round.advance();
      this.record();
      this.audio.stop();
      this.audio.stopKeySounds();
      this.peek(false);
    }

    suspend() {
      this.backgrounded = true;
      this.stopSpeedTimer();
      if (this.round) this.round.pause();
      if (this.root) this.record();
      this.peek(false);
    }

    resume() {
      if (document.hidden) return;
      this.backgrounded = false;
      if (this.root && !this.library && this.round) {
        this.round.resume();
        if (this.round.current && this.el("vocab-speed-bar")) this.startSpeedTimer();
      }
    }

    startSpeedTimer() {
      this.stopSpeedTimer();
      this.updateSpeedBar();
      this.speedTimer = setInterval(() => this.updateSpeedBar(), 1000);
    }

    stopSpeedTimer() {
      if (this.speedTimer !== null) {
        clearInterval(this.speedTimer);
        this.speedTimer = null;
      }
    }

    updateSpeedBar() {
      const bar = this.el("vocab-speed-bar");
      if (!bar || !this.round || !this.round.current) {
        this.stopSpeedTimer();
        return;
      }
      const metrics = this.round.metrics();
      const s = core.score(metrics);
      const sec = Math.floor(metrics.elapsed_ms / 1000);
      const mm = String(Math.floor(sec / 60)).padStart(2, "0");
      const ss = String(sec % 60).padStart(2, "0");
      const text = `用时 ${mm}:${ss} · ${s.wpm} WPM · 正确率 ${accuracy(s.accuracy)}`;
      if (bar.textContent !== text) bar.textContent = text;
    }

    async restoreOnEntry() {
      const id = this.setting("active_book");
      if (!id || this.source || this.library) return;
      const token = ++this.restoreToken;
      let source;
      try { source = await restoreCachedBook(id, this.study); } catch {}
      if (!this.root || this.restoreToken !== token || this.setting("active_book") !== id) return;
      if (!source) {
        this.notice("上次使用的词书在本机尚未缓存，已打开生词本。");
        return;
      }
      this.finishRound();
      this.source = source;
      this.chapter = Math.min(core.chapterCount(source.words), scores.book(this.study, id).chapter || 1);
      this.resetSource();
    }

    due() {
      const now = Date.now() / 1000;
      return this.snapshot.vocabulary.filter((card) => Number(card.due || 0) <= now);
    }

    personalPool() {
      if (this.practicePaper) return this.paperRows(this.practicePaper);
      const due = this.due();
      return due.length ? due : this.snapshot.vocabulary;
    }

    paperRows(key) {
      return this.snapshot.vocabulary.filter((card) => !key || card.contexts?.some((row) => row.paper_key === key));
    }

    renderPaperFilter() {
      const root = this.el("vocab-paper-filter");
      if (!root) return;
      const papers = new Map();
      for (const card of this.snapshot.vocabulary) {
        for (const { paper_key, title } of card.contexts || []) {
          if (!papers.has(paper_key) || papers.get(paper_key) === paper_key) {
            papers.set(paper_key, title || paper_key);
          }
        }
      }
      const stateKey = this.library ? "libraryPaper" : "practicePaper";
      if (!papers.has(this[stateKey])) this[stateKey] = "";
      root.hidden = !papers.size;
      if (!papers.size) {
        root.replaceChildren();
        return;
      }
      const options = Array.from(papers).sort((a, b) => a[1].localeCompare(b[1], "zh-CN") || a[0].localeCompare(b[0]));
      const titleCounts = new Map();
      for (const [, title] of options) titleCounts.set(title, (titleCounts.get(title) || 0) + 1);
      root.innerHTML = `<select id="vocab-paper" class="select-control" aria-label="真题卷面">
        <option value="">全部卷面</option>${options.map(([key, title]) =>
          `<option value="${this.escape(key)}">${this.escape(titleCounts.get(title) > 1 ? title + " · " + key : title)}</option>`).join("")}
        </select><button id="vocab-practice-paper" class="btn-quiet" type="button">专练本卷生词</button>
        ${this.library ? "" : this.exportMenu("vocab-paper-export")}`;
      const select = this.el("vocab-paper");
      const action = this.el("vocab-practice-paper");
      select.value = this[stateKey];
      action.hidden = !select.value;
      const exportSelect = this.el("vocab-paper-export");
      if (exportSelect) {
        exportSelect.hidden = !select.value;
        this.bindExport(exportSelect, () => this.paperRows(select.value), () => select.value);
      }
      select.onchange = () => {
        this[stateKey] = select.value;
        action.hidden = !select.value;
        if (exportSelect) exportSelect.hidden = !select.value;
        if (this.library) {
          this.libraryPage = 0;
          this.renderLibraryRows();
        } else if (this.isQuick()) {
          this.resetQuick();
          this.renderQuick();
          this.nextAudio();
        } else if (this.mode === "flash") {
          this.flashIndex = 0;
          this.revealed = false;
          this.renderFlash();
          this.nextAudio();
        } else {
          this.startTyping();
        }
      };
      action.onclick = () => {
        this.practicePaper = select.value;
        this.library = false;
        this.flashIndex = 0;
        this.setMode(this.mode === "dictation" ? "dictation" : "spelling", this.paperRows(select.value).slice(0, core.CHAPTER_SIZE));
      };
    }

    chapterRows() {
      return core.chapterWords(this.source.words, this.chapter);
    }

    current() {
      if (this.isQuick()) return this.quick?.rows[this.quick.index];
      if (this.mode !== "flash") return this.round && this.round.current;
      const pool = this.source ? this.flashRows : this.personalPool();
      if (!this.source && this.flashIndex >= pool.length) this.flashIndex = 0;
      return pool[this.flashIndex];
    }

    render(root) {
      const entering = !this.root;
      this.root = root;
      if (entering) {
        if (this.source && this.id !== this.setting("active_book")) {
          this.finishRound();
          this.source = null;
          this.flashIndex = 0;
          this.revealed = false;
        }
        if (document.hasFocus()) this.resume();
        this.restoreOnEntry();
      }
      if (this.source) {
        const saved = Math.min(core.chapterCount(this.source.words), scores.book(this.study, this.id).chapter || 1);
        if (saved !== this.chapter) {
          this.changeChapter(saved);
          return;
        }
      }
      const flash = this.mode === "flash" || this.isQuick();
      root.innerHTML = `
        <div class="vocab-workspace">
          <div class="page-header">
            <div>
              <div class="vocab-title-row">
                <h1 class="page-title">拾词温故</h1>
                <button class="btn-secondary" type="button" data-zen-toggle aria-pressed="${document.documentElement.hasAttribute("data-zen")}">${document.documentElement.hasAttribute("data-zen") ? "退出沉浸" : "沉浸书斋"}</button>
              </div>
              <p class="page-sub" id="vocab-personal-count">待复习 ${this.due().length} 词 · 生词本 ${this.snapshot.vocabulary.length} 词</p>
            </div>
            <div class="row">
              <button class="btn-quiet" id="vocab-errorbook-open">错词集中营</button>
              ${this.source ? "" : `<button class="btn-quiet" id="vocab-library-open">${this.library ? "返回练习" : "生词本管理"}</button>`}
              <button class="btn-secondary" id="vocab-directory-open">精选词库</button>
            </div>
          </div>
          ${this.library ? this.libraryMarkup() : `
          <div class="card vocab-controls">
            <div class="row space-between">
              <div class="row vocab-modes" role="group" aria-label="词汇练习模式">
                ${MODES.map(([key, name]) => `<button class="${this.mode === key ? "btn-primary" : "btn-secondary"}" data-vocab-mode="${key}" aria-pressed="${this.mode === key}">${name}</button>`).join("")}
              </div>
              <label class="vocab-inline">发音
                <select class="select-control" id="vocab-accent"><option value="us">美音</option><option value="uk">英音</option></select>
              </label>
            </div>
            <div class="row space-between vocab-options-row">
              ${this.mode === "dictation" ? `<label class="vocab-inline">默写档位 <select class="select-control" id="vocab-mask">
                ${Object.entries(core.MASKS).map(([value, name]) => `<option value="${value}">${name}</option>`).join("")}
              </select></label>` : ""}
              ${flash ? "" : `<label class="vocab-inline">循环 <select class="select-control" id="vocab-loop">
                ${LOOP_OPTIONS.map(([value, name]) => `<option value="${value}">${name}</option>`).join("")}
              </select></label>`}
              <details id="vocab-options">
                <summary>练习设置</summary>
                <div class="vocab-preferences">
                  ${OPTIONS.map(([key, name]) => `<label><input type="checkbox" data-vocab-setting="${key}" ${this.setting(key) ? "checked" : ""}> ${name}</label>`).join("")}
                  <label class="vocab-inline">按键音色 <select class="select-control" id="vocab-sound-style">
                    <option value="mechanical">清脆机械</option><option value="soft">柔和木质</option>
                  </select></label>
                  <label class="vocab-inline">按键音量 <input class="input-control vocab-sound-volume"
                    id="vocab-sound-volume" type="number" min="0" max="100" step="1"> %</label>
                  <label class="vocab-inline">每日词汇目标 <input class="input-control vocab-sound-volume"
                    id="vocab-daily-goal" type="number" min="5" max="200" step="1"> 词</label>
                </div>
              </details>
              ${flash ? "" : '<button id="vocab-restart" class="btn-quiet">重新开始本轮</button>'}
            </div>
            ${this.source ? "" : '<div id="vocab-paper-filter" class="row vocab-paper-filter" hidden></div>'}
          </div>
          ${this.source ? this.chapterMarkup() : flash ? this.addMarkup() : ""}
          <div id="vocab-exercise-page"></div>
          ${!this.source && !flash ? this.addMarkup() : ""}`}
          <p id="vocab-notice" class="muted" role="status">${this.escape(this.notification)}</p>
          <dialog id="vocab-directory" aria-labelledby="vocab-directory-title" class="vocab-directory"></dialog>
          <dialog id="vocab-wordlist" aria-labelledby="vocab-wordlist-title" class="vocab-directory vocab-sheet"></dialog>
          <dialog id="vocab-errorbook" aria-labelledby="vocab-errorbook-title" class="vocab-directory vocab-sheet"></dialog>
        </div>`;
      this.el("vocab-directory-open").onclick = () => this.openDirectory();
      this.el("vocab-errorbook-open").onclick = () => this.openErrorBook();
      const library = this.el("vocab-library-open");
      if (library) library.onclick = () => this.toggleLibrary();
      this.renderPaperFilter();
      if (this.library) {
        this.bindLibrary();
        return;
      }
      root.querySelectorAll("[data-vocab-mode]").forEach((button) => {
        button.onclick = () => this.setMode(button.dataset.vocabMode);
      });
      const accent = this.el("vocab-accent");
      accent.value = this.setting("accent");
      accent.onchange = () => {
        scores.setSetting(this.study, "accent", accent.value);
        this.audio.stop();
        this.save();
      };
      const mask = this.el("vocab-mask");
      if (mask) {
        mask.value = this.setting("mask");
        mask.onchange = () => {
          scores.setSetting(this.study, "mask", mask.value);
          this.save();
          this.refreshTyping();
          const input = this.el("vocab-input");
          if (input) input.focus({ preventScroll: true });
        };
      }
      const loopSelect = this.el("vocab-loop");
      if (loopSelect) {
        loopSelect.value = String(this.setting("loop_times"));
        loopSelect.onchange = () => {
          const times = Number(loopSelect.value);
          scores.setSetting(this.study, "loop_times", times);
          if (this.round) this.round.setLoopTimes(times);
          this.save();
          this.refreshTyping();
          const input = this.el("vocab-input");
          if (input) input.focus({ preventScroll: true });
        };
      }
      root.querySelectorAll("[data-vocab-setting]").forEach((input) => {
        input.onchange = () => {
          const key = input.dataset.vocabSetting;
          scores.setSetting(this.study, key, input.checked);
          if (this.round) this.round.ignoreCase = this.setting("ignore_case");
          if (!this.setting("peek")) this.peek(false);
          const peek = this.el("vocab-peek-button");
          if (peek) peek.hidden = !this.peekAvailable();
          if (key === "repeat_audio" || key === "auto_read") this.audio.stop();
          if (key === "key_sound" || key === "error_sound") this.prepareKeySounds();
          this.save();
          if (key === "dictation_show_phonetics") this.refreshTyping();
          if (key === "dictation_cloze" && this.round?.current) {
            this.renderTypingContext(this.round.current);
            this.refreshTyping();
          }
        };
      });
      for (const [id, key, numeric] of [
        ["vocab-sound-style", "key_sound_style", false], ["vocab-sound-volume", "key_sound_volume", true],
        ["vocab-daily-goal", "daily_goal", true],
      ]) {
        const control = this.el(id);
        control.value = this.setting(key);
        control.onchange = () => {
          if (control.value && control.validity.valid) {
            scores.setSetting(this.study, key, numeric ? Number(control.value) : control.value);
            if (key !== "daily_goal") this.prepareKeySounds();
            this.save();
          }
          control.value = this.setting(key);
        };
      }
      if (this.source) this.bindChapter();
      else this.el("vocab-add").onsubmit = (event) => {
        event.preventDefault();
        const row = core.normalizeWord({ term: this.el("new-word-input").value, meaning: this.el("new-meaning-input").value });
        if (!row) {
          this.notice("请输入一条英文单词或短语。");
          return;
        }
        this.collect([row], "已收入生词本");
        this.el("vocab-add").reset();
        this.refreshPersonal(true);
      };
      if (this.isQuick()) this.renderQuick();
      else if (flash) this.renderFlash();
      else {
        this.el("vocab-restart").onclick = () => this.restartRound();
        if (this.round) this.renderTyping();
        else this.startTyping();
      }
      if (entering) this.nextAudio();
    }

    addMarkup() {
      return `<form class="card vocab-add" id="vocab-add">
        <input id="new-word-input" class="input-control" aria-label="英文单词或短语" required maxlength="160" placeholder="英文单词或短语" />
        <input id="new-meaning-input" class="input-control" aria-label="中文释义（可选）" maxlength="3000" placeholder="中文释义（可选）" />
        <button id="add-word-btn" type="submit" class="btn-secondary">收入生词本</button>
      </form>`;
    }

    toggleLibrary() {
      this.restoreToken += 1;
      if (!this.library) this.parkRound();
      this.library = !this.library;
      this.notification = "";
      if (!this.library) this.resume();
      this.render(this.root);
      if (this.library) this.el("vocab-library-search").focus({ preventScroll: true });
    }

    libraryMarkup() {
      return `<section class="card vocab-library" aria-labelledby="vocab-library-title">
        <h2 class="card-title" id="vocab-library-title">生词本管理</h2>
        <div class="row vocab-library-tools">
          <input id="vocab-library-search" type="search" class="input-control" aria-label="搜索生词本" placeholder="搜索英文或中文释义" />
          <button id="vocab-library-import" class="btn-secondary">导入词表</button>
          <button id="vocab-library-export" class="btn-quiet">导出 TSV</button>
          ${this.exportMenu("vocab-library-formats")}
          <input type="file" id="vocab-library-file" accept=".txt,.tsv,.csv,.json" hidden />
        </div>
        <div id="vocab-paper-filter" class="row vocab-paper-filter" hidden></div>
        <form id="vocab-library-edit" class="vocab-add">
          <input id="vocab-edit-term" class="input-control" aria-label="编辑英文单词或短语" placeholder="英文单词或短语" required maxlength="160" />
          <textarea id="vocab-edit-meaning" class="input-control" aria-label="编辑中文释义" placeholder="中文释义（可选）" rows="1" maxlength="3000"></textarea>
          <div class="row">
            <button id="vocab-edit-save" class="btn-primary" type="submit">新增词条</button>
            <button id="vocab-edit-clear" class="btn-quiet" type="button" hidden>取消编辑</button>
          </div>
        </form>
        <ul class="vocab-library-results" id="vocab-library-results"></ul>
        <div class="row space-between" id="vocab-library-paging">
          <span id="vocab-library-count" class="muted" role="status"></span>
          <div class="row"><button class="btn-quiet" id="vocab-library-prev">上一页</button><button class="btn-quiet" id="vocab-library-next">下一页</button></div>
        </div>
      </section>`;
    }

    bindLibrary() {
      const search = this.el("vocab-library-search");
      search.value = this.libraryQuery;
      search.oninput = () => {
        this.libraryQuery = search.value;
        this.libraryPage = 0;
        this.renderLibraryRows();
      };
      this.el("vocab-library-prev").onclick = () => { this.libraryPage -= 1; this.renderLibraryRows(); };
      this.el("vocab-library-next").onclick = () => { this.libraryPage += 1; this.renderLibraryRows(); };
      this.el("vocab-edit-clear").onclick = () => this.loadEditor(null);
      this.el("vocab-library-edit").onsubmit = (event) => {
        event.preventDefault();
        try {
          editWord(this.snapshot.vocabulary, this.editing, {
            term: this.el("vocab-edit-term").value, meaning: this.el("vocab-edit-meaning").value,
          });
          this.wordsChanged("已保存词条。");
          this.loadEditor(null);
        } catch (error) {
          this.notice(error.message);
        }
      };
      this.el("vocab-library-results").onclick = (event) => {
        const button = event.target.closest("button[data-vocab-card]");
        if (!button) return;
        const key = button.dataset.vocabCard;
        const card = this.snapshot.vocabulary.find((row) => core.wordKey(row.term) === key);
        if (!card) return;
        if (button.dataset.action === "edit") {
          this.loadEditor(card);
          this.el("vocab-edit-term").focus();
        } else if (window.confirm("删除词卡「" + card.term + "」？")) {
          deleteWord(this.snapshot.vocabulary, key);
          if (this.editing === key) this.loadEditor(null);
          this.wordsChanged("已删除词条。");
        }
      };
      const fileInput = this.el("vocab-library-file");
      this.el("vocab-library-import").onclick = () => fileInput.click();
      fileInput.onchange = async () => {
        const file = fileInput.files[0];
        fileInput.value = "";
        if (!file) return;
        const library = this.el("vocab-library-edit");
        try {
          if (file.size > core.MAX_DICT_BYTES) throw new Error("词表文件超过 12 MiB。");
          const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
          const rows = core.parseWordList(text, file.name.split(".").pop().toLowerCase());
          if (!rows.some((row) => core.normalizeWord(row))) throw new Error("词表中没有可导入的英文词条。");
          if (this.el("vocab-library-edit") !== library) return;
          const count = addWords(this.snapshot.vocabulary, rows);
          this.wordsChanged("新增 " + count + " 个词，已有词卡的复习进度保留。");
        } catch (error) {
          if (this.el("vocab-library-edit") === library) this.notice(error.message);
        }
      };
      this.el("vocab-library-export").onclick = () => {
        const url = URL.createObjectURL(new Blob(["\uFEFF", core.wordListTsv(this.snapshot.vocabulary)],
          { type: "text/tab-separated-values;charset=utf-8" }));
        const link = document.createElement("a");
        link.href = url;
        link.download = "单词本.tsv";
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      };
      this.bindExport(this.el("vocab-library-formats"),
        () => searchWords(this.paperRows(this.libraryPaper), this.libraryQuery), () => this.libraryPaper);
      this.loadEditor(this.snapshot.vocabulary.find((row) => core.wordKey(row.term) === this.editing));
      this.renderLibraryRows();
    }

    exportMenu(id) {
      return `<select class="select-control vocab-export-format" id="${id}" aria-label="导出词汇格式">
        <option value="">导出词汇</option><option value="tsv">Anki TSV</option><option value="md">Markdown 速记单</option>
        </select>`;
    }

    bindExport(select, rows, paper = () => "") {
      select.onchange = () => {
        const format = select.value;
        select.value = "";
        if (!format) return;
        const chosen = rows().map((row) => scores.projectWord(this.study, row));
        if (!chosen.length) { this.api.toast("当前筛选没有可导出的词。"); return; }
        window.VerbaStudyTools.download(window.VerbaStudyTools.wordExport(chosen, format, paper()),
          "verba-folio-words." + format);
      };
    }

    loadEditor(card) {
      this.editing = card ? core.wordKey(card.term) : null;
      this.el("vocab-edit-term").value = card ? card.term : "";
      this.el("vocab-edit-meaning").value = card ? card.meaning || "" : "";
      this.el("vocab-edit-save").textContent = card ? "保存修改" : "新增词条";
      this.el("vocab-edit-clear").hidden = !card;
    }

    renderLibraryRows() {
      const rows = searchWords(this.paperRows(this.libraryPaper), this.libraryQuery);
      const pages = Math.max(1, Math.ceil(rows.length / LIBRARY_PAGE_SIZE));
      this.libraryPage = Math.max(0, Math.min(this.libraryPage, pages - 1));
      const offset = this.libraryPage * LIBRARY_PAGE_SIZE;
      const e = this.escape;
      const now = Date.now();
      this.el("vocab-library-results").innerHTML = rows.length ? rows.slice(offset, offset + LIBRARY_PAGE_SIZE).map((card) => {
        const due = Number(card.due || 0) * 1000;
        const when = due <= now ? "可复习" : new Date(due).toLocaleString("zh-CN", {
          year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
        });
        const wrong = scores.projectWord(this.study, card).wrong_count || 0;
        const key = e(core.wordKey(card.term));
        return `<li><div><strong>${e(card.term)}</strong><p>${e(card.meaning || "待补释义")}</p>
          <span class="muted">错 ${wrong} 次 · 下次复习 ${e(when)}</span></div>
          <div class="row"><button class="btn-quiet" data-action="edit" data-vocab-card="${key}">编辑</button>
          <button class="btn-quiet" data-action="delete" data-vocab-card="${key}">删除</button></div></li>`;
      }).join("") : '<li class="muted">没有匹配的词条。</li>';
      this.el("vocab-library-count").textContent = `共 ${rows.length} 词 · 第 ${this.libraryPage + 1} / ${pages} 页`;
      this.el("vocab-library-prev").disabled = this.libraryPage === 0;
      this.el("vocab-library-next").disabled = this.libraryPage >= pages - 1;
    }

    wordsChanged(message) {
      if (this.save()) this.notice(message);
      this.refreshPersonal(true);
    }

    chapterMarkup() {
      const count = core.chapterCount(this.source.words);
      return `<section class="card vocab-chapter" aria-label="当前词书">
        <div class="row space-between"><strong>${this.escape(this.source.book.name)}</strong><span id="vocab-chapter-info" class="muted"></span></div>
        <div class="row space-between vocab-chapter-row">
          <div class="row vocab-chapter-nav">
            <button class="btn-quiet" id="vocab-prev" ${this.chapter <= 1 ? "disabled" : ""}>上一章</button>
            <label class="vocab-inline">第 <input id="vocab-chapter-input" class="input-control" aria-label="章节号" type="number" min="1" max="${count}" value="${this.chapter}"> 章</label>
            <button class="btn-quiet" id="vocab-next" ${this.chapter >= count ? "disabled" : ""}>下一章</button>
          </div>
          <div class="row vocab-chapter-actions">
            <button id="vocab-chapter-errors" class="btn-quiet">练本章错词</button>
            <button id="vocab-chapter-collect" class="btn-secondary">整章收入生词本</button>
            <button id="vocab-personal" class="btn-quiet">返回生词本</button>
          </div>
        </div>
      </section>`;
    }

    bindChapter() {
      this.updateChapter();
      this.el("vocab-chapter-input").onchange = (event) => this.changeChapter(Number(event.target.value));
      this.el("vocab-prev").onclick = () => this.changeChapter(this.chapter - 1);
      this.el("vocab-next").onclick = () => this.changeChapter(this.chapter + 1);
      this.el("vocab-chapter-collect").onclick = () => this.collect(this.chapterRows(), "已将本章词条收入生词本");
      this.el("vocab-chapter-errors").onclick = () => {
        const errors = scores.book(this.study, this.id).wrong || {};
        const rows = this.chapterRows().filter((row) => contains(errors, core.wordKey(row.term)));
        if (rows.length) this.setMode(this.mode === "dictation" ? "dictation" : "spelling", rows);
      };
      this.el("vocab-personal").onclick = () => {
        this.restoreToken += 1;
        this.finishRound();
        this.source = null;
        scores.setSetting(this.study, "active_book", "");
        this.save();
        this.resetSource();
      };
    }

    updateChapter() {
      const label = this.el("vocab-chapter-info");
      if (!label) return;
      const book = scores.book(this.study, this.id);
      const learned = new Set(book.learned || []);
      const rows = this.chapterRows();
      const known = rows.filter((row) => learned.has(core.wordKey(row.term))).length;
      label.textContent = "共 " + core.chapterCount(this.source.words) + " 章 · 本章已学 " + known + " / " + rows.length + " 词";
      this.el("vocab-chapter-errors").disabled = !rows.some((row) => contains(book.wrong || {}, core.wordKey(row.term)));
    }

    changeChapter(number) {
      const count = core.chapterCount(this.source.words);
      if (!Number.isInteger(number) || number < 1 || number > count) {
        this.el("vocab-chapter-input").value = this.chapter;
        return;
      }
      this.finishRound();
      this.chapter = number;
      scores.setChapter(this.study, this.id, number);
      this.save();
      this.resetSource();
    }

    activateBook(book, result) {
      this.restoreToken += 1;
      this.finishRound();
      this.library = false;
      this.source = { book, words: result.words };
      this.chapter = Math.min(core.chapterCount(result.words), scores.book(this.study, this.id).chapter || 1);
      scores.setSetting(this.study, "active_book", this.id);
      this.save();
      this.resetSource();
      if (!result.cached) this.notice("本轮可练习。浏览器未能写入词书缓存。");
    }

    resetSource() {
      this.flashIndex = 0;
      this.revealed = false;
      this.notification = "";
      this.flashRows = this.source ? this.chapterRows() : [];
      if (this.source && this.setting("shuffle")) shuffle(this.flashRows);
      if (this.isQuick()) this.resetQuick();
      this.render(this.root);
      if (this.mode === "flash" || this.isQuick()) this.nextAudio();
    }

    async openDirectory() {
      this.restoreToken += 1;
      const dialog = this.el("vocab-directory");
      dialog.innerHTML = `
        <form method="dialog" class="row space-between"><h2 class="card-title" id="vocab-directory-title">精选词库</h2><button class="btn-quiet">关闭</button></form>
        <p class="muted">每章 20 词。打开时按需下载，缓存后可离线练习。</p>
        <label for="vocab-book-select">词书</label>
        <select id="vocab-book-select" class="select-control"><option>正在读取目录…</option></select>
        <p class="muted vocab-book-description" id="vocab-book-description"></p>
        <details><summary>自定义镜像</summary>
          <label for="vocab-mirror">目录 URL 或当前词书的 JSON 地址</label>
          <input id="vocab-mirror" class="input-control" maxlength="2048" placeholder="留空使用默认公开镜像" />
          <button id="vocab-mirror-save" class="btn-quiet">保存镜像地址</button>
        </details>
        <p class="muted" id="vocab-directory-status" role="status"></p>
        <div class="row vocab-directory-actions">
          <button class="btn-secondary" id="vocab-local-import">导入本地 JSON</button>
          <input type="file" accept=".json,application/json" id="vocab-local-file" hidden>
          <button class="btn-quiet" id="vocab-book-refresh" disabled>重新下载</button>
          <button class="btn-primary" id="vocab-book-load" disabled>打开词书</button>
        </div>`;
      window.VerbaExperience.openDialog(dialog, "#vocab-book-select");
      const find = (id) => dialog.querySelector("#" + id);
      const select = find("vocab-book-select");
      const open = find("vocab-book-load");
      const reload = find("vocab-book-refresh");
      const imported = find("vocab-local-import");
      const fileInput = find("vocab-local-file");
      const mirror = find("vocab-mirror");
      const status = find("vocab-directory-status");
      let savedMirror = readMirror(localStorage);
      mirror.value = savedMirror;
      const checkMirror = (opening) => {
        const { directory, single } = core.parseMirror(mirror.value);
        if (single) {
          if (opening) mirror.value = savedMirror;
          return single;
        }
        if (directory !== savedMirror) {
          localStorage.setItem(MIRROR_KEY, directory);
          savedMirror = directory;
        }
        return directory;
      };
      const books = new Map();
      let cached = new Set();
      let busy = false;
      const selected = () => books.get(select.value);
      const update = () => {
        const book = selected();
        open.disabled = busy || !book;
        reload.disabled = busy || !book || !book.url;
        imported.disabled = busy;
        select.disabled = busy || !books.size;
        const intro = book ? " · " + (book.description || "可在另一台设备导入同一份 JSON 继续学习。") : "";
        find("vocab-book-description").textContent = book
          ? book.length + " 个词条 · " + (cached.has(book.id) ? "本机可用" : "尚未缓存") + intro : "";
      };
      const load = async (action) => {
        if (busy) return;
        busy = true;
        update();
        status.textContent = "正在读取和校验词书…";
        try {
          const { book, result } = await action();
          if (!dialog.open || this.el("vocab-directory") !== dialog) return;
          if (!book.url) scores.registerLocal(this.study, book);
          dialog.close();
          this.activateBook(book, result);
        } catch (error) {
          status.textContent = error.message;
        } finally {
          busy = false;
          update();
        }
      };
      const download = (replace) => load(async () => {
        const book = selected();
        return { book, result: await dicts.openBook(book, book.url ? checkMirror(true) : "", replace) };
      });
      select.onchange = update;
      open.onclick = () => download(false);
      reload.onclick = () => download(true);
      imported.onclick = () => fileInput.click();
      find("vocab-mirror-save").onclick = () => {
        try {
          const value = checkMirror(false);
          status.textContent = value === savedMirror ? "目录镜像已保存。可重新下载已缓存的词书。"
            : "单文件地址只用于下一次打开所选词书。";
        } catch (error) {
          status.textContent = error.message;
        }
      };
      fileInput.onchange = () => {
        const file = fileInput.files[0];
        fileInput.value = "";
        if (!file) return;
        load(async () => {
          const result = await dicts.importFile(file);
          return { book: result.book, result };
        });
      };
      const [catalog, cachedIds] = await Promise.all([dicts.catalog().catch(() => null), dicts.cachedIds()]);
      if (!dialog.open || this.el("vocab-directory") !== dialog) return;
      cached = new Set(cachedIds);
      const local = Object.entries(this.study.book_progress).filter(([, book]) => book.local)
        .map(([id, book]) => ({ id, ...book.local, category: "本地词书" }));
      const groups = new Map();
      for (const book of [...(catalog || []), ...local]) {
        books.set(book.id, book);
        if (!groups.has(book.category)) groups.set(book.category, []);
        groups.get(book.category).push(book);
      }
      select.innerHTML = Array.from(groups, ([category, items]) =>
        `<optgroup label="${this.escape(category)}">${items.map((book) =>
          `<option value="${this.escape(book.id)}">${this.escape(book.name)}</option>`).join("")}</optgroup>`).join("");
      const preferred = this.source ? this.id : this.setting("active_book");
      if (books.has(preferred)) select.value = preferred;
      if (!catalog) status.textContent = "精选目录暂时无法读取，仍可导入本地 JSON。";
      update();
    }

    phonetics(card) {
      const phone = (value) => value ? "/" + this.escape(value.replace(/^\/+|\/+$/g, "")) + "/" : "—";
      return `美 ${phone(card.usphone)} <span aria-hidden="true">·</span> 英 ${phone(card.ukphone)}`;
    }

    cardContexts(card) {
      const rows = window.VerbaSync.wordContexts(card.contexts);
      return !this.source && this.practicePaper
        ? rows.sort((a, b) => Number(b.paper_key === this.practicePaper) - Number(a.paper_key === this.practicePaper))
        : rows;
    }

    contexts(card) {
      const rows = this.cardContexts(card);
      if (!rows.length) return "";
      return `<details class="vocab-context">
        <summary>查看真题来源</summary>
        ${rows.map((row) => {
          const paper = this.api.paperKnown ? this.api.paperKnown(row.paper_key)
            : window.VERBA_SAMPLE_PAPERS.some((paper) => paper.paper_key === row.paper_key);
          return `<blockquote><p>${this.escape(row.sentence)}</p><cite>${this.escape(row.title || row.paper_key)}</cite>
            ${paper ? `<button class="btn-quiet" data-vocab-paper="${this.escape(row.paper_key)}" data-vocab-question="${this.escape(row.uid)}">打开真题</button>` : ""}</blockquote>`;
        }).join("")}
      </details>`;
    }

    bindCardActions(card) {
      this.el("vocab-speak").onclick = () => this.speak();
      const ask = this.el("ask-word-ai");
      if (ask) ask.onclick = () => this.api.ask(card, this.cardContexts(card)[0]);
      const add = this.el("vocab-collect");
      if (add) add.onclick = () => this.collect([card], "已收入生词本");
      this.root.querySelectorAll("[data-vocab-paper]").forEach((button) => {
        button.onclick = () => this.api.openPaper(button.dataset.vocabPaper, button.dataset.vocabQuestion);
      });
    }

    collect(rows, message) {
      addWords(this.snapshot.vocabulary, rows);
      if (this.save()) this.notice(message);
      this.updatePersonalCount();
    }

    updatePersonalCount() {
      const count = this.el("vocab-personal-count");
      if (count) count.textContent = "待复习 " + this.due().length + " 词 · 生词本 " + this.snapshot.vocabulary.length + " 词";
    }

    refreshPersonal(changed = false) {
      this.updatePersonalCount();
      if (!this.source && this.root && !this.el("vocab-directory").open) {
        this.renderPaperFilter();
        if (changed) {
          this.finishRound();
          this.flashIndex = 0;
          this.revealed = false;
        }
        if (this.library) {
          this.renderLibraryRows();
          return;
        }
        if (this.isQuick()) {
          if (changed) this.resetQuick();
          this.renderQuick();
          this.nextAudio();
        } else if (this.mode === "flash") {
          this.renderFlash();
          this.nextAudio();
        } else if (!this.round || !this.round.cards.length) this.startTyping();
        else if (this.round.current) this.typingCard();
      }
    }

    isQuick(mode = this.mode) {
      return mode === "meaning" || mode === "quick-flash";
    }

    resetQuick(rows) {
      const source = rows || (this.source ? this.chapterRows() : this.personalPool().slice(0, core.CHAPTER_SIZE));
      this.quick = {
        rows: source.filter((row) => this.mode !== "meaning" || row.meaning?.trim()),
        index: 0, revealed: false, choices: null, feedback: "", wrong: [],
      };
    }

    renderQuick() {
      if (!this.quick) this.resetQuick();
      const round = this.quick;
      const stage = this.el("vocab-exercise-page");
      const card = this.current();
      const choosing = this.mode === "meaning";
      if (!card) {
        const nextChapter = this.source && this.chapter < core.chapterCount(this.source.words);
        const label = round.wrong.length ? "重练本轮错词" : nextChapter ? "继续下一章" : "继续下一轮";
        stage.innerHTML = `<div class="vocab-card"><p>${round.rows.length ? "本轮速刷已完成" : "当前没有可用的词卡"}</p>
          <p role="status">${this.escape(round.feedback)}</p>
          ${round.rows.length ? `<button id="quick-restart" class="btn-primary" data-vocab-report-primary>${label}</button>` : ""}</div>`;
        const primary = this.el("quick-restart");
        if (primary) primary.onclick = () => {
          if (!round.wrong.length && nextChapter) { this.changeChapter(this.chapter + 1); return; }
          this.resetQuick(round.wrong.length ? round.wrong : this.source ? undefined : this.nextPersonalRows(round.rows));
          this.renderQuick();
          this.nextAudio();
        };
        return;
      }
      const pool = this.source?.words || this.paperRows(this.practicePaper);
      if (choosing && !round.choices) round.choices = core.meaningChoices(card, pool);
      const hidden = choosing && this.listenOnly;
      const front = hidden ? "听发音，选择词义" : this.escape(card.term);
      const choices = choosing ? round.choices : ["认识", "模糊", "忘记"];
      const canGrade = choosing || round.revealed;
      const context = !choosing && round.revealed ? this.cardContexts(card)[0] : null;
      stage.innerHTML = `<section class="vocab-card quick-vocab" aria-label="${choosing ? "选义速刷" : "闪卡速刷"}">
        <div class="muted">${round.index + 1} / ${round.rows.length}</div>
        ${choosing ? `<label><input id="quick-listen" type="checkbox" ${hidden ? "checked" : ""}> 纯听音选义</label>` : ""}
        ${choosing ? `<div class="vocab-word">${front}</div>` :
          `<button id="quick-flip" class="quick-flip" aria-pressed="${round.revealed}">
            <span class="vocab-word">${front}</span><span>${round.revealed ? this.escape(card.meaning || "暂无释义") : "翻看释义"}</span></button>`}
        ${hidden ? "" : `<p class="muted vocab-phones">${this.phonetics(card)}</p>`}
        <button id="vocab-speak" class="btn-secondary">朗读</button>
        <div id="vocab-audio-status" class="muted" role="status"></div>
        ${context ? `<blockquote class="vocab-cloze">${this.escape(context.sentence)}</blockquote>` : ""}
        ${canGrade ? `<div class="quick-choices">${choices.map((text, index) => `<button class="btn-secondary" data-quick-grade="${index}">
          <kbd>${index + 1}</kbd> <span>${this.escape(text)}</span></button>`).join("")}</div>` : ""}
        <p class="quick-feedback" role="status">${this.escape(round.feedback)}</p>
      </section>`;
      const audio = this.el("quick-listen");
      if (audio) audio.onchange = () => { this.listenOnly = audio.checked; this.renderQuick(); this.nextAudio(); };
      const flip = this.el("quick-flip");
      if (flip) flip.onclick = () => this.flipQuick();
      for (const button of stage.querySelectorAll("[data-quick-grade]")) {
        button.onclick = () => this.gradeQuick(Number(button.dataset.quickGrade));
      }
      this.bindCardActions(card);
    }

    flipQuick() {
      if (this.mode !== "quick-flash" || !this.current()) return;
      this.quick.revealed = !this.quick.revealed;
      this.renderQuick();
      this.el("quick-flip")?.focus({ preventScroll: true });
    }

    gradeQuick(index) {
      const round = this.quick;
      const card = this.current();
      const choosing = this.mode === "meaning";
      if (!card || (choosing ? !round.choices?.[index] : !round.revealed || index > 2)) return;
      const grade = choosing ? (round.choices[index] === card.meaning.trim() ? "known" : "forgot")
        : ["known", "fuzzy", "forgot"][index];
      this.api.mergeSavedProgress();
      scores.record(this.study, this.device, this.id, card, grade === "known", "",
        { reviews: Number(grade === "known") }, undefined, grade === "forgot");
      const personal = this.snapshot.vocabulary.find((row) => core.wordKey(row.term) === core.wordKey(card.term));
      if (personal) {
        core.rateQuick(personal, grade, Date.now() / 1000);
        Object.assign(personal, scores.projectWord(this.study, personal));
      }
      if (grade === "forgot") round.wrong.push(card);
      round.index += 1;
      round.revealed = false;
      round.choices = null;
      round.feedback = grade === "forgot" ? "已记入错词 · " + (card.meaning || card.term) :
        grade === "known" ? "已计入今日温故" : "稍后再温故";
      this.save();
      this.updateChapter();
      this.renderQuick();
      this.nextAudio();
    }

    renderFlash() {
      const stage = this.el("vocab-exercise-page");
      const card = this.current();
      if (!card) {
        stage.innerHTML = this.source
          ? '<div class="vocab-card"><p>本章闪卡已完成。</p><button class="btn-primary" id="vocab-dictate">整章进入默写模式</button></div>'
          : '<div class="card"><p class="muted">可添加生词，或从精选词库开始。</p></div>';
        const dictate = this.el("vocab-dictate");
        if (dictate) dictate.onclick = () => this.setMode("dictation");
        return;
      }
      const due = this.due();
      const caption = this.source ? "本章闪卡" : this.practicePaper ? "本卷闪卡" : due.length ? "到期温故" : "自由翻阅";
      const count = this.source ? this.flashRows.length : this.personalPool().length;
      stage.innerHTML = `<div class="vocab-card">
        <div class="muted">${caption}（${this.flashIndex + 1} / ${count}）</div>
        <div class="vocab-word">${this.escape(card.term)}</div>
        <p class="muted vocab-phones">${this.phonetics(card)}</p>
        <div class="vocab-meaning">${this.revealed ? this.escape(card.meaning || "暂无释义") : "先回忆词义，再揭晓释义"}</div>
        <div class="row vocab-centered">
          <button id="vocab-speak" class="btn-secondary">朗读 · Ctrl+J</button>
          <button id="reveal-word-btn" class="btn-secondary">${this.revealed ? "隐藏释义" : "显示释义"}</button>
          ${this.source
            ? '<button class="btn-secondary rate-word" data-grade="1">还需复习</button><button class="btn-primary rate-word" data-grade="3">已掌握</button><button id="vocab-collect" class="btn-quiet">收入生词本</button>'
            : '<button class="btn-secondary rate-word" data-grade="1">生疏 · 明天</button><button class="btn-secondary rate-word" data-grade="2">模糊 · 3天</button><button class="btn-primary rate-word" data-grade="3">熟记 · 7天</button>'}
          <button id="ask-word-ai" class="btn-quiet">AI 辨析</button>
        </div>
        <div id="vocab-audio-status" class="muted" role="status"></div>
        ${this.contexts(card)}
      </div>`;
      this.el("reveal-word-btn").onclick = () => { this.revealed = !this.revealed; this.renderFlash(); };
      stage.querySelectorAll(".rate-word").forEach((button) => {
        button.onclick = () => {
          const grade = Number(button.dataset.grade);
          scores.record(this.study, this.device, this.id, card, Boolean(this.source && grade === 3), "", { reviews: 1 });
          if (this.source) {
            this.flashIndex += 1;
          } else {
            const now = Date.now() / 1000;
            card.due = now + [1, 3, 7][grade - 1] * 86400;
            card.stage = Math.min(4, Math.max(0, Number(card.stage) || 0) + (grade === 1 ? 0 : 1));
            card.reviewed_at = card.updated_at = now;
            if (this.practicePaper || !due.length) this.flashIndex += 1;
          }
          this.revealed = false;
          this.save();
          this.updateChapter();
          this.renderFlash();
          this.nextAudio();
        };
      });
      this.bindCardActions(card);
    }

    setMode(mode, rows, mastery = false) {
      if (this.mode === mode && !rows) return;
      const typing = (mode) => mode === "spelling" || mode === "dictation";
      const keepRound = !rows && typing(mode) && typing(this.mode) && this.round && this.round.current;
      if (!keepRound) this.finishRound();
      this.mode = mode;
      this.revealed = false;
      this.notification = "";
      if (mode === "flash" || this.isQuick(mode)) {
        if (this.isQuick(mode)) this.resetQuick(rows);
        this.render(this.root);
        this.nextAudio();
      } else {
        if (!keepRound) this.newRound(rows, false, mastery);
        this.render(this.root);
        const input = this.el("vocab-input");
        if (input) input.focus({ preventScroll: true });
        if (!keepRound) this.nextAudio();
      }
    }

    toggleDictation() {
      this.setMode(this.mode === "dictation" ? "spelling" : "dictation");
    }

    newRound(rows, wrongOnly, mastery = false) {
      const source = rows || (this.source ? this.chapterRows() : this.personalPool().slice(0, core.CHAPTER_SIZE));
      if (!wrongOnly) this.fullRound = source.slice();
      const ordered = !mastery && this.setting("shuffle") ? shuffle(source.slice()) : source;
      this.round = new core.SpellingRound(ordered, this.setting("ignore_case"), undefined, this.setting("loop_times"), mastery);
    }

    nextPersonalRows(rows) {
      const pool = this.personalPool();
      const previous = rows.map((row) => core.wordKey(row.term));
      const offset = pool.findIndex((row) => core.wordKey(row.term) === previous[previous.length - 1]) + 1;
      const remaining = [...pool.slice(offset), ...pool.slice(0, offset)];
      const used = new Set(previous);
      const wasUsed = (row) => used.has(core.wordKey(row.term));
      return [...remaining.filter((row) => !wasUsed(row)), ...remaining.filter(wasUsed)].slice(0, core.CHAPTER_SIZE);
    }

    continueRound() {
      this.startTyping(this.nextPersonalRows(this.fullRound));
    }

    startTyping(rows, wrongOnly, mastery = false) {
      this.finishRound();
      this.newRound(rows, wrongOnly, mastery);
      this.renderTyping();
      const input = this.el("vocab-input");
      if (input) input.focus({ preventScroll: true });
      this.nextAudio();
    }

    restartRound() {
      if (this.round?.mastery && this.round.current) {
        const pending = this.round.cards.map(({ row }) => row)
          .filter((row) => !this.study.cleared?.[core.wordKey(row.term)]?.value);
        this.startTyping(pending, false, true);
      } else {
        this.startTyping();
      }
    }

    finishRound() {
      clearTimeout(this.timer);
      this.stopSpeedTimer();
      this.record();
      this.round = null;
      this.peek(false);
      this.audio.stop();
      this.audio.stopKeySounds();
    }

    renderTyping() {
      const stage = this.el("vocab-exercise-page");
      const loop = this.el("vocab-loop");
      if (loop) loop.closest("label").hidden = Boolean(this.round.mastery && this.round.current);
      if (!this.round.current) {
        this.renderReport(stage);
        return;
      }
      stage.innerHTML = `<section class="vocab-card" aria-label="拼写区">
        <div class="vocab-card-top">
          <button type="button" class="vocab-neighbor-btn" id="vocab-prev-word" hidden></button>
          <p class="muted" id="vocab-typing-progress"></p>
          <button type="button" class="vocab-neighbor-btn" id="vocab-next-word" hidden></button>
        </div>
        <p class="vocab-meaning" id="vocab-typing-meaning"></p>
        <div class="vocab-phones-wrap"><p class="muted vocab-phones" id="vocab-typing-phones"></p></div>
        <div id="vocab-cloze" class="vocab-cloze" aria-label="真题挖空例句" hidden></div>
        <div class="vocab-slots" id="vocab-slots" aria-label="字母槽位"></div>
        <input id="vocab-input" class="input-control vocab-typing-input" aria-label="拼写输入" type="text"
          inputmode="text" autocomplete="off" autocorrect="off" autocapitalize="none" spellcheck="false" placeholder="在这里输入英文" />
        <p id="vocab-feedback" role="status"></p>
        <div class="row vocab-centered">
          <button id="vocab-speak" class="btn-secondary">朗读 · Ctrl+J</button>
          <button id="vocab-peek-button" class="btn-quiet">按住 Tab / 悬停偷看</button>
          <button id="vocab-wordlist-open" class="btn-quiet">本轮词表</button>
          ${this.source ? '<button id="vocab-collect" class="btn-quiet">收入生词本</button>' : ""}
          <button id="vocab-skip" class="btn-quiet">跳过</button>
          <button id="ask-word-ai" class="btn-quiet">AI 辨析</button>
        </div>
        <div class="vocab-speed-bar mono muted" id="vocab-speed-bar"></div>
        <div id="vocab-audio-status" class="muted" role="status"></div>
        <div id="vocab-typing-context"></div>
      </section>`;
      this.slotNodes = null;
      this.slotWord = "";
      this.slotMask = "";
      this.slotHidden = null;
      this._peeking = false;
      this.bindInput();
      const peek = this.el("vocab-peek-button");
      peek.onpointermove = (event) => {
        if (event.pointerType === "mouse" && (event.movementX || event.movementY)) this.peek(true);
      };
      peek.onpointerdown = (event) => {
        event.preventDefault();
        if (event.pointerType !== "mouse") peek.setPointerCapture(event.pointerId);
        this.peek(true);
      };
      peek.onpointerup = (event) => { if (event.pointerType !== "mouse") this.peek(false); };
      peek.onpointerleave = peek.onpointercancel = peek.onlostpointercapture = peek.onblur = () => this.peek(false);
      peek.onkeydown = (event) => { if (event.key === " " || event.key === "Enter") this.peek(true); };
      peek.onkeyup = (event) => { if (event.key === " " || event.key === "Enter") this.peek(false); };
      this.el("vocab-skip").onclick = () => this.advanceTyping(true);
      this.el("vocab-wordlist-open").onclick = () => this.openWordList();
      this.el("vocab-prev-word").onclick = () => { if (this.round && this.round.index > 0) this.jumpToWord(this.round.index - 1); };
      this.el("vocab-next-word").onclick = () => { if (this.round && this.round.index + 1 < this.round.cards.length) this.jumpToWord(this.round.index + 1); };
      this.typingCard();
      this.startSpeedTimer();
    }

    bindInput() {
      const field = this.el("vocab-input");
      let composing = false;
      let committed = "";
      field.addEventListener("compositionstart", () => { composing = true; });
      field.addEventListener("compositionupdate", (event) => {
        if (/[^\x00-\x7f]/.test(event.data || "")) this.imeHint();
      });
      field.addEventListener("compositionend", (event) => {
        composing = false;
        if (!this.round || field !== this.el("vocab-input")) return;
        committed = event.data || "";
        const typed = this.round.typed;
        const replaced = field.value === committed && committed.startsWith(typed);
        if (committed) this.type(replaced ? committed.slice(typed.length) : committed);
        setTimeout(() => { committed = ""; }, 0);
        this.syncInput();
      });
      field.onbeforeinput = (event) => {
        if (composing || event.isComposing) return;
        const kind = event.inputType || "";
        if (!event.cancelable) return;
        if (kind.startsWith("delete")) {
          event.preventDefault();
          this.backspace();
        } else if (["insertFromPaste", "insertFromDrop", "insertFromComposition"].includes(kind) ||
                   (committed && event.data === committed)) {
          event.preventDefault();
        } else if (event.data) {
          event.preventDefault();
          const typed = this.round.typed;
          const replacement = kind === "insertReplacementText" && event.data.startsWith(typed);
          this.type(replacement ? event.data.slice(typed.length) : event.data);
        }
      };
      field.oninput = (event) => {
        if (composing || event.isComposing) return;
        const kind = event.inputType || "";
        const typed = this.round.typed;
        if (kind.startsWith("delete") || (!kind && field.value.length < typed.length)) this.backspace();
        else if (!["insertFromPaste", "insertFromDrop", "insertFromComposition"].includes(kind) &&
                 (!committed || event.data !== committed)) {
          const data = field.value.startsWith(typed) ? field.value.slice(typed.length) : event.data || field.value;
          if (data) this.type(data);
        }
        this.syncInput();
      };
      field.onpaste = field.ondrop = (event) => event.preventDefault();
      field.onfocus = () => {
        this.syncInput();
        this.prepareKeySounds();
      };
      field.onpointerdown = () => this.prepareKeySounds();
      field.onkeydown = () => this.audio.unlockKeySounds();
      field.onblur = () => this.peek(false);
    }

    syncInput() {
      const field = this.el("vocab-input");
      if (!field || !this.round) return;
      const value = this.round.typed;
      if (field.value !== value) field.value = value;
      if (document.activeElement === field) field.setSelectionRange(value.length, value.length);
    }

    backspace() {
      if (!this.round) return;
      this.resume();
      this.round.backspace();
      this.syncInput();
      this.refreshTyping();
    }

    typingCard() {
      const current = this.round.current;
      this._peeking = false;
      this.slotNodes = null;
      this.el("vocab-typing-meaning").textContent = current.meaning || "暂无释义，可朗读单词。";
      this.el("vocab-typing-phones").innerHTML = this.phonetics(current);
      this.el("vocab-peek-button").hidden = !this.peekAvailable();
      this.el("vocab-audio-status").textContent = "";
      this.renderTypingContext(current);
      this.bindCardActions(current);
      this.syncInput();
      this.refreshTyping();
    }

    renderTypingContext(card) {
      const cloze = this.el("vocab-cloze");
      if (!cloze) return;
      const dictation = this.mode === "dictation";
      const contexts = dictation && this.setting("dictation_cloze") ? this.cardContexts(card) : [];
      const candidates = contexts.map(({ sentence }) => core.clozeParts(sentence.replace(/\s+/g, " "), card.term));
      const parts = candidates.find((candidate) => candidate.length > 1) || candidates[0];
      cloze.hidden = !parts;
      if (parts?.length > 1 && parts[0].length > 42) {
        const end = parts[0].slice(-42);
        parts[0] = "… " + end.slice(end.indexOf(" ") + 1);
      }
      cloze.innerHTML = parts ? parts.map((part, index) => index % 2
        ? `<span class="vocab-cloze-slot"><span class="vocab-cloze-blank">________</span><mark class="vocab-cloze-answer">${this.escape(part)}</mark></span>`
        : this.escape(part)).join("") : "";
      this.el("vocab-typing-context").innerHTML = parts ? "" : this.contexts(card);
    }

    refreshTyping(message) {
      const exercise = this.round;
      const slots = this.el("vocab-slots");
      if (!exercise || !slots) return;
      const mask = this.mode === "dictation" ? this.setting("mask") : "";
      const phones = this.el("vocab-typing-phones");
      const phonesHidden = !this.phonesVisible();
      if (phones.hidden !== phonesHidden) phones.hidden = phonesHidden;
      this.el("vocab-cloze").classList.toggle("revealed", this._peeking || exercise.phase === "correct");
      const answer = exercise.answer;
      if (!this.slotNodes || this.slotWord !== answer || this.slotMask !== mask || this.slotNodes.length !== answer.length) {
        this.slotWord = answer;
        this.slotMask = mask;
        this.slotHidden = core.maskedLetters(answer, mask);
        const frag = document.createDocumentFragment();
        this.slotNodes = Array.from(answer, () => {
          const span = document.createElement("span");
          span.className = "vocab-slot";
          frag.appendChild(span);
          return span;
        });
        slots.replaceChildren(frag);
      }
      const hidden = this.slotHidden;
      const typed = exercise.typed;
      const typedLen = typed.length;
      const badKey = exercise.badKey;
      for (let index = 0; index < answer.length; index += 1) {
        const node = this.slotNodes[index];
        let char = answer[index];
        let cls = "vocab-slot";
        if (index < typedLen) {
          char = typed[index];
          cls = "vocab-slot slot-typed";
        } else if (index === typedLen && badKey) {
          char = badKey;
          cls = "vocab-slot slot-wrong";
        } else if (hidden.has(index)) {
          if (this._peeking) cls = "vocab-slot slot-peek";
          else char = "_";
        }
        const display = char === " " ? "·" : char;
        if (node.className !== cls) node.className = cls;
        if (node.textContent !== display) node.textContent = display;
      }
      let loopSuffix = exercise.loopTimes === 0
        ? " · 无限循环 第 " + exercise.loopCount + " 遍"
        : exercise.loopTimes > 1 ? " · 第 " + exercise.loopCount + " / " + exercise.loopTimes + " 遍" : "";
      if (exercise.mastery) {
        loopSuffix = exercise.cleanStreak >= 2 ? " · 已攻克" : ` · 连续无错 ${exercise.cleanStreak}/2`;
      }
      const progressText = "本轮 " + exercise.index + " / " + exercise.cards.length +
        " · " + exercise.totals.errors + " 次错按" + loopSuffix;
      const progress = this.el("vocab-typing-progress");
      if (progress.textContent !== progressText) progress.textContent = progressText;
      const prevBtn = this.el("vocab-prev-word");
      if (prevBtn) {
        const prev = exercise.prevCard;
        prevBtn.hidden = !prev;
        if (prev) {
          const text = "← " + prev.term;
          if (prevBtn.textContent !== text) prevBtn.textContent = text;
          prevBtn.title = "跳回上一词：" + prev.term;
        }
      }
      const nextBtn = this.el("vocab-next-word");
      if (nextBtn) {
        const next = exercise.nextCard;
        nextBtn.hidden = !next;
        if (next) {
          const preview = this.mode === "dictation"
            ? ((next.meaning || "下一词").split(/[；;，,\n]/)[0].slice(0, 10) || "下一词")
            : next.term;
          const text = preview + " →";
          if (nextBtn.textContent !== text) nextBtn.textContent = text;
          nextBtn.title = this.mode === "dictation" ? "跳至下一词" : "跳至下一词：" + next.term;
        }
      }
      const feedbackText = message || ROUND_LABELS[exercise.phase];
      const feedback = this.el("vocab-feedback");
      if (feedback.textContent !== feedbackText) feedback.textContent = feedbackText;
      this.updateSpeedBar();
    }

    jumpToWord(index) {
      if (!this.round || !this.round.jump(index)) return;
      clearTimeout(this.timer);
      this.peek(false);
      this.typingCard();
      const input = this.el("vocab-input");
      if (input && !this.backgrounded) input.focus({ preventScroll: true });
      this.nextAudio();
    }

    openWordList() {
      const dialog = this.el("vocab-wordlist");
      if (!dialog || !this.round) return;
      const e = this.escape;
      const dictation = this.mode === "dictation";
      const rows = this.round.cards.map(({ row }, index) => {
        const isCurrent = index === this.round.index;
        const done = this.round.completed.has(index);
        const mistakes = this.round.mistakes.get(index);
        const wrongCount = mistakes ? Object.values(mistakes).reduce((sum, n) => sum + n, 0) : 0;
        const masked = dictation && !done;
        const badge = isCurrent ? '<span class="vocab-badge badge-active">当前</span>'
          : done ? '<span class="vocab-badge badge-done">已拼</span>' : "";
        const wrongBadge = wrongCount ? `<span class="vocab-badge badge-warn">错 ${wrongCount} 次</span>` : "";
        const termText = masked ? "••••••" : e(row.term);
        return `<li class="${isCurrent ? "is-current" : ""}">
          <div class="vocab-sheet-main">
            <div class="row vocab-sheet-title"><span class="mono muted">${index + 1}.</span><strong>${termText}</strong>${badge}${wrongBadge}</div>
            ${!masked && (row.usphone || row.ukphone) ? `<div class="muted vocab-sheet-phone">${this.phonetics(row)}</div>` : ""}
            <div class="muted">${e(row.meaning || "暂无释义")}</div>
          </div>
          <div class="row vocab-sheet-actions">
            <button type="button" class="btn-quiet" data-wl-speak="${index}">朗读</button>
            <button type="button" class="btn-secondary" data-wl-jump="${index}" ${isCurrent ? "disabled" : ""}>跳转</button>
          </div>
        </li>`;
      }).join("");
      dialog.innerHTML = `
        <form method="dialog" class="row space-between">
          <h2 class="card-title" id="vocab-wordlist-title">本轮词表（${this.round.cards.length} 词）</h2>
          <button class="btn-quiet">关闭</button>
        </form>
        ${dictation ? '<p class="muted">未拼完的词条已隐藏英文。</p>' : ""}
        <ul class="vocab-sheet-list">${rows}</ul>`;
      dialog.onclick = (event) => {
        const speakBtn = event.target.closest("[data-wl-speak]");
        if (speakBtn) {
          const item = this.round && this.round.cards[Number(speakBtn.dataset.wlSpeak)];
          if (item) this.audio.speak(item.row.term, this.setting("accent"), false);
          return;
        }
        const jumpBtn = event.target.closest("[data-wl-jump]");
        if (jumpBtn) {
          dialog.close();
          this.jumpToWord(Number(jumpBtn.dataset.wlJump));
        }
      };
      dialog.showModal();
    }

    openErrorBook(selected) {
      const dialog = this.el("vocab-errorbook");
      if (!dialog) return;
      const e = this.escape;
      const loaded = this.source ? { [this.id]: this.source.words } : {};
      const list = scores.errorWords(this.study, this.snapshot.vocabulary, loaded);
      const pending = list.filter((row) => !row.cleared);
      const labelKey = (char) => char === " " ? "空格" : e(char);
      const rows = list.length ? list.map((row, index) => {
        const pairs = Object.entries(row.letter_mistakes || {}).slice(0, 4)
          .map(([pair, hits]) => `${labelKey(pair[0])} → ${labelKey(pair[2])} ×${hits}`).join("，");
        return `<li>
          <div class="vocab-sheet-main">
            <div class="row vocab-sheet-title"><span class="mono muted">${index + 1}.</span><strong>${e(row.term)}</strong>
              <span class="vocab-badge ${row.cleared ? "" : "badge-warn"}">错 ${row.wrong_count} 次</span>
              ${row.cleared ? '<span class="vocab-badge badge-active">已攻克</span>' : ""}</div>
            <div class="muted">${e(row.meaning || "暂无释义")}</div>
            ${pairs ? `<div class="muted vocab-sheet-pairs">${pairs}</div>` : ""}
          </div>
          <div class="row vocab-sheet-actions">
            <button type="button" class="btn-quiet" data-eb-ai="${index}">AI 辨析</button>
            <button type="button" class="btn-quiet" data-eb-speak="${index}">朗读</button>
            <button type="button" class="btn-quiet" data-eb-toggle="${index}"
              aria-label="${row.cleared ? "恢复" : "移出"} ${e(row.term)}">${row.cleared ? "恢复" : "移出"}</button>
          </div>
        </li>`;
      }).join("") : '<li class="muted">目前没有错词记录，继续保持！</li>';
      dialog.innerHTML = `
        <form method="dialog" class="row space-between">
          <h2 class="card-title" id="vocab-errorbook-title">错词集中营（${pending.length} 待攻克）</h2>
          <button class="btn-quiet">关闭</button>
        </form>
        <div class="row space-between vocab-sheet-head">
          <p class="muted vocab-sheet-rule">专练中连续两遍无错按即可攻克。</p>
          ${this.exportMenu("vocab-errorbook-export")}
          <button type="button" id="vocab-errorbook-start" class="btn-primary" ${pending.length ? "" : "disabled"}>开始专练错词</button>
        </div>
        <ul class="vocab-sheet-list">${rows}</ul>`;
      const startBtn = dialog.querySelector("#vocab-errorbook-start");
      this.bindExport(dialog.querySelector("#vocab-errorbook-export"), () => list);
      dialog.querySelectorAll("[data-eb-ai]").forEach((button) => {
        button.onclick = () => {
          const row = list[Number(button.dataset.ebAi)];
          dialog.close();
          this.api.ask(row, this.cardContexts(row)[0]);
        };
      });
      if (startBtn) {
        startBtn.onclick = () => {
          dialog.close();
          const batch = pending.slice(0, core.CHAPTER_SIZE);
          this.library = false;
          this.setMode(this.mode === "dictation" ? "dictation" : "spelling", batch, true);
        };
      }
      dialog.onclick = (event) => {
        const speakBtn = event.target.closest("[data-eb-speak]");
        if (speakBtn) {
          const item = list[Number(speakBtn.dataset.ebSpeak)];
          if (item) this.audio.speak(item.term, this.setting("accent"), false);
        }
        const toggle = event.target.closest("[data-eb-toggle]");
        if (toggle) {
          const item = list[Number(toggle.dataset.ebToggle)];
          this.api.mergeSavedProgress();
          try {
            scores.setCleared(this.study, item.term, !item.cleared);
            this.save();
            this.openErrorBook(item.term);
          } catch (error) {
            this.api.toast(error.message);
          }
        }
      };
      if (!dialog.open) window.VerbaExperience.openDialog(dialog, "#vocab-errorbook-start:enabled, form button");
      if (selected) {
        const index = list.findIndex((row) => row.term === selected);
        dialog.querySelector(`[data-eb-toggle="${index}"]`)?.focus();
      }
    }

    imeHint() {
      if (this.round && this.round.phase === "typing") this.refreshTyping("请切换至英文输入法");
    }

    prepareKeySounds() {
      const enabled = this.setting("key_sound") || this.setting("error_sound");
      this.audio.prepareKeySounds(enabled ? this.setting("key_sound_volume") : 0);
    }

    type(text) {
      const exercise = this.round;
      if (!exercise || document.hidden) return;
      this.resume();
      const result = exercise.input(text);
      this.syncInput();
      if (result.type === "ime") {
        this.imeHint();
      } else if (result.type !== "ignored") {
        this.refreshTyping();
        if (result.type === "typing") {
          if (this.setting("key_sound")) this.audio.keyClick(this.setting("key_sound_style"), this.setting("key_sound_volume"));
        } else if (result.type === "wrong") {
          if (this.setting("error_sound")) this.audio.beep(this.setting("key_sound_volume"));
          this.record(result);
          this.updateChapter();
          this.timer = setTimeout(() => {
            if (this.round !== exercise) return;
            exercise.retry();
            this.syncInput();
            this.refreshTyping("请重新输入整词");
          }, core.WRONG_DELAY);
        } else if (result.type === "correct") {
          if (this.setting("key_sound")) this.audio.wordComplete(this.setting("key_sound_volume"));
          this.record(result);
          this.timer = setTimeout(() => {
            if (this.round === exercise) this.advanceTyping(false);
          }, core.CORRECT_DELAY);
        }
      }
    }

    record(outcome = {}) {
      if (!this.round) return;
      const row = this.round.current;
      const delta = this.round.takeDelta();
      if (!core.METRICS.some((key) => delta[key])) return;
      this.api.mergeSavedProgress();
      const correct = outcome.type === "correct";
      if (row && this.round.mastery) {
        const card = this.snapshot.vocabulary.find((card) => core.wordKey(card.term) === core.wordKey(row.term));
        scores.record(this.study, this.device, scores.PERSONAL_BOOK, card || { term: row.term }, false, outcome.pair, delta);
        if (correct && this.round.cleanStreak === 2) scores.setCleared(this.study, row.term, true);
      } else {
        scores.record(this.study, this.device, this.id, row, correct, outcome.pair, delta);
      }
      if (!this.source && row && !this.round.mastery && (correct || outcome.pair)) {
        const card = this.snapshot.vocabulary.find((card) => core.wordKey(card.term) === core.wordKey(row.term));
        if (card) {
          Object.assign(card, scores.projectWord(this.study, card));
          if ((correct && this.round.wordErrors < core.SRS_RESET_ERRORS) ||
              (outcome.pair && this.round.wordErrors === core.SRS_RESET_ERRORS)) {
            core.rateSpelling(card, correct, Date.now() / 1000);
          }
        }
      }
      this.save();
    }

    advanceTyping(skip) {
      clearTimeout(this.timer);
      this.peek(false);
      this.round.advance(skip);
      this.record();
      this.updateChapter();
      if (this.round.current) {
        this.typingCard();
        if (!this.backgrounded) this.el("vocab-input").focus({ preventScroll: true });
      } else {
        this.renderReport(this.el("vocab-exercise-page"));
      }
      this.nextAudio();
    }

    renderReport(stage) {
      this.stopSpeedTimer();
      const loop = this.el("vocab-loop");
      if (loop) loop.closest("label").hidden = false;
      const run = this.round;
      if (!run.cards.length) {
        stage.innerHTML = '<div class="card"><p class="muted">当前范围没有可拼写的单词。可添加生词或打开精选词库。</p></div>';
        return;
      }
      const metrics = run.metrics();
      const score = core.score(metrics);
      const seconds = Math.floor(metrics.elapsed_ms / 1000);
      const e = this.escape;
      const labelKey = (char) => char === " " ? "空格" : e(char);
      const retry = run.wrongWords.length > 0;
      const nextChapter = this.source && this.chapter < core.chapterCount(this.source.words);
      stage.innerHTML = `<section class="card vocab-report">
        <h2 class="card-title">${this.source ? "本章结算" : "本轮结算"}</h2>
        <div class="vocab-report-metrics">
          <div><strong>${accuracy(score.accuracy)}</strong><span>按键正确率</span></div>
          <div><strong>${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒</strong><span>总耗时</span></div>
          <div><strong>${score.wpm}</strong><span>WPM</span></div>
        </div>
        <p class="muted">拼对 ${metrics.words} 词 · 跳过 ${run.skipped} 词</p>
        <h3>${this.source ? "本章错词" : "本轮错词"}</h3>
        ${run.wrongDetails.length ? `<ul class="vocab-errors">${run.wrongDetails.map(({ row, count, letters }) =>
          `<li><strong>${e(row.term)}</strong> · ${count} 次<br><span class="muted">${Object.entries(letters).map(([pair, hits]) =>
            labelKey(pair[0]) + " → " + labelKey(pair[2]) + " ×" + hits).join("，")}</span></li>`).join("")}</ul>`
          : '<p class="muted">本轮没有错词。</p>'}
        <div class="row">
          ${retry ? '<button id="vocab-retry" class="btn-primary" data-vocab-report-primary>重练本轮错词</button>' : ""}
          <button id="vocab-dictate" class="btn-secondary">${this.source ? "整章" : "本组"}进入默写模式</button>
          <button id="${nextChapter ? "vocab-go-next" : "vocab-continue"}" class="${retry ? "btn-quiet" : "btn-primary"}"
            ${retry ? "" : "data-vocab-report-primary"}>${nextChapter ? "继续下一章" : "继续下一轮"}</button>
        </div>
      </section>`;
      const retryButton = this.el("vocab-retry");
      if (retryButton) retryButton.onclick = () => this.startTyping(run.wrongWords, true);
      this.el("vocab-dictate").onclick = () => this.setMode("dictation", this.source ? this.chapterRows() : this.fullRound);
      this.el(nextChapter ? "vocab-go-next" : "vocab-continue").onclick = () => {
        if (nextChapter) this.changeChapter(this.chapter + 1);
        else if (this.source) this.startTyping(this.chapterRows());
        else this.continueRound();
      };
    }

    peekAvailable() {
      return Boolean(this.mode === "dictation" && this.round && this.round.current && this.setting("peek"));
    }

    peek(value) {
      const visible = Boolean(value && this.peekAvailable());
      if (this._peeking === visible) return;
      this._peeking = visible;
      if (this.el("vocab-slots")) this.refreshTyping();
    }

    phonesVisible() {
      return this.mode !== "dictation" || this.setting("mask") !== "hideAll" ||
        this.setting("dictation_show_phonetics") || this._peeking;
    }

    keydown(event) {
      if (!this.root || this.library) return;
      if (document.querySelector("dialog[open]") || event.defaultPrevented) return;
      if (event.key === "Enter" && !event.isComposing && !event.altKey && !event.metaKey && !event.ctrlKey &&
          !event.target.closest?.("input, textarea, select, [contenteditable], button, a, summary")) {
        const primary = this.root.querySelector("[data-vocab-report-primary]");
        if (primary) {
          event.preventDefault();
          if (!event.repeat) primary.click();
          return;
        }
      }
      if (this.isQuick() && !event.isComposing && !event.altKey && !event.metaKey && !event.ctrlKey &&
          !event.target.closest?.("input, textarea, select, [contenteditable]")) {
        if (/^[1-4]$/.test(event.key)) {
          event.preventDefault();
          if (!event.repeat) this.gradeQuick(Number(event.key) - 1);
          return;
        }
        if (event.key === " " && this.mode === "quick-flash" && (!event.target.closest?.("button") ||
            event.target === this.el("quick-flip") || event.target.matches("[data-vocab-mode]"))) {
          event.preventDefault();
          if (!event.repeat) this.flipQuick();
          return;
        }
      }
      const input = this.el("vocab-input");
      if (event.target === input && event.key === "Tab" && !event.shiftKey && this.peekAvailable()) {
        event.preventDefault();
        if (!event.repeat) this.peek(true);
      } else if (event.target === input && event.key === "Backspace" && !event.isComposing) {
        event.preventDefault();
        this.backspace();
      } else if (event.target === input && event.key === "Escape") {
        this.peek(false);
        input.blur();
      } else if (event.ctrlKey && !event.shiftKey && !event.altKey && !event.metaKey) {
        const key = event.key.toLowerCase();
        if (key === "j" && this.current()) {
          event.preventDefault();
          if (!event.repeat) this.speak();
        } else if (key === "v" && (event.target === input || !event.target.closest ||
                   !event.target.closest("input, textarea, select, [contenteditable]"))) {
          event.preventDefault();
          if (!event.repeat) this.toggleDictation();
        }
      }
    }

    speak() {
      const card = this.current();
      const status = this.el("vocab-audio-status");
      if (status) status.textContent = "";
      if (card) this.audio.speak(card.term, this.setting("accent"), !this.isQuick() && this.setting("repeat_audio"));
    }

    nextAudio() {
      this.audio.stop();
      if (this.root && !this.backgrounded && !this.library && (this.setting("auto_read") || this.mode === "meaning" && this.listenOnly)) this.speak();
    }
  }

  window.VerbaVocabPage = { VocabularyPage, addWords, accuracy, replicaId, readMirror, restoreCachedBook, searchWords, editWord, deleteWord };
})();
