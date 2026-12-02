// Native DOM interface for flashcards, the on-demand catalog and keyboard practice.
(function () {
  "use strict";

  const core = window.VerbaVocabCore;
  const scores = window.VerbaVocabStudy;
  const dicts = window.VerbaDicts;
  const MODES = [["flash", "闪卡回忆"], ["spelling", "拼写练习"], ["dictation", "默写模式"]];
  const OPTIONS = [
    ["auto_read", "自动朗读下一词"], ["repeat_audio", "循环朗读"], ["error_sound", "错误提示音"],
    ["peek", "按住 Tab 或悬停偷看"], ["ignore_case", "忽略大小写"], ["shuffle", "章内乱序"],
  ];
  const ROUND_LABELS = { typing: "", wrong: "按键有误，稍后请重输整词", correct: "拼写正确" };
  const contains = (map, key) => Object.prototype.hasOwnProperty.call(map, key);

  function shuffle(rows) {
    for (let i = rows.length - 1; i > 0; i -= 1) {
      const j = Math.floor(Math.random() * (i + 1));
      [rows[i], rows[j]] = [rows[j], rows[i]];
    }
    return rows;
  }

  function replicaId() {
    const bytes = crypto.getRandomValues(new Uint8Array(8));
    return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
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

  function accuracy(value) { return value === null ? "—" : value + "%"; }

  class VocabularyPage {
    constructor(api) {
      this.api = api;
      this.escape = api.escape;
      this.device = replicaId();
      this.root = null;
      this.mode = "flash";
      this.source = null;
      this.chapter = 1;
      this.flashIndex = 0;
      this.flashRows = [];
      this.revealed = false;
      this.fullRound = [];
      this.round = null;
      this.timer = null;
      this.notification = "";
      this.audio = new window.VerbaPronunciation((text) => {
        const status = this.el("vocab-audio-status");
        if (status) status.textContent = text;
      });
      document.addEventListener("keydown", (event) => this.keydown(event));
      document.addEventListener("keyup", (event) => { if (event.key === "Tab") this.peek(false); });
      window.addEventListener("blur", () => this.peek(false));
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
      clearTimeout(this.timer);
      if (this.round && this.round.phase === "wrong") this.round.retry();
      if (this.round && this.round.phase === "correct") this.round.advance();
      if (this.round) this.round.pause();
      this.record();
      this.audio.stop();
      this.peek(false);
      this.notification = "";
      this.root = null;
    }

    due() {
      const now = Date.now() / 1000;
      return this.snapshot.vocabulary.filter((card) => Number(card.due || 0) <= now);
    }

    personalPool() {
      const due = this.due();
      return due.length ? due : this.snapshot.vocabulary;
    }

    chapterRows() {
      return core.chapterWords(this.source.words, this.chapter);
    }

    current() {
      if (this.mode !== "flash") return this.round && this.round.current;
      const pool = this.source ? this.flashRows : this.personalPool();
      if (!this.source && this.flashIndex >= pool.length) this.flashIndex = 0;
      return pool[this.flashIndex];
    }

    render(root) {
      const entering = !this.root;
      this.root = root;
      if (this.round) this.round.resume();
      if (this.source) {
        const saved = Math.min(core.chapterCount(this.source.words), scores.book(this.study, this.id).chapter || 1);
        if (saved !== this.chapter) {
          this.changeChapter(saved);
          return;
        }
      }
      const flash = this.mode === "flash";
      root.innerHTML = `
        <div class="vocab-workspace">
          <div class="page-header">
            <div>
              <h1 class="page-title">拾词温故</h1>
              <p class="page-sub" id="vocab-personal-count">待复习 ${this.due().length} 词 · 生词本 ${this.snapshot.vocabulary.length} 词</p>
            </div>
            <button class="btn-secondary" id="vocab-directory-open">精选词库</button>
          </div>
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
              <details id="vocab-options">
                <summary>练习设置</summary>
                <div class="vocab-preferences">
                  ${OPTIONS.map(([key, name]) => `<label><input type="checkbox" data-vocab-setting="${key}" ${this.setting(key) ? "checked" : ""}> ${name}</label>`).join("")}
                </div>
              </details>
              ${flash ? "" : '<button id="vocab-restart" class="btn-quiet">重新开始本轮</button>'}
            </div>
          </div>
          ${this.source ? this.chapterMarkup() : this.addMarkup()}
          <div id="vocab-exercise-page"></div>
          <p id="vocab-notice" class="muted" role="status">${this.escape(this.notification)}</p>
          <dialog id="vocab-directory" aria-labelledby="vocab-directory-title" class="vocab-directory"></dialog>
        </div>`;
      this.el("vocab-directory-open").onclick = () => this.openDirectory();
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
      root.querySelectorAll("[data-vocab-setting]").forEach((input) => {
        input.onchange = () => {
          const key = input.dataset.vocabSetting;
          scores.setSetting(this.study, key, input.checked);
          if (this.round) this.round.ignoreCase = this.setting("ignore_case");
          if (!this.setting("peek")) this.peek(false);
          const peek = this.el("vocab-peek-button");
          if (peek) peek.hidden = !this.peekAvailable();
          if (key === "repeat_audio" || key === "auto_read") this.audio.stop();
          this.save();
        };
      });
      if (this.source) this.bindChapter();
      else this.el("vocab-add").onsubmit = (event) => {
        event.preventDefault();
        const row = core.normalizeWord({ term: this.el("new-word-input").value, meaning: this.el("new-meaning-input").value });
        if (!row) {
          this.notice("请输入一条英文单词或短语。");
          return;
        }
        this.collect([row], "已收入生词本");
        this.revealed = false;
        this.el("vocab-add").reset();
        if (flash) this.renderFlash();
      };
      if (flash) this.renderFlash();
      else {
        this.el("vocab-restart").onclick = () => this.startTyping();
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

    chapterMarkup() {
      const count = core.chapterCount(this.source.words);
      return `<section class="card vocab-chapter" aria-label="当前词书">
        <div class="row space-between"><strong>${this.escape(this.source.book.name)}</strong><span id="vocab-chapter-info" class="muted"></span></div>
        <div class="row space-between">
          <div class="row">
            <button class="btn-quiet" id="vocab-prev" ${this.chapter <= 1 ? "disabled" : ""}>上一章</button>
            <label class="vocab-inline">第 <input id="vocab-chapter-input" class="input-control" aria-label="章节号" type="number" min="1" max="${count}" value="${this.chapter}"> 章</label>
            <button class="btn-quiet" id="vocab-next" ${this.chapter >= count ? "disabled" : ""}>下一章</button>
          </div>
          <div class="row">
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
        if (rows.length) this.setMode(this.mode === "flash" ? "spelling" : this.mode, rows);
      };
      this.el("vocab-personal").onclick = () => {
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
      this.finishRound();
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
      this.render(this.root);
      if (this.mode === "flash") this.nextAudio();
    }

    async openDirectory() {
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
      dialog.showModal();
      const find = (id) => dialog.querySelector("#" + id);
      const select = find("vocab-book-select");
      const open = find("vocab-book-load");
      const reload = find("vocab-book-refresh");
      const imported = find("vocab-local-import");
      const fileInput = find("vocab-local-file");
      const mirror = find("vocab-mirror");
      const status = find("vocab-directory-status");
      const storageKey = "verba-folio-dictionary-mirror";
      try { mirror.value = localStorage.getItem(storageKey) || ""; } catch {}
      const checkMirror = () => {
        const value = mirror.value.trim();
        if (value) core.sourceUrls({ url: "https://example.com/dicts/wordbook.json" }, value);
        localStorage.setItem(storageKey, value);
        return value;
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
        return { book, result: await dicts.openBook(book, book.url ? checkMirror() : "", replace) };
      });
      select.onchange = update;
      open.onclick = () => download(false);
      reload.onclick = () => download(true);
      imported.onclick = () => fileInput.click();
      find("vocab-mirror-save").onclick = () => {
        try {
          checkMirror();
          status.textContent = "镜像地址已保存。可重新下载已缓存的词书。";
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

    contexts(card) {
      const rows = window.VerbaSync.wordContexts(card.contexts);
      if (!rows.length) return "";
      return `<details class="vocab-context">
        <summary>查看真题来源</summary>
        ${rows.map((row) => {
          const paper = window.VERBA_SAMPLE_PAPERS.find((paper) => paper.paper_key === row.paper_key);
          return `<blockquote><p>${this.escape(row.sentence)}</p><cite>${this.escape(row.title || row.paper_key)}</cite>
            ${paper ? `<button class="btn-quiet" data-vocab-paper="${this.escape(row.paper_key)}" data-vocab-question="${this.escape(row.uid)}">打开真题</button>` : ""}</blockquote>`;
        }).join("")}
      </details>`;
    }

    bindCardActions(card) {
      this.el("vocab-speak").onclick = () => this.speak();
      this.el("ask-word-ai").onclick = () => this.api.ask(card);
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

    refreshPersonal() {
      this.updatePersonalCount();
      if (!this.source && this.root && !this.el("vocab-directory").open) {
        if (this.mode === "flash") {
          this.renderFlash();
          this.nextAudio();
        } else if (!this.round.cards.length) this.startTyping();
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
      const caption = this.source ? "本章闪卡" : due.length ? "到期温故" : "自由翻阅";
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
          <button id="ask-word-ai" class="btn-quiet">问 AI 助记</button>
        </div>
        <div id="vocab-audio-status" class="muted" role="status"></div>
        ${this.contexts(card)}
      </div>`;
      this.el("reveal-word-btn").onclick = () => { this.revealed = !this.revealed; this.renderFlash(); };
      stage.querySelectorAll(".rate-word").forEach((button) => {
        button.onclick = () => {
          const grade = Number(button.dataset.grade);
          if (this.source) {
            if (grade === 3) scores.record(this.study, this.device, this.id, card, true);
            this.flashIndex += 1;
          } else {
            const now = Date.now() / 1000;
            card.due = now + [1, 3, 7][grade - 1] * 86400;
            card.stage = Math.min(4, Math.max(0, Number(card.stage) || 0) + (grade === 1 ? 0 : 1));
            card.reviewed_at = card.updated_at = now;
            if (!due.length) this.flashIndex += 1;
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

    setMode(mode, rows) {
      if (this.mode === mode && !rows) return;
      const keepRound = !rows && mode !== "flash" && this.mode !== "flash" && this.round && this.round.current;
      if (!keepRound) this.finishRound();
      this.mode = mode;
      this.revealed = false;
      this.notification = "";
      if (mode === "flash") {
        this.render(this.root);
        this.nextAudio();
      } else {
        if (!keepRound) this.newRound(rows);
        this.render(this.root);
        const input = this.el("vocab-input");
        if (input) input.focus({ preventScroll: true });
        if (!keepRound) this.nextAudio();
      }
    }

    toggleDictation() {
      this.setMode(this.mode === "dictation" ? "spelling" : "dictation");
    }

    newRound(rows, wrongOnly) {
      const source = rows || (this.source ? this.chapterRows() : this.personalPool().slice(0, core.CHAPTER_SIZE));
      if (!wrongOnly) this.fullRound = source.slice();
      const ordered = this.setting("shuffle") ? shuffle(source.slice()) : source;
      this.round = new core.SpellingRound(ordered, this.setting("ignore_case"));
    }

    startTyping(rows, wrongOnly) {
      this.finishRound();
      this.newRound(rows, wrongOnly);
      this.renderTyping();
      const input = this.el("vocab-input");
      if (input) input.focus({ preventScroll: true });
      this.nextAudio();
    }

    finishRound() {
      clearTimeout(this.timer);
      this.record();
      this.round = null;
      this.peek(false);
      this.audio.stop();
    }

    renderTyping() {
      const stage = this.el("vocab-exercise-page");
      if (!this.round.current) {
        this.renderReport(stage);
        return;
      }
      stage.innerHTML = `<section class="vocab-card" aria-label="拼写区">
        <p class="muted" id="vocab-typing-progress"></p>
        <p class="vocab-meaning" id="vocab-typing-meaning"></p>
        <p class="muted vocab-phones" id="vocab-typing-phones"></p>
        <div class="vocab-slots" id="vocab-slots" aria-label="字母槽位"></div>
        <p id="vocab-peek-original" class="vocab-peek-original mono" hidden></p>
        <input id="vocab-input" class="input-control vocab-typing-input" aria-label="拼写输入" type="text"
          inputmode="text" autocomplete="off" autocorrect="off" autocapitalize="none" spellcheck="false" placeholder="在这里输入英文" />
        <p id="vocab-feedback" role="status"></p>
        <div class="row vocab-centered">
          <button id="vocab-speak" class="btn-secondary">朗读 · Ctrl+J</button>
          <button id="vocab-peek-button" class="btn-quiet">按住 Tab / 悬停偷看</button>
          ${this.source ? '<button id="vocab-collect" class="btn-quiet">收入生词本</button>' : ""}
          <button id="vocab-skip" class="btn-quiet">跳过</button>
          <button id="ask-word-ai" class="btn-quiet">问 AI 助记</button>
        </div>
        <div id="vocab-audio-status" class="muted" role="status"></div>
        <div id="vocab-typing-context"></div>
      </section>`;
      this.bindInput();
      const peek = this.el("vocab-peek-button");
      peek.onpointerenter = () => this.peek(true);
      peek.onpointerdown = () => this.peek(true);
      peek.onpointerup = (event) => { if (event.pointerType !== "mouse") this.peek(false); };
      peek.onpointerleave = peek.onpointercancel = peek.onblur = () => this.peek(false);
      peek.onkeydown = (event) => { if (event.key === " " || event.key === "Enter") this.peek(true); };
      peek.onkeyup = (event) => { if (event.key === " " || event.key === "Enter") this.peek(false); };
      this.el("vocab-skip").onclick = () => this.advanceTyping(true);
      this.typingCard();
    }

    bindInput() {
      const field = this.el("vocab-input");
      let composing = false;
      field.oncompositionstart = () => { composing = true; this.imeHint(); };
      field.oncompositionend = (event) => {
        composing = false;
        field.value = "";
        if (event.data) this.type(event.data);
      };
      field.onbeforeinput = (event) => {
        if (composing || event.isComposing) return;
        if (event.inputType === "insertFromComposition") {
          if (event.cancelable) event.preventDefault();
          return;
        }
        if (!event.cancelable) return;
        if (event.inputType.startsWith("delete")) {
          event.preventDefault();
          this.round.backspace();
          this.refreshTyping();
        } else if (event.data || event.inputType === "insertFromPaste") {
          event.preventDefault();
          if (event.inputType !== "insertFromPaste") this.type(event.data);
        }
      };
      field.oninput = (event) => {
        if (composing || event.isComposing) return;
        const data = field.value;
        field.value = "";
        if (data && event.inputType !== "insertFromComposition") this.type(data);
      };
      field.onpaste = field.ondrop = (event) => event.preventDefault();
      field.onblur = () => this.peek(false);
    }

    typingCard() {
      const current = this.round.current;
      this.el("vocab-typing-meaning").textContent = current.meaning || "暂无释义，可朗读单词。";
      this.el("vocab-typing-phones").innerHTML = this.phonetics(current);
      this.el("vocab-peek-button").hidden = !this.peekAvailable();
      this.el("vocab-audio-status").textContent = "";
      this.el("vocab-typing-context").innerHTML = this.contexts(current);
      this.bindCardActions(current);
      this.refreshTyping();
    }

    refreshTyping(message) {
      const exercise = this.round;
      const slots = this.el("vocab-slots");
      if (!exercise || !slots) return;
      const mask = this.mode === "dictation" ? this.setting("mask") : "";
      const hidden = core.maskedLetters(exercise.answer, mask);
      this.el("vocab-typing-phones").hidden = mask === "hideAll" && this.el("vocab-peek-original").hidden;
      const letters = Array.from(exercise.answer, (char, index) => {
        let style = "";
        if (index < exercise.typed.length) {
          char = exercise.typed[index];
          style = "slot-typed";
        } else if (index === exercise.typed.length && exercise.badKey) {
          char = exercise.badKey;
          style = "slot-wrong";
        } else if (hidden.has(index)) {
          char = "_";
        }
        return `<span class="vocab-slot ${style}">${char === " " ? "·" : this.escape(char)}</span>`;
      });
      slots.innerHTML = letters.join("");
      this.el("vocab-typing-progress").textContent = "本轮 " + exercise.index + " / " + exercise.cards.length +
        " · " + exercise.totals.errors + " 次错按";
      this.el("vocab-feedback").textContent = message || ROUND_LABELS[exercise.phase];
    }

    imeHint() {
      if (this.round && this.round.phase === "typing") this.refreshTyping("请切换至英文输入法");
    }

    type(key) {
      const exercise = this.round;
      const result = exercise.input(key);
      if (result.type === "ime") {
        this.imeHint();
      } else if (result.type !== "ignored") {
        this.refreshTyping();
        if (result.type === "wrong") {
          if (this.setting("error_sound")) this.audio.beep();
          this.record(result);
          this.updateChapter();
          this.timer = setTimeout(() => {
            if (this.round !== exercise) return;
            exercise.retry();
            this.refreshTyping("请重新输入整词");
          }, core.WRONG_DELAY);
        } else if (result.type === "correct") {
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
      const correct = outcome.type === "correct";
      scores.record(this.study, this.device, this.id, row, correct, outcome.pair, delta);
      if (!this.source && row && (correct || outcome.pair)) {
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
        this.el("vocab-input").focus({ preventScroll: true });
      } else {
        this.renderReport(this.el("vocab-exercise-page"));
      }
      this.nextAudio();
    }

    renderReport(stage) {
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
          <button id="vocab-retry" class="btn-primary" ${run.wrongWords.length ? "" : "disabled"}>仅用本${this.source ? "章" : "轮"}错词重练</button>
          <button id="vocab-dictate" class="btn-secondary">${this.source ? "整章" : "本组"}进入默写模式</button>
          ${this.source && this.chapter < core.chapterCount(this.source.words) ? '<button id="vocab-go-next" class="btn-quiet">练习下一章</button>' : ""}
        </div>
      </section>`;
      this.el("vocab-retry").onclick = () => this.startTyping(run.wrongWords, true);
      this.el("vocab-dictate").onclick = () => this.setMode("dictation", this.source ? this.chapterRows() : this.fullRound);
      const next = this.el("vocab-go-next");
      if (next) next.onclick = () => this.changeChapter(this.chapter + 1);
    }

    peekAvailable() {
      return Boolean(this.mode === "dictation" && this.round && this.round.current && this.setting("peek"));
    }

    peek(value) {
      const text = this.el("vocab-peek-original");
      if (!text) return;
      const visible = value && this.peekAvailable();
      text.hidden = !visible;
      text.textContent = visible ? this.round.current.term : "";
      this.el("vocab-typing-phones").hidden = this.mode === "dictation" && this.setting("mask") === "hideAll" && !visible;
    }

    keydown(event) {
      if (!this.root || this.el("vocab-directory").open) return;
      const input = this.el("vocab-input");
      if (event.target === input && event.key === "Tab" && !event.shiftKey && this.peekAvailable()) {
        event.preventDefault();
        this.peek(true);
      } else if (event.target === input && event.key === "Backspace" && !event.isComposing) {
        event.preventDefault();
        this.round.backspace();
        this.refreshTyping();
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
      if (card) this.audio.speak(card.term, this.setting("accent"), this.setting("repeat_audio"));
    }

    nextAudio() {
      this.audio.stop();
      if (this.root && this.setting("auto_read")) this.speak();
    }
  }

  window.VerbaVocabPage = { VocabularyPage, addWords, accuracy };
})();
