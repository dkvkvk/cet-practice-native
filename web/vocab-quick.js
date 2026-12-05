// Vocabulary quick implementation.
(function (root) {
  "use strict";
  function methods({ core, scores }) {
    return {
      isQuick(mode = this.mode) {
        return mode === "meaning" || mode === "quick-flash";
      },

      resetQuick(rows) {
        const source = rows || (this.source ? this.chapterRows() : this.personalPool().slice(0, core.CHAPTER_SIZE));
        this.quick = {
          rows: source.filter((row) => this.mode !== "meaning" || row.meaning?.trim()),
          index: 0, revealed: false, choices: null, feedback: "", wrong: [],
        };
      },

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
            <p role="status">${this.escape(round.feedback)}</p><div class="similar-words" data-quick-similar></div>
            ${round.rows.length ? `<button id="quick-restart" class="btn-primary" data-vocab-report-primary>${label}</button>` : ""}</div>`;
          this.showSimilar(stage.querySelector("[data-quick-similar]"), round.similarCard);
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
          <p class="quick-feedback" role="status">${this.escape(round.feedback)}</p><div class="similar-words" data-quick-similar></div>
        </section>`;
        const audio = this.el("quick-listen");
        if (audio) audio.onchange = () => { this.listenOnly = audio.checked; this.renderQuick(); this.nextAudio(); };
        const flip = this.el("quick-flip");
        if (flip) flip.onclick = () => this.flipQuick();
        for (const button of stage.querySelectorAll("[data-quick-grade]")) {
          button.onclick = () => this.gradeQuick(Number(button.dataset.quickGrade));
        }
        this.bindCardActions(card);
        this.showSimilar(stage.querySelector("[data-quick-similar]"), round.similarCard);
      },

      flipQuick() {
        if (this.mode !== "quick-flash" || !this.current()) return;
        this.quick.revealed = !this.quick.revealed;
        this.renderQuick();
        this.el("quick-flip")?.focus({ preventScroll: true });
      },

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
        round.similarCard = grade === "forgot" ? card : null;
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
      },
    };
  }
  root.VerbaVocabQuick = { methods };
})(typeof window === "undefined" ? globalThis : window);
