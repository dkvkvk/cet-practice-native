// Dictionary selection and chapter controls.
(function (root) {
  "use strict";

  function methods({ core, scores, dicts, shuffle, readMirror, restoreCachedBook, MIRROR_KEY }) {
    return {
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
      },

      chapterRows() {
        return core.chapterWords(this.source.words, this.chapter);
      },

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
      },

      bindChapter() {
        this.updateChapter();
        this.el("vocab-chapter-input").onchange = (event) => this.changeChapter(Number(event.target.value));
        this.el("vocab-prev").onclick = () => this.changeChapter(this.chapter - 1);
        this.el("vocab-next").onclick = () => this.changeChapter(this.chapter + 1);
        this.el("vocab-chapter-collect").onclick = () => this.collect(this.chapterRows(), "已将本章词条收入生词本");
        this.el("vocab-chapter-errors").onclick = () => {
          const errors = scores.book(this.study, this.id).wrong || {};
          const rows = this.chapterRows().filter((row) => Object.hasOwn(errors, core.wordKey(row.term)));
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
      },

      updateChapter() {
        const label = this.el("vocab-chapter-info");
        if (!label) return;
        const book = scores.book(this.study, this.id);
        const learned = new Set(book.learned || []);
        const rows = this.chapterRows();
        const known = rows.filter((row) => learned.has(core.wordKey(row.term))).length;
        label.textContent = "共 " + core.chapterCount(this.source.words) + " 章 · 本章已学 " + known + " / " + rows.length + " 词";
        this.el("vocab-chapter-errors").disabled = !rows.some((row) => Object.hasOwn(book.wrong || {}, core.wordKey(row.term)));
      },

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
      },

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
      },

      resetSource() {
        this.flashIndex = 0;
        this.revealed = false;
        this.notification = "";
        this.flashRows = this.source ? this.chapterRows() : [];
        if (this.source && this.setting("shuffle")) shuffle(this.flashRows);
        if (this.isQuick()) this.resetQuick();
        this.render(this.root);
        if (this.mode === "flash" || this.isQuick()) this.nextAudio();
      },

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
          const result = await dicts.openBook(book, book.url ? checkMirror(true) : "", replace,
            ({ bytes, total, source }) => {
              const detail = total ? ` · ${Math.min(100, Math.round(bytes * 100 / total))}%`
                : bytes ? ` · 已收 ${Math.ceil(bytes / 1024)} KiB` : "";
              status.textContent = `正在加载词书${source > 1 ? " · 正在尝试备用来源" : ""}${detail}`;
            });
          return { book, result };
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
      },
    };
  }

  root.VerbaVocabBooks = { methods };
})(typeof window === "undefined" ? globalThis : window);
