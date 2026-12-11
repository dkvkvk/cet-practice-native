// Selection, local dictionary lookup and highlight actions share the workbench collector.
(function (root) {
  "use strict";

  function bind(root, paper, { state, tools, collectorSpeech, skills, study, saveState, showToast, sync, mergeSavedProgress, openHighlight }) {
    const panel = root.querySelector("#workbench-collector");
    const meaning = panel.querySelector("input");
    let current = null;
    let frame = 0;
    const hide = () => { current = null; panel.hidden = true; };
    const highlights = window.VerbaHighlights.bind(root, paper, {
      rows: () => state.webRecords.highlights,
      commit: (row) => {
        mergeSavedProgress();
        state.webRecords.highlights = sync.mergeHighlights(state.webRecords.highlights, [row]);
        try { saveState(); } catch (error) { showToast("标注暂存在当前页面：" + error.message); }
      },
      download: tools.download,
      hideCollector: hide,
      openHighlight,
    });
    const collect = () => {
      if (!panel.isConnected || document.querySelector("dialog[open]")) return;
      const selection = window.getSelection();
      if (!selection.rangeCount || selection.isCollapsed) {
        if (!panel.contains(document.activeElement)) hide();
        return;
      }
      const range = selection.getRangeAt(0);
      const element = (node) => node.nodeType === Node.TEXT_NODE ? node.parentElement : node;
      const source = element(range.startContainer).closest("[data-word-source]");
      const text = range.toString();
      const term = text.replace(/\s+/g, " ").trim();
      if (!source || !root.contains(source) || !source.contains(element(range.endContainer)) || !term) { hide(); return; }
      const lookup = /^[A-Za-z][A-Za-z0-9'’ -]{0,159}$/.test(term);
      const target = source.dataset.highlightTarget;
      const highlightable = Boolean(target && text.length <= 8000 && !/[\uD800-\uDFFF]/u.test(text));
      if (!lookup && !highlightable) { hide(); return; }
      const leading = range.cloneRange();
      leading.selectNodeContents(source);
      leading.setEnd(range.startContainer, range.startOffset);
      const from = leading.toString().length;
      const question = source.closest(".question-box");
      const context = { paper_key: paper.paper_key, title: paper.title, uid: question?.dataset.uid || source.dataset.sourceUid || paper.paper_key,
        sentence: tools.selectionSentence(source.textContent, from, from + range.toString().length), section: paper.section };
      const offset = Number(source.dataset.highlightStart || 0);
      const anchor = highlightable ? { target, start: offset + from, end: offset + from + text.length, text } : null;
      if (!panel.hidden && current?.term === term && current.source === source && current.from === from && current.text === text) return;
      const card = current = { term, context, anchor, source, from, text };
      panel.querySelector("[data-collect-word]").hidden = !lookup;
      panel.querySelector("[data-highlight-tools]").hidden = !highlightable;
      const box = range.getBoundingClientRect();
      panel.querySelector("strong").textContent = term.length > 100 ? term.slice(0, 100) + "…" : term;
      panel.querySelector("[data-phones]").textContent = "";
      meaning.value = "";
      panel.hidden = false;
      const width = panel.offsetWidth, height = panel.offsetHeight;
      panel.style.left = Math.max(8, Math.min(innerWidth - width - 8, box.left)) + "px";
      const top = box.bottom + height + 8 <= innerHeight ? box.bottom + 6 : box.top - height - 6;
      panel.style.top = Math.max(8, Math.min(innerHeight - height - 8, top)) + "px";
      const fill = (entry) => {
        if (!entry || current !== card) return;
        card.usphone ||= entry.usphone;
        card.ukphone ||= entry.ukphone;
        if (!meaning.value && !card.edited) meaning.value = entry.meaning || "";
        panel.querySelector("[data-phones]").textContent = [card.usphone && "美 /" + card.usphone + "/",
          card.ukphone && "英 /" + card.ukphone + "/"].filter(Boolean).join(" · ");
      };
      if (lookup) window.VerbaDicts.lookupLocalTerm(term, state.snapshot.vocabulary, fill).then(fill);
    };
    for (const control of panel.querySelectorAll("[data-mark-color]")) control.onclick = () => {
      if (current?.anchor) highlights.write({ ...current.anchor, color: control.dataset.markColor, note: "", deleted: false });
    };
    panel.querySelector("[data-highlight-note]").onclick = (event) => {
      if (current?.anchor) highlights.edit(current.anchor, event.currentTarget);
    };
    meaning.oninput = () => { if (current) current.edited = true; };
    panel.querySelector("[data-preview-word]").onclick = () => {
      if (current && !panel.querySelector("[data-collect-word]").hidden) collectorSpeech.speakOffline(current.term, skills.setting(study(), "accent"));
    };
    panel.onsubmit = (event) => {
      event.preventDefault();
      if (!current || panel.querySelector("[data-collect-word]").hidden) return;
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
      if (panel.contains(event.target) || root.querySelector("dialog[open]")) return;
      if (!event.target.closest("[data-word-source]")) { hide(); return; }
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(collect);
    };
    root.ondblclick = (event) => {
      if (event.target.closest("[data-word-source]")) collect();
    };
    root.onkeydown = (event) => {
      if (event.key === "Escape" && !panel.hidden && !root.querySelector("dialog[open]")) {
        hide();
        event.stopPropagation();
      }
    };
    root.querySelector("#grab-selection-btn").onclick = collect;
    root.scanSelection = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(collect);
    };
    return () => {
      cancelAnimationFrame(frame);
      hide();
    };
  }

  root.VerbaWordCollector = { bind };
})(window);
