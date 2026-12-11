// Keyboard and dialog behavior for the global command palette.
(function (root) {
  "use strict";
  function bind(commandEntries, searchCommands, escapeHtml) {
    const dialog = document.getElementById("commands");
    const search = document.getElementById("command-query");
    const list = document.getElementById("command-results");
    const empty = document.getElementById("command-empty");
    let entries = [], results = [], selected = 0, previousFocus = null, restore = false;
    const select = (index) => {
      if (!results.length) return;
      selected = (index + results.length) % results.length;
      for (const [i, row] of [...list.children].entries()) row.setAttribute("aria-selected", i === selected);
      const row = list.children[selected];
      search.setAttribute("aria-activedescendant", row.id);
      row.scrollIntoView({ block: "nearest" });
    };
    const render = () => {
      results = searchCommands(entries, search.value);
      list.innerHTML = results.map((row, index) => `<li role="option" id="command-result-${index}" data-command="${index}">
        <span>${escapeHtml(row.title)}</span><small>${row.kind}</small></li>`).join("");
      empty.hidden = results.length > 0;
      search.removeAttribute("aria-activedescendant");
      select(0);
    };
    const run = (index) => {
      if (!results[index]) return;
      restore = false;
      dialog.close();
      if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true });
      results[index].run();
    };
    const open = (from = document.activeElement) => {
      if (document.querySelector("dialog[open]")) return;
      previousFocus = from;
      restore = true;
      entries = commandEntries();
      search.value = "";
      dialog.showModal();
      search.focus();
      render();
    };
    for (const button of document.querySelectorAll("[data-commands]")) button.onclick = () => open(button);
    document.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "k" &&
          !event.defaultPrevented && !event.isComposing && event.keyCode !== 229 &&
          !document.querySelector("dialog[open]") && !event.target.closest?.("input, textarea, [contenteditable]")) {
        event.preventDefault();
        if (!event.repeat) open();
      }
    });
    document.getElementById("command-close").onclick = () => dialog.close();
    dialog.addEventListener("close", () => {
      if (dialog.open) return;
      if (restore && previousFocus?.isConnected) previousFocus.focus({ preventScroll: true });
      entries = results = [];
    });
    search.oninput = render;
    search.onkeydown = (event) => {
      if (event.isComposing || event.keyCode === 229) return;
      if (event.key === "Escape") {
        event.preventDefault();
        dialog.close();
      } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        select(selected + (event.key === "ArrowDown" ? 1 : -1));
      } else if (event.key === "Enter") {
        event.preventDefault();
        run(selected);
      }
    };
    list.onclick = (event) => {
      const row = event.target.closest("[data-command]");
      if (row) run(Number(row.dataset.command));
    };

  }

  root.VerbaPalette = { bind };
})(window);
