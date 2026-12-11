// Spelling and dictation view and input lifecycle.
(function (root) {
  "use strict";

  function methods({ core, scores, shuffle, accuracy, ROUND_LABELS }) {
    return {
      toggleDictation() {
        this.setMode(this.mode === "dictation" ? "spelling" : "dictation");
      },

      newRound(rows, wrongOnly, mastery = false) {
        const source = rows || (this.source ? this.chapterRows() : this.personalPool().slice(0, core.CHAPTER_SIZE));
        if (!wrongOnly) this.fullRound = source.slice();
        const ordered = !mastery && this.setting("shuffle") ? shuffle(source.slice()) : source;
        this.round = new core.SpellingRound(ordered, this.setting("ignore_case"), undefined, this.setting("loop_times"), mastery);
      },

      nextPersonalRows(rows) {
        const pool = this.personalPool();
        const previous = rows.map((row) => core.wordKey(row.term));
        const offset = pool.findIndex((row) => core.wordKey(row.term) === previous[previous.length - 1]) + 1;
        const remaining = [...pool.slice(offset), ...pool.slice(0, offset)];
        const used = new Set(previous);
        const wasUsed = (row) => used.has(core.wordKey(row.term));
        return [...remaining.filter((row) => !wasUsed(row)), ...remaining.filter(wasUsed)].slice(0, core.CHAPTER_SIZE);
      },

      continueRound() {
        this.startTyping(this.nextPersonalRows(this.fullRound));
      },

      startTyping(rows, wrongOnly, mastery = false) {
        this.finishRound();
        this.newRound(rows, wrongOnly, mastery);
        this.renderTyping();
        const input = this.el("vocab-input");
        if (input) input.focus({ preventScroll: true });
        this.nextAudio();
      },

      restartRound() {
        if (this.round?.mastery && this.round.current) {
          const pending = this.round.cards.map(({ row }) => row)
            .filter((row) => !this.study.cleared?.[core.wordKey(row.term)]?.value);
          this.startTyping(pending, false, true);
        } else {
          this.startTyping();
        }
      },

      finishRound() {
        clearTimeout(this.timer);
        this.stopSpeedTimer();
        this.record();
        this.round = null;
        this.peek(false);
        this.audio.stop();
        this.audio.stopKeySounds();
      },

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
          <p id="vocab-typing-diff" class="typing-diff" role="status" hidden></p>
          <div class="row vocab-centered">
            <button id="vocab-speak" class="btn-secondary">朗读 · Ctrl+J</button>
            <button id="vocab-speak-slow" class="btn-quiet" type="button">慢读单词 0.75×</button>
            <button id="vocab-sentence-play" class="btn-quiet" type="button" hidden>朗读原句 1×</button>
            <button id="vocab-sentence-slow" class="btn-quiet" type="button" hidden>慢读原句 0.75×</button>
            <button id="vocab-peek-button" class="btn-quiet">按住 Tab / 悬停偷看</button>
            <button id="vocab-wordlist-open" class="btn-quiet">本轮词表</button>
            ${this.source ? '<button id="vocab-collect" class="btn-quiet">收入生词本</button>' : ""}
            <button id="vocab-skip" class="btn-quiet">跳过</button>
            <button id="ask-word-ai" class="btn-quiet">AI 辨析</button>
          </div>
          <div class="vocab-speed-bar mono muted" id="vocab-speed-bar"></div>
          <div id="vocab-audio-status" class="muted" role="status"></div>
          <div id="vocab-typing-context"></div>
          <div class="similar-words" id="vocab-typing-similar"></div>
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
      },

      bindInput() {
        const field = this.el("vocab-input");
        let composing = false;
        let committed = "";
        field.addEventListener("compositionstart", () => { field.vocabComposing = composing = true; });
        field.addEventListener("compositionupdate", (event) => {
          if (/[^\x00-\x7f]/.test(event.data || "")) this.imeHint();
        });
        field.addEventListener("compositionend", (event) => {
          field.vocabComposing = composing = false;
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
        field.onkeydown = (event) => { if (!composing && !event.isComposing) this.audio.unlockKeySounds(); };
        field.onblur = () => { field.vocabComposing = composing = false; this.peek(false); };
      },

      syncInput() {
        const field = this.el("vocab-input");
        if (!field || !this.round) return;
        const value = this.round.typed;
        if (field.value !== value) field.value = value;
        if (document.activeElement === field) field.setSelectionRange(value.length, value.length);
      },

      backspace() {
        if (!this.round) return;
        this.resume();
        this.round.backspace();
        this.syncInput();
        this.refreshTyping();
      },

      typingCard() {
        const current = this.round.current;
        this._peeking = false;
        this.slotNodes = null;
        this.el("vocab-typing-meaning").textContent = current.meaning || "暂无释义，可朗读单词。";
        this.el("vocab-typing-phones").innerHTML = this.phonetics(current);
        this.el("vocab-peek-button").hidden = !this.peekAvailable();
        this.el("vocab-audio-status").textContent = "";
        const diff = this.el("vocab-typing-diff");
        diff.hidden = true;
        diff.replaceChildren();
        this.renderTypingContext(current);
        this.el("vocab-typing-similar").similarityCard = null;
        this.showSimilar(this.el("vocab-typing-similar"), null);
        this.bindCardActions(current);
        this.syncInput();
        this.refreshTyping();
      },

      renderTypingContext(card) {
        const cloze = this.el("vocab-cloze");
        if (!cloze) return;
        const dictation = this.mode === "dictation";
        const contexts = dictation && this.setting("dictation_cloze") ? this.cardContexts(card) : [];
        const candidates = contexts.map((row) => ({ row, parts: core.clozeParts(row.sentence.replace(/\s+/g, " "), card.term) }));
        const selected = candidates.find((candidate) => candidate.parts.length > 1) || candidates[0];
        const parts = selected?.parts;
        const sentence = selected?.row.sentence || this.cardContexts(card)[0]?.sentence;
        this.el("vocab-speak-slow").onclick = () => this.speak(0.75);
        for (const [id, rate] of [["vocab-sentence-play", 1], ["vocab-sentence-slow", 0.75]]) {
          const button = this.el(id);
          button.hidden = !sentence;
          button.onclick = sentence ? () => this.audio.speakSentence(sentence, this.setting("accent"), rate) : null;
        }
        cloze.hidden = !parts;
        if (parts?.length > 1 && parts[0].length > 42) {
          const end = parts[0].slice(-42);
          parts[0] = "… " + end.slice(end.indexOf(" ") + 1);
        }
        cloze.innerHTML = parts ? parts.map((part, index) => index % 2
          ? `<span class="vocab-cloze-slot"><span class="vocab-cloze-blank">________</span><mark class="vocab-cloze-answer">${this.escape(part)}</mark></span>`
          : this.escape(part)).join("") : "";
        this.el("vocab-typing-context").innerHTML = parts ? "" : this.contexts(card);
      },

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
      },

      jumpToWord(index) {
        if (!this.round || !this.round.jump(index)) return;
        clearTimeout(this.timer);
        this.peek(false);
        this.typingCard();
        const input = this.el("vocab-input");
        if (input && !this.backgrounded) input.focus({ preventScroll: true });
        this.nextAudio();
      },

      imeHint() {
        if (this.round && this.round.phase === "typing") this.refreshTyping("请切换至英文输入法");
      },

      prepareKeySounds() {
        const enabled = this.setting("key_sound") || this.setting("error_sound");
        this.audio.prepareKeySounds(enabled ? this.setting("key_sound_volume") : 0);
      },

      type(text) {
        const exercise = this.round;
        if (!exercise || document.hidden) return;
        this.resume();
        const before = exercise.typed;
        const result = exercise.input(text);
        this.syncInput();
        if (result.type === "ime") {
          this.imeHint();
        } else if (result.type !== "ignored") {
          this.refreshTyping();
          if (result.type === "typing") {
            if (this.setting("key_sound")) this.audio.keyClick(this.setting("key_sound_style"), this.setting("key_sound_volume"));
          } else if (result.type === "wrong") {
            const attempted = (before + text).slice(0, exercise.answer.length + 2);
            const display = this.el("vocab-typing-diff");
            const labels = { missing: "漏拼", extra: "多拼", replace: "替换", swap: "换位" };
            const changes = core.spellingDifference(exercise.answer, attempted, {
              ignoreCase: this.setting("ignore_case"), partial: attempted.length < exercise.answer.length,
            });
            display.innerHTML = changes.map(({ kind, expected, attempted }) => kind === "match"
              ? this.escape(expected)
              : `<span data-difference="${kind}">${labels[kind]} ${this.escape(attempted || "∅")} → ${this.escape(expected || "∅")}</span>`).join("");
            display.hidden = false;
            const comparison = this.el("vocab-typing-similar");
            if (this.mode === "dictation" && comparison && !comparison.similarityCard) {
              comparison.similarityCard = exercise.current;
              this.showSimilar(comparison, exercise.current);
            }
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
            this.el("vocab-typing-diff").hidden = true;
            if (this.setting("key_sound")) this.audio.wordComplete(this.setting("key_sound_volume"));
            this.record(result);
            this.timer = setTimeout(() => {
              if (this.round === exercise) this.advanceTyping(false);
            }, core.CORRECT_DELAY);
          }
        }
      },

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
      },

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
      },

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
      },

      peekAvailable() {
        return Boolean(this.mode === "dictation" && this.round && this.round.current && this.setting("peek"));
      },

      peek(value) {
        const visible = Boolean(value && this.peekAvailable());
        if (this._peeking === visible) return;
        this._peeking = visible;
        if (this.el("vocab-slots")) this.refreshTyping();
      },

      phonesVisible() {
        return this.mode !== "dictation" || this.setting("mask") !== "hideAll" ||
          this.setting("dictation_show_phonetics") || this._peeking;
      },

      keydown(event) {
        if (!this.root || this.library) return;
        if (document.querySelector("dialog[open]") || event.defaultPrevented || event.isComposing ||
            event.keyCode === 229 || event.target.vocabComposing) return;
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
      },
    };
  }

  root.VerbaVocabTyping = { methods };
})(typeof window === "undefined" ? globalThis : window);
