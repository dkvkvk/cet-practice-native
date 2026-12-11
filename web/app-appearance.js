// Theme preferences, typography and reading display controls.
(function (root) {
  "use strict";

  function create({ state, skills, study, mergeSavedProgress, saveState, experience, navigate,
                    renderPage, openWelcomeGuide, openSyncHelp }) {
    const themeQuery = window.matchMedia("(prefers-color-scheme: dark)");
    const themeNames = { system: "跟随系统", light: "浅色", dark: "墨砚暗色" };

    const FONT_ROLES = {
      ui: {
        ibm: ['"IBM Plex Sans","Microsoft YaHei UI","PingFang SC",sans-serif', "IBM Plex Sans + 微软雅黑"],
        inter: ['"Inter","Microsoft YaHei UI","PingFang SC",sans-serif', "Inter + 微软雅黑"],
        system: ['"Segoe UI","Microsoft YaHei UI","PingFang SC",sans-serif', "系统默认无衬线"],
      },
      display: {
        newsreader: ['"Newsreader","Noto Serif SC","Microsoft YaHei UI",serif', "Newsreader + 思源宋体"],
        inter: ['"Inter","Microsoft YaHei UI","PingFang SC",sans-serif', "Inter + 微软雅黑"],
        lora: ['"Lora","Noto Serif SC",serif', "Lora + 思源宋体"],
      },
      reading: {
        newsreader: ['"Newsreader","Noto Serif SC","Microsoft YaHei UI",serif', "Newsreader 期刊衬线"],
        literata: ['"Literata","Noto Serif SC",serif', "Literata 电子书衬线"],
        source_serif: ['"Source Serif 4","Noto Serif SC",serif', "Source Serif 4 人文衬线"],
      },
      mono: {
        ibm_mono: ['"IBM Plex Mono","Consolas",monospace', "IBM Plex Mono"],
        jetbrains: ['"JetBrains Mono","Consolas",monospace', "JetBrains Mono"],
      },
    };

    function applyAppearance() {
      const root = document.documentElement;
      const mode = themeMode();
      const scale = readingScale();
      root.dataset.readingScale = scale;
      document.querySelectorAll("[data-reading-scale]").forEach((control) => { control.value = scale; });
      root.dataset.preset = state.preset || "oxford";
      const compact = root.dataset.preset + ":" + mode;
      try {
        if (localStorage.getItem("verba_folio_appearance_v1") !== compact) localStorage.setItem("verba_folio_appearance_v1", compact);
      } catch { /* Appearance still applies when storage is unavailable. */ }
      root.dataset.theme = mode === "system" ? (themeQuery.matches ? "dark" : "light") : mode;
      document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
        button.textContent = button.closest(".mobile-bar") ? "◐" : themeNames[mode];
        button.setAttribute("aria-label", "切换主题 · " + themeNames[mode]);
      });
      ["ui", "display", "reading", "mono"].forEach((role) => {
        const key = state.fonts[role];
        if (key && FONT_ROLES[role][key]) {
          root.style.setProperty(`--font-${role}`, FONT_ROLES[role][key][0]);
        } else {
          root.style.removeProperty(`--font-${role}`);
        }
      });
    }

    function themeMode() {
      return skills.setting(state.snapshot.vocab_study || { settings: {} }, "theme_mode");
    }

    function setTheme(mode) {
      mergeSavedProgress();
      window.VerbaVocabStudy.setSetting(study(), "theme_mode", mode);
      state.dark = false;
      saveState();
      applyAppearance();
    }

    function readingScale() {
      return skills.setting(state.snapshot.vocab_study || { settings: {} }, "reading_scale");
    }

    function applyZen() {
      const active = Boolean(state.zen && ["workbench", "vocab"].includes(state.page));
      document.documentElement.toggleAttribute("data-zen", active);
      document.getElementById("zen-toolbar").hidden = !active;
      document.querySelectorAll("#page-root [data-zen-toggle]").forEach((control) => {
        control.setAttribute("aria-pressed", String(active));
        control.textContent = active ? "退出沉浸" : "沉浸书斋";
      });
    }

    function toggleZen() {
      if (!["workbench", "vocab"].includes(state.page)) navigate("vocab");
      state.zen = !state.zen;
      saveState();
      const focusWasExit = document.getElementById("zen-toolbar").contains(document.activeElement);
      applyZen();
      if (state.zen) document.querySelector("#zen-toolbar [data-zen-toggle]").focus({ preventScroll: true });
      else if (focusWasExit) document.querySelector("#page-root [data-zen-toggle]")?.focus({ preventScroll: true });
    }

    function renderSettings(root) {
      root.innerHTML = `
        <div class="page-header">
          <div>
            <h1 class="page-title">书斋设置</h1>
            <p class="page-sub">定制视觉预设与 4 类开源字体搭配，与桌面版一致。</p>
          </div>
        </div>

        <div class="card">
          <h2 class="card-title">外观与配色预设</h2>
          <div class="form-grid">
            <label for="set-preset">视觉预设</label>
            <select id="set-preset" class="select-control">
              <option value="oxford" ${state.preset === "oxford" ? "selected" : ""}>牛津研习 · 纸感靛蓝（方案 A）</option>
              <option value="modern" ${state.preset === "modern" ? "selected" : ""}>晨曦极简 · 矢车菊蓝（方案 B）</option>
              <option value="notebook" ${state.preset === "notebook" ? "selected" : ""}>青黛手账 · 鼠尾草绿（方案 C）</option>
            </select>

            <label for="settings-reading-scale">阅读字号</label>
            ${experience.readingPicker(readingScale(), "settings-reading-scale")}

            <label for="set-dark">明暗模式</label>
            <select id="set-dark" class="select-control">
              ${Object.entries(themeNames).map(([key, name]) => `<option value="${key}" ${themeMode() === key ? "selected" : ""}>${name}</option>`).join("")}
            </select>
          </div>
        </div>

        <div class="card">
          <div class="row space-between">
            <h2 class="card-title" style="margin:0;">自定义字体搭配</h2>
            <button id="reset-fonts-btn" class="btn-quiet">恢复跟随预设</button>
          </div>
          <div class="form-grid" style="margin-top:12px;">
            ${[
              ["ui", "界面与选项字体"],
              ["display", "页面标题与大字头"],
              ["reading", "真题阅读与译文"],
              ["mono", "计时数字与代码"],
            ]
              .map(
                ([role, labelText]) => `
              <label for="font-${role}">${labelText}</label>
              <select id="font-${role}" class="select-control font-picker" data-role="${role}">
                <option value="">跟随当前预设</option>
                ${Object.entries(FONT_ROLES[role])
                  .map(
                    ([k, [, title]]) =>
                      `<option value="${k}" ${state.fonts[role] === k ? "selected" : ""}>${title}</option>`
                  )
                  .join("")}
              </select>`
              )
              .join("")}
          </div>
          <div class="preview-box">
            <div style="font-family:var(--font-display); font-size:20px; font-weight:700; color:var(--accent);">素笺研习 · Verba Folio</div>
            <div style="font-family:var(--font-reading); font-size:15.5px; margin:6px 0;">The pursuit of clarity begins with attentive reading. 拾词温故，慎思笃行。</div>
            <div class="mono muted">00:45 / 25:00 · 正确率 92.5% · 第 47 题</div>
          </div>
        </div>

        <details class="card" id="settings-advanced">
          <summary class="card-title">高级设置</summary>
          <h3>听力音频来源</h3>
          ${window.VerbaListening.sourceMarkup("settings-audio")}
        </details>
        <div class="card">
          <h2 class="card-title">帮助与关于</h2>
          <p class="muted" style="margin-top:0;">随时重新查看首次引导，或了解如何通过 GitHub / JSON 与 Windows 桌面版互通记录。</p>
          <div class="row">
            <button id="settings-open-guide" class="btn-secondary" type="button">使用指引</button>
            <button id="settings-open-sync-help" class="btn-secondary" type="button">数据互传帮助</button>
            <button id="settings-go-sync" class="btn-quiet" type="button">前往云端互通 →</button>
          </div>
        </div>
      `;

      window.VerbaListening.bindSource(root, "settings-audio");
      document.getElementById("settings-open-guide").onclick = () => openWelcomeGuide();
      document.getElementById("settings-open-sync-help").onclick = () => openSyncHelp("overview");
      document.getElementById("settings-go-sync").onclick = () => navigate("sync");

      document.getElementById("set-preset").onchange = (e) => {
        state.preset = e.target.value;
        saveState();
        applyAppearance();
      };
      document.getElementById("set-dark").onchange = (e) => setTheme(e.target.value);
      root.querySelectorAll(".font-picker").forEach((sel) => {
        sel.onchange = () => {
          state.fonts[sel.dataset.role] = sel.value;
          saveState();
          applyAppearance();
        };
      });
      document.getElementById("reset-fonts-btn").onclick = () => {
        state.fonts = { ui: "", display: "", reading: "", mono: "" };
        saveState();
        applyAppearance();
        renderPage();
      };
    }

    function cycleTheme() {
      const modes = ["system", "light", "dark"];
      setTheme(modes[(modes.indexOf(themeMode()) + 1) % modes.length]);
      const select = document.getElementById("set-dark");
      if (select) select.value = themeMode();
    }

    function bindTheme() {
      themeQuery.addEventListener("change", applyAppearance);
    }

    return { applyAppearance, applyZen, toggleZen, cycleTheme, readingScale, renderSettings, bindTheme };
  }

  root.VerbaAppAppearance = { create };
})(window);
