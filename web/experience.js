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

  function ask({ title, message, label, confirmLabel = "确认", trigger = document.activeElement }) {
    if (document.querySelector("dialog[open]")) return Promise.resolve(null);
    const dialog = document.createElement("dialog");
    dialog.className = "quick-dialog";
    dialog.setAttribute("aria-label", title);
    dialog.innerHTML = `
      <form class="highlight-editor-form" method="dialog">
        <h2 class="card-title"></h2><p></p>
        <label><span></span><input class="input-control" type="password" maxlength="1024" required></label>
        <div class="row"><button type="button" class="btn-quiet">取消</button><button class="btn-primary"></button></div>
      </form>`;
    dialog.querySelector("h2").textContent = title;
    dialog.querySelector("p").textContent = message;
    dialog.querySelector("label").hidden = !label;
    dialog.querySelector("label span").textContent = label || "";
    const input = dialog.querySelector("input");
    input.disabled = !label;
    dialog.querySelector(".btn-primary").textContent = confirmLabel;
    dialog.querySelector(".btn-quiet").onclick = () => dialog.close();
    document.body.append(dialog);
    return new Promise((resolve) => {
      let answer = null;
      dialog.querySelector("form").onsubmit = () => { answer = label ? input.value : true; };
      dialog.addEventListener("close", () => {
        dialog.remove();
        resolve(answer);
      }, { once: true });
      openDialog(dialog, label ? "input" : ".btn-quiet", trigger);
    });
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

  function bindPrint(prepare, finish) {
    let opened = [];
    root.addEventListener("beforeprint", () => {
      prepare?.();
      opened = [...document.querySelectorAll("#objective-workbench details:not([open])")];
      opened.forEach((node) => { node.open = true; });
    });
    root.addEventListener("afterprint", () => {
      opened.forEach((node) => { node.open = false; });
      opened = [];
      finish?.();
    });
  }

  root.VerbaExperience = { readingPicker, openDialog, ask, bindUpdates, bindPrint };
})(window);
