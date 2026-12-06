// Text anchors use DOM offsets (UTF-16 code units) and retain their original quote.
(function (root) {
  "use strict";
  const COLORS = { yellow: "黄", green: "绿", blue: "蓝" };

  function segments(text, highlights) {
    const active = highlights.filter((row) => !row.deleted && Object.hasOwn(COLORS, row.color) &&
      row.start >= 0 && row.start < row.end && row.end <= text.length && text.slice(row.start, row.end) === row.text);
    active.sort((a, b) => b.updated_at - a.updated_at || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    const boundaries = [...new Set([0, text.length, ...active.flatMap((row) => [row.start, row.end])])].sort((a, b) => a - b);
    return boundaries.slice(1).map((end, i) => {
      const start = boundaries[i];
      return { text: text.slice(start, end), highlight: active.find((row) => row.start <= start && row.end >= end) };
    });
  }

  function render(container, text, rows, edit) {
    const document = container.ownerDocument;
    const fragment = document.createDocumentFragment();
    for (const piece of segments(text, rows)) {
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

  function bind(root, paper, { rows, commit, download, hideCollector }) {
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
    const redraw = () => {
      const all = records();
      for (const source of root.querySelectorAll("[data-highlight-target]")) {
        const target = source.dataset.highlightTarget;
        render(source, paper[target] || "", all.filter((row) => row.target === target), edit);
      }
      summary.replaceChildren(...all.map((row) => {
        const item = document.createElement("li");
        const button = document.createElement("button");
        button.type = "button";
        button.className = "btn-quiet highlight-entry";
        button.textContent = row.text;
        button.dataset.highlightId = row.id;
        button.onclick = () => edit(row, button);
        item.append(button);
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

  root.VerbaHighlights = { COLORS, segments, render, exportNotes, filterHighlights, exportAllNotes, bind };
})(typeof window === "undefined" ? globalThis : window);
