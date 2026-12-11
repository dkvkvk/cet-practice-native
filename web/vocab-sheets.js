// Bounded rendering for practice word lists and the error book.
(function (root) {
  "use strict";

  function sheetMarkup() {
    return `<input data-sheet-search type="search" class="input-control" aria-label="搜索词表" placeholder="搜索词表" hidden>
      <ul class="vocab-sheet-list"></ul>
      <div class="row" data-sheet-pager hidden>
        <button type="button" class="btn-quiet" data-sheet-prev>上一页</button>
        <output data-sheet-count></output>
        <button type="button" class="btn-quiet" data-sheet-next>下一页</button>
      </div>`;
  }

  function bindSheet(dialog, entries, draw, searchable, selected = -1, query = "") {
    const size = 30;
    const search = dialog.querySelector("[data-sheet-search]");
    const pager = dialog.querySelector("[data-sheet-pager]");
    const previous = dialog.querySelector("[data-sheet-prev]");
    const next = dialog.querySelector("[data-sheet-next]");
    const list = dialog.querySelector(".vocab-sheet-list");
    const items = entries.map((row, index) => ({ row, index, text: searchable(row, index).join(" ").toLowerCase() }));
    let matches, page = 0, timer;
    search.hidden = entries.length <= size;
    search.value = query || "";
    function paint() {
      const pages = Math.max(1, Math.ceil(matches.length / size));
      list.innerHTML = matches.slice(page * size, (page + 1) * size).map(({ row, index }) => draw(row, index)).join("")
        || '<li class="muted">没有匹配的词条。</li>';
      list.scrollTop = 0;
      pager.hidden = pages === 1;
      previous.disabled = page === 0;
      next.disabled = page + 1 >= pages;
      dialog.querySelector("[data-sheet-count]").textContent = (page + 1) + " / " + pages;
    }
    function filter(keepSelected = false) {
      const term = search.value.trim().toLowerCase();
      matches = term ? items.filter(({ text }) => text.includes(term)) : items;
      const position = keepSelected ? matches.findIndex(({ index }) => index === selected) : -1;
      page = Math.max(0, Math.floor(position / size));
      paint();
    }
    search.oninput = () => {
      clearTimeout(timer);
      timer = setTimeout(() => { if (search.isConnected) filter(); }, 170);
    };
    previous.onclick = () => { page--; paint(); };
    next.onclick = () => { page++; paint(); };
    filter(true);
  }

  function methods({ core, scores }) {
    return {
      openWordList() {
        const dialog = this.el("vocab-wordlist");
        if (!dialog || !this.round) return;
        const e = this.escape;
        const dictation = this.mode === "dictation";
        const list = this.round.cards;
        const renderRow = ({ row }, index) => {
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
        };
        dialog.innerHTML = `
          <form method="dialog" class="row space-between">
            <h2 class="card-title" id="vocab-wordlist-title">本轮词表（${this.round.cards.length} 词）</h2>
            <button class="btn-quiet">关闭</button>
          </form>
          ${dictation ? '<p class="muted">未拼完的词条已隐藏英文。</p>' : ""}
          ${sheetMarkup()}`;
        bindSheet(dialog, list, renderRow, ({ row }, index) =>
          [row.meaning, !dictation || this.round.completed.has(index) ? row.term : ""], this.round.index);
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
      },

      async showSimilar(container, card) {
        if (!container) return;
        container.replaceChildren();
        const query = {};
        container.similarityQuery = query;
        if (!card || !/^[a-z]{3,}$/i.test(card.term.trim())) return;
        const personal = this.personalIndex();
        personal.shape ||= core.shapeIndex(personal.cards);
        const local = core.similarWords(card.term, personal.shape);
        if (this.source) {
          this.source.shape ||= core.shapeIndex(this.source.words);
          local.push(...core.similarWords(card.term, this.source.shape));
        }
        const cached = await window.VerbaDicts.similarCachedTerms(card.term).catch(() => []);
        if (!container.isConnected || query !== container.similarityQuery) return;
        const similar = core.similarWords(card.term, [...local, ...cached]);
        if (!similar.length) return;
        const title = document.createElement("strong");
        title.textContent = "形近易混";
        const detail = document.createElement("div");
        detail.className = "similar-detail";
        detail.setAttribute("aria-live", "polite");
        const words = similar.map((row) => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "btn-quiet";
          button.textContent = row.term + (row.meaning ? " · " + Array.from(row.meaning).slice(0, 24).join("") : "");
          button.onclick = () => {
            detail.textContent = [card, row].map((item) => item.term + " · " + (item.meaning || "暂无释义")).join("\n");
          };
          return button;
        });
        const ask = document.createElement("button");
        ask.type = "button";
        ask.className = "btn-quiet";
        ask.textContent = "AI 辨析这组词";
        ask.onclick = () => {
          container.closest("dialog")?.close();
          this.api.askSimilar(card, similar);
        };
        container.append(title, ...words, ask, detail);
      },

      openErrorBook(selected) {
        const dialog = this.el("vocab-errorbook");
        if (!dialog) return;
        const e = this.escape;
        const loaded = this.source ? { [this.id]: this.source.words } : {};
        const list = scores.errorWords(this.study, this.snapshot.vocabulary, loaded);
        const pending = list.filter((row) => !row.cleared);
        const labelKey = (char) => char === " " ? "空格" : e(char);
        const query = dialog.open ? dialog.querySelector("[data-sheet-search]")?.value : "";
        const renderRow = (row, index) => {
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
              <button type="button" class="btn-quiet" data-eb-similar="${index}">形近易混</button>
              <button type="button" class="btn-quiet" data-eb-ai="${index}">AI 辨析</button>
              <button type="button" class="btn-quiet" data-eb-speak="${index}">朗读</button>
              <button type="button" class="btn-quiet" data-eb-toggle="${index}"
                aria-label="${row.cleared ? "恢复" : "移出"} ${e(row.term)}">${row.cleared ? "恢复" : "移出"}</button>
            </div>
          </li>`;
        };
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
          <div class="similar-words" data-eb-similar-output></div>
          ${sheetMarkup()}`;
        const startBtn = dialog.querySelector("#vocab-errorbook-start");
        this.bindExport(dialog.querySelector("#vocab-errorbook-export"), () => list);
        const selectedIndex = list.findIndex((row) => row.term === selected);
        bindSheet(dialog, list, renderRow, (row) => [row.term, row.meaning], selectedIndex, query);
        if (startBtn) {
          startBtn.onclick = () => {
            dialog.close();
            const batch = pending.slice(0, core.CHAPTER_SIZE);
            this.library = false;
            this.setMode(this.mode === "dictation" ? "dictation" : "spelling", batch, true);
          };
        }
        dialog.onclick = (event) => {
          const comparison = event.target.closest("[data-eb-similar]");
          if (comparison) {
            this.showSimilar(dialog.querySelector("[data-eb-similar-output]"), list[Number(comparison.dataset.ebSimilar)]);
            return;
          }
          const ai = event.target.closest("[data-eb-ai]");
          if (ai) {
            const row = list[Number(ai.dataset.ebAi)];
            dialog.close();
            this.api.ask(row, this.cardContexts(row)[0]);
            return;
          }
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
          dialog.querySelector(`[data-eb-toggle="${selectedIndex}"]`)?.focus();
        }
      },

    };
  }

  root.VerbaVocabSheets = { methods };
})(typeof window === "undefined" ? globalThis : window);
