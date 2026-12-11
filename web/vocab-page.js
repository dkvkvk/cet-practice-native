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

  function searchWords(cards, query, tag = "") {
    query = core.wordKey(query);
    return core.filterByTag(cards, tag).filter((card) => core.wordKey(card.term).includes(query) || core.wordKey(card.meaning || "").includes(query));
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
    else cards[index] = { ...cards[index], ...row, updated_at: Math.max(now, (cards[index].updated_at || 0) + .001) };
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
      this.libraryTag = "";
      this.practiceTag = "";
      this.selectedWords = new Set();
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
      clearTimeout(this.librarySearchTimer);
      this.parkRound();
      this.audio.clearPreload();
      this.audio.releaseKeySounds();
      this.notification = "";
      this.library = false;
      this.libraryIndex = null;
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
      this.audio.stop();
      this.audio.clearPreload();
      this.audio.stopKeySounds();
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
      if (this.speedTimer !== null) return;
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

    due() {
      const now = Date.now() / 1000;
      return this.snapshot.vocabulary.filter((card) => Number(card.due || 0) <= now);
    }

    personalPool() {
      if (this.practicePaper || this.practiceTag) return core.filterByTag(this.paperRows(this.practicePaper), this.practiceTag);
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
        this.practiceTag = "";
        this.library = false;
        this.flashIndex = 0;
        this.setMode(this.mode === "dictation" ? "dictation" : "spelling", this.paperRows(select.value).slice(0, core.CHAPTER_SIZE));
      };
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
            ${this.practiceTag && !this.source ? `<button type="button" class="btn-quiet" id="vocab-clear-tag">取消标签 · ${this.escape(this.practiceTag)}</button>` : ""}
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
      const clearTag = this.el("vocab-clear-tag");
      if (clearTag) clearTag.onclick = () => {
        this.practiceTag = "";
        this.setMode(this.mode, this.personalPool().slice(0, core.CHAPTER_SIZE));
      };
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

    wordsChanged(message) {
      this.libraryIndex = null;
      if (this.save()) this.notice(message);
      this.refreshPersonal(true);
    }

    phonetics(card) {
      const phone = (value) => value ? "/" + this.escape(value.replace(/^\/+|\/+$/g, "")) + "/" : "—";
      return `美 ${phone(card.usphone)} <span aria-hidden="true">·</span> 英 ${phone(card.ukphone)}`;
    }

    cardContexts(card) {
      const personal = this.source && this.snapshot.vocabulary.find((row) => core.wordKey(row.term) === core.wordKey(card.term));
      const rows = window.VerbaSync.wordContexts(card.contexts, personal?.contexts);
      const priority = (row) => 2 * Number(row.paper_key === this.practicePaper) +
        Number(core.clozeParts(row.sentence, card.term).length > 1);
      return rows.map((row) => [row, priority(row)]).sort((a, b) => b[1] - a[1]).map(([row]) => row);
    }

    contexts(card) {
      const rows = this.cardContexts(card);
      if (!rows.length) return "";
      return `<details class="vocab-context"${this.mode === "flash" && this.revealed ? " open" : ""}>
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
      this.libraryIndex = null;
      addWords(this.snapshot.vocabulary, rows);
      if (this.save()) this.notice(message);
      this.updatePersonalCount();
    }

    updatePersonalCount() {
      const count = this.el("vocab-personal-count");
      if (count) count.textContent = "待复习 " + this.due().length + " 词 · 生词本 " + this.snapshot.vocabulary.length + " 词";
    }

    refreshPersonal(changed = false) {
      this.libraryIndex = null;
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

    speak(rate = 1) {
      const card = this.current();
      const status = this.el("vocab-audio-status");
      if (status) status.textContent = "";
      if (!card) return;
      const accent = this.setting("accent");
      this.audio.speak(card.term, accent, rate === 1 && !this.isQuick() && this.setting("repeat_audio"), rate);
      const next = this.isQuick() ? this.quick?.rows[this.quick.index + 1] : this.mode === "flash"
        ? (this.source ? this.flashRows : this.personalPool())[this.flashIndex + 1] : this.round?.nextCard;
      this.audio.preload(next?.term || "", accent);
    }

    nextAudio() {
      this.audio.stop();
      const auto = this.setting("auto_read") || this.mode === "meaning" && this.listenOnly;
      if (!this.root || this.backgrounded || this.library) this.audio.clearPreload();
      else if (auto) this.speak();
      else this.audio.keepPreload(this.current()?.term || "", this.setting("accent"));
    }
  }

  Object.assign(VocabularyPage.prototype,
    window.VerbaVocabBooks.methods({ core, scores, dicts, shuffle, readMirror, restoreCachedBook, MIRROR_KEY }),
    window.VerbaVocabTyping.methods({ core, scores, shuffle, accuracy, ROUND_LABELS }),
    window.VerbaVocabLibrary.methods({ core, scores, addWords, editWord, deleteWord, LIBRARY_PAGE_SIZE }),
    window.VerbaVocabQuick.methods({ core, scores }),
    window.VerbaVocabSheets.methods({ core, scores }));

  window.VerbaVocabPage = { VocabularyPage, addWords, accuracy, replicaId, readMirror, restoreCachedBook, searchWords, editWord, deleteWord };
})();
