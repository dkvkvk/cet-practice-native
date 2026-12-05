// Shared dialog focus, reading controls and service worker lifecycle.
(function (root) {
  "use strict";

  const scales = { compact: "紧凑", normal: "标准", large: "舒阔" };

  function readingPicker(value, id) {
    return `<select id="${id}" data-reading-scale class="select-control" aria-label="阅读字号">
      ${Object.entries(scales).map(([key, name]) => `<option value="${key}" ${value === key ? "selected" : ""}>${name}</option>`).join("")}
    </select>`;
  }

  function openDialog(dialog, first, trigger = document.activeElement, fallback) {
    if (dialog.open) return;
    dialog.addEventListener("close", () => {
      const destination = trigger?.isConnected && trigger.getClientRects().length ? trigger
        : (typeof fallback === "function" ? fallback() : fallback);
      destination?.focus({ preventScroll: true });
    }, { once: true });
    dialog.showModal();
    dialog.querySelector(first)?.focus({ preventScroll: true });
  }

  function bindUpdates(worker = navigator.serviceWorker) {
    if (!worker) return;
    const bar = document.getElementById("update-notice");
    let previous = worker.controller;
    const checkController = () => {
      const current = worker.controller;
      if (current && previous && current !== previous) bar.hidden = false;
      previous = current;
    };
    worker.addEventListener("controllerchange", checkController);
    bar.querySelector("[data-refresh]").onclick = () => root.location.reload();
    bar.querySelector("[data-dismiss]").onclick = () => { bar.hidden = true; };
    worker.register("./sw.js", { updateViaCache: "none" }).then((registration) => {
      registration.addEventListener("updatefound", () => {
        registration.installing?.addEventListener("statechange", (event) => {
          if (event.target.state === "activated") checkController();
        });
      });
    }).catch((error) => console.warn("离线功能暂不可用。", error));
  }

  function bindPrint() {
    let opened = [];
    root.addEventListener("beforeprint", () => {
      opened = [...document.querySelectorAll("#objective-workbench details:not([open])")];
      opened.forEach((node) => { node.open = true; });
    });
    root.addEventListener("afterprint", () => {
      opened.forEach((node) => { node.open = false; });
      opened = [];
    });
  }

  root.VerbaExperience = { readingPicker, openDialog, bindUpdates, bindPrint };
})(window);
