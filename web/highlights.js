// Text anchors use DOM offsets (UTF-16 code units) and retain their original quote.
(function (root) {
  "use strict";
  const COLORS = { yellow: "黄", green: "绿", blue: "蓝" };
  let locateTimer;

  function segments(text, highlights) {
    const active = highlights.filter((row) => !row.deleted && Object.hasOwn(COLORS, row.color) &&
      row.start >= 0 && row.start < row.end && row.end <= text.length && text.slice(row.start, row.end) === row.text);
    active.sort((a, b) => b.updated_at - a.updated_at || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    const starts = active.map((row, rank) => ({ at: row.start, rank })).sort((a, b) => a.at - b.at);
    const boundaries = [...new Set([0, text.length, ...active.flatMap((row) => [row.start, row.end])])].sort((a, b) => a - b);
    const ranks = [];
    const pieces = [];
    let next = 0;
    for (let index = 0; index + 1 < boundaries.length; index++) {
      const start = boundaries[index];
      const end = boundaries[index + 1];
      while (next < starts.length && starts[next].at === start) {
        const rank = starts[next++].rank;
        let cursor = ranks.length;
        while (cursor > 0) {
          const parent = (cursor - 1) >> 1;
          if (ranks[parent] < rank) break;
          ranks[cursor] = ranks[parent];
          cursor = parent;
        }
        ranks[cursor] = rank;
      }
      while (ranks.length && active[ranks[0]].end <= start) {
        const last = ranks.pop();
        if (!ranks.length) break;
        let cursor = 0;
        while (cursor * 2 + 1 < ranks.length) {
          let child = cursor * 2 + 1;
          if (child + 1 < ranks.length && ranks[child + 1] < ranks[child]) child++;
          if (last < ranks[child]) break;
          ranks[cursor] = ranks[child];
          cursor = child;
        }
        ranks[cursor] = last;
      }
      pieces.push({ text: text.slice(start, end), highlight: active[ranks[0]] });
    }
    return pieces;
  }

  function render(container, text, rows, edit) {
    const document = container.ownerDocument;
    const fragment = document.createDocumentFragment();
    const merged = [];
    for (const piece of segments(text, rows)) {
      const previous = merged[merged.length - 1];
      if (previous && previous.highlight === piece.highlight) previous.text += piece.text;
      else merged.push(piece);
    }
    for (const piece of merged) {
      if (!piece.highlight) fragment.append(document.createTextNode(piece.text));
      else {
        const mark = document.createElement("mark");
        mark.dataset.highlightColor = piece.highlight.color;
        mark.dataset.highlightId = piece.highlight.id;
        mark.tabIndex = 0;
        mark.textContent = piece.text;
        mark.onclick = () => { if (document.getSelection()?.isCollapsed !== false) edit(piece.highlight, mark); };
        mark.onkeydown = (event) => {
          if (event.key === "Enter" || event.key === " ") { event.preventDefault(); edit(piece.highlight, mark); }
        };
        fragment.append(mark);
      }
    }
    container.replaceChildren(fragment);
  }

  function locate(view, row) {
    const source = [...view.querySelectorAll("[data-highlight-target]")]
      .find((node) => {
        const base = Number(node.dataset.highlightStart || 0);
        return node.dataset.highlightTarget === row.target && row.start >= base &&
          node.textContent.slice(row.start - base, row.end - base) === row.text;
      });
    if (!source) return false;
    const base = Number(source.dataset.highlightStart || 0);
    const start = row.start - base, finish = row.end - base;
    for (let detail = source.closest("details"); detail; detail = detail.parentElement?.closest("details")) detail.open = true;
    const document = source.ownerDocument;
    const platform = document.defaultView;
    const behavior = platform.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
    const mark = [...source.querySelectorAll("[data-highlight-id]")].find((node) => node.dataset.highlightId === row.id);
    const walker = document.createTreeWalker(source, platform.NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    let offset = 0, started = false;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const end = offset + node.length;
      if (!started && start < end) {
        range.setStart(node, start - offset);
        started = true;
      }
      if (started && finish <= end) {
        range.setEnd(node, finish - offset);
        break;
      }
      offset = end;
    }
    if (mark) mark.scrollIntoView({ block: "center", behavior });
    else {
      const rect = range.getBoundingClientRect();
      const pane = source.closest("[data-passage-scroll]");
      if (pane && pane.scrollHeight > pane.clientHeight && platform.getComputedStyle(pane).overflowY === "auto") {
        const box = pane.getBoundingClientRect();
        pane.scrollBy({ top: rect.top - box.top - box.height / 2, behavior });
        if (box.top < 0 || box.bottom > platform.innerHeight + 1) pane.scrollIntoView({ block: "nearest", behavior });
      } else platform.scrollBy({ top: rect.top - platform.innerHeight / 2, behavior });
    }
    view.querySelector(".highlight-located")?.classList.remove("highlight-located");
    (mark || source).classList.add("highlight-located");
    if (platform.CSS?.highlights && platform.Highlight) platform.CSS.highlights.set("verba-located", new platform.Highlight(range));
    clearTimeout(locateTimer);
    locateTimer = setTimeout(() => {
      (mark || source).classList.remove("highlight-located");
      platform.CSS?.highlights?.delete("verba-located");
    }, 1750);
    return true;
  }

  function exportNotes(title, rows, paperNote = "") {
    const safe = (value) => value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/[\\`*_{}\[\]()#+!|~]/g, "\\$&");
    const quote = (value) => value.split(/\r?\n/).map((line) => "> " + safe(line)).join("\n");
    const sections = rows.filter((row) => !row.deleted).map((row) => [
      "## " + (row.target === "transcript" ? "听力原文" : "正文") + " · " + COLORS[row.color] + "色",
      quote(row.text), row.note ? quote(row.note) : "",
    ].filter(Boolean).join("\n\n"));
    return ["# " + safe(title.replace(/\s+/g, " ")) + " · 精读笔记", ...sections,
      paperNote && "## 随篇札记\n\n" + quote(paperNote)].filter(Boolean).join("\n\n") + "\n";
  }

  function bind(root, paper, { rows, commit, download, hideCollector, openHighlight = (row) => locate(root, row) }) {
    const summary = root.querySelector("#highlight-list");
    const exportButton = root.querySelector("#export-highlights");
    const dialog = root.querySelector("#highlight-editor");
    const quote = dialog.querySelector("blockquote");
    const note = dialog.querySelector("textarea");
    const color = dialog.querySelector("select");
    const remove = dialog.querySelector("[data-highlight-remove]");
    const form = dialog.querySelector("form");
    let selected;
    const records = () => rows().filter((row) => row.paper_key === paper.paper_key && !row.deleted);
    const sources = [...root.querySelectorAll("[data-highlight-target]")];
    const rendered = new Map();
    const redraw = () => {
      const all = records();
      for (const source of sources) {
        const target = source.dataset.highlightTarget;
        const text = paper[target] || "";
        const start = Number(source.dataset.highlightStart || 0), end = Number(source.dataset.highlightEnd ?? text.length);
        const items = all.filter((row) => row.target === target && row.start >= start && row.end <= end)
          .map((row) => ({ ...row, start: row.start - start, end: row.end - start }));
        const signature = JSON.stringify(items.map(({ id, start, end, text, color, updated_at }) => [id, start, end, text, color, updated_at]));
        if (rendered.get(source) === signature) continue;
        rendered.set(source, signature);
        render(source, text.slice(start, end), items, (row, trigger) => {
          const original = records().find((current) => current.id === row.id);
          if (original) edit(original, trigger);
        });
      }
      summary.replaceChildren(...all.map((row) => {
        const item = document.createElement("li");
        const button = document.createElement("button");
        button.type = "button";
        button.className = "btn-quiet highlight-entry";
        button.textContent = row.text;
        button.dataset.highlightId = row.id;
        button.onclick = () => openHighlight(row);
        const editor = document.createElement("button");
        editor.type = "button";
        editor.className = "btn-quiet";
        editor.textContent = "编辑";
        editor.onclick = () => edit(row, editor);
        item.append(button, editor);
        if (row.note) {
          const paragraph = document.createElement("p");
          paragraph.textContent = row.note;
          item.append(paragraph);
        }
        return item;
      }));
      summary.hidden = !all.length;
    };
    const write = (data) => {
      const row = { ...data, paper_key: paper.paper_key,
        id: data.id || globalThis.crypto.randomUUID(), updated_at: Math.max(Date.now() / 1000, (data.updated_at || 0) + 0.001) };
      commit(row);
      hideCollector();
      document.getSelection()?.removeAllRanges();
      redraw();
    };
    const edit = (data, trigger) => {
      selected = data;
      quote.textContent = data.text;
      note.value = data.note || "";
      color.value = data.color || "yellow";
      remove.hidden = !data.id;
      const fallback = () => {
        const matches = [...root.querySelectorAll("[data-highlight-id]")];
        const same = matches.find((node) => node.dataset.highlightId === data.id);
        return same || root.querySelector("#grab-selection-btn");
      };
      window.VerbaExperience.openDialog(dialog, "#highlight-note", trigger, fallback);
    };
    form.onsubmit = (event) => {
      event.preventDefault();
      write({ ...selected, color: color.value, note: note.value, deleted: false });
      dialog.close();
    };
    remove.onclick = () => { write({ ...selected, deleted: true }); dialog.close(); };
    dialog.querySelector("[data-highlight-close]").onclick = () => dialog.close();
    exportButton.onclick = () => download(exportNotes(paper.title, records(), root.querySelector("#paper-note")?.value),
      "verba-reading-notes.md");
    redraw();
    return { write, edit };
  }

  function filterHighlights(rows, papers, filters = {}) {
    const titles = new Map((papers || []).map((paper) => [paper.paper_key, paper.title]));
    const query = (filters.query || "").trim().toLowerCase();
    return (rows || []).filter((row) => !row.deleted &&
      (!filters.color || row.color === filters.color) &&
      (!filters.paper || row.paper_key === filters.paper) &&
      (!query || [row.text, row.note, titles.get(row.paper_key) || row.paper_key].join(" ").toLowerCase().includes(query)))
      .map((row) => ({ ...row, paper_title: titles.get(row.paper_key) || row.paper_key }))
      .sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0) || (a.id < b.id ? -1 : Number(a.id > b.id)));
  }

  function exportAllNotes(rows, papers) {
    const filtered = filterHighlights(rows, papers);
    const safe = (value) => String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/[\\`*_{}\[\]()#+!|~]/g, "\\$&");
    const quote = (value) => String(value ?? "").split(/\r?\n/).map((line) => "> " + safe(line)).join("\n");
    const groups = new Map();
    for (const row of filtered) {
      if (!groups.has(row.paper_key)) groups.set(row.paper_key, { title: row.paper_title, items: [] });
      groups.get(row.paper_key).items.push(row);
    }
    const sections = [...groups.values()].map(({ title, items }) =>
      "## " + safe(title.replace(/\s+/g, " ")) + "\n\n" + items.map((row) => [
        "### " + (row.target === "transcript" ? "听力原文" : "正文") + " · " + (COLORS[row.color] || "") + "色",
        quote(row.text), row.note ? "札记：" + safe(row.note.replace(/\s+/g, " ")) : "",
      ].filter(Boolean).join("\n\n")).join("\n\n"));
    return ["# 素笺研习 · 精读摘抄本", ...sections].join("\n\n") + "\n";
  }

  root.VerbaHighlights = { COLORS, segments, render, locate, exportNotes, filterHighlights, exportAllNotes, bind };
})(typeof window === "undefined" ? globalThis : window);
