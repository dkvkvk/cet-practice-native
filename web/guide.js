// First-run welcome guide & data-transfer help for Verba Folio Web Edition
(function () {
  const GUIDE_VERSION = 2;
  const RELEASES_URL = "https://github.com/dkvkvk/cet-practice-native/releases/latest";
  const NEW_REPO_URL = "https://github.com/new";
  const TOKENS_MANAGE_URL = "https://github.com/settings/tokens";
  const GITHUB_LOGIN_URL = "https://github.com/login";
  const GITHUB_SIGNUP_URL = "https://github.com/signup";

  function tokenCreateUrl(mode) {
    const scope = mode === "repo" ? "repo" : "gist";
    const desc = mode === "repo" ? "Verba%20Folio%20Sync%20(Repo)" : "Verba%20Folio%20Sync%20(Gist)";
    return `https://github.com/settings/tokens/new?scopes=${scope}&description=${desc}`;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function ensureModalRoot() {
    let root = document.getElementById("guide-modal-root");
    if (!root) {
      root = document.createElement("div");
      root.id = "guide-modal-root";
      document.body.appendChild(root);
    }
    return root;
  }

  function mountModal(html, onClose) {
    const root = ensureModalRoot();
    let dialog = root.querySelector("dialog[open]");
    if (!dialog) {
      dialog = document.createElement("dialog");
      dialog.className = "modal-dialog";
      root.replaceChildren(dialog);
      const trigger = document.activeElement;
      dialog.addEventListener("close", () => {
        dialog.remove();
        if (typeof onClose === "function") onClose();
        if (trigger?.isConnected) trigger.focus({ preventScroll: true });
      }, { once: true });
      dialog.onclick = (event) => {
        if (event.target !== dialog) return;
        const rect = dialog.getBoundingClientRect();
        if (event.clientX < rect.left || event.clientX > rect.right ||
            event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
      };
    }
    dialog.innerHTML = html;
    const title = dialog.querySelector(".guide-title");
    title.id = "verba-guide-title";
    dialog.setAttribute("aria-labelledby", title.id);
    if (!dialog.open) dialog.showModal();
    (dialog.querySelector(".help-tab.active, #guide-next") || dialog.querySelector("button"))?.focus({ preventScroll: true });
    return () => dialog.close();
  }

  function actionLinkHtml(action) {
    if (!action) return "";
    if (action.href) {
      return `<a class="guide-inline-link" href="${escapeHtml(action.href)}" target="_blank" rel="noopener">${escapeHtml(action.label)}</a>`;
    }
    if (action.page) {
      return `<button type="button" class="guide-inline-link jump-page" data-go="${escapeHtml(action.page)}">${escapeHtml(action.label)}</button>`;
    }
    return "";
  }

  function tipCard(title, text, action = null) {
    return `
      <div class="guide-card">
        <div class="guide-card-head">
          <strong>${escapeHtml(title)}</strong>
          ${actionLinkHtml(action)}
        </div>
        <p class="muted">${escapeHtml(text)}</p>
      </div>
    `;
  }

  function stepCard(num, title, text, extraHtml = "") {
    return `
      <div class="guide-card">
        <div class="row" style="gap:8px; margin-bottom:4px;">
          <span class="guide-step-num">${num}</span>
          <strong>${escapeHtml(title)}</strong>
        </div>
        <p class="muted">${escapeHtml(text)}</p>
        ${extraHtml}
      </div>
    `;
  }

  function tipsBox(title, items, extraHtml = "") {
    return `
      <div class="tips-box">
        <strong>${escapeHtml(title)}</strong>
        <ul>${items.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>
        ${extraHtml}
      </div>
    `;
  }

  function openWelcomeGuide(ctx) {
    let step = 0;
    const total = 5;
    const finishAndClose = (dismiss, targetPage) => {
      if (ctx && typeof ctx.markSeen === "function") ctx.markSeen();
      dismiss();
      if (targetPage && ctx && typeof ctx.navigate === "function") ctx.navigate(targetPage);
    };

    const renderStep = () => {
      const currentExam = ctx && ctx.getExam ? ctx.getExam() : "cet6";
      const pages = [
        `
          <h2 class="guide-title">欢迎使用素笺研习（网页版）</h2>
          <p class="muted">无需安装即可在浏览器里背单词、精读四六级与考研样卷、使用 AI 助教，并可随时通过 GitHub 与 Windows 桌面版接力。花一分钟了解用法，随时可以跳过。</p>
          <div class="guide-focus">
            <strong>先选择你要准备的考试</strong>
            <p class="muted" style="margin:4px 0 10px;">之后也可以在左侧栏顶部的「考试范围」随时切换。</p>
            <select id="guide-exam-select" class="select-control" style="min-width:240px;">
              <option value="cet4" ${currentExam === "cet4" ? "selected" : ""}>大学英语四级</option>
              <option value="cet6" ${currentExam === "cet6" ? "selected" : ""}>大学英语六级</option>
              <option value="kaoyan" ${currentExam === "kaoyan" ? "selected" : ""}>考研英语</option>
            </select>
          </div>
        `,
        `
          <h2 class="guide-title">网页版与桌面版分工</h2>
          <p class="muted">网页版打开即用，适合随时背词与精读样卷；完整真题套卷与听力录音在 Windows 桌面版提供，两者数据可互通。</p>
          <div class="guide-grid">
            ${tipCard("拾词温故 · 开箱即用", "内置 30 个核心词条，支持自定义添加与 1 / 3 / 7 天间隔复习，并与桌面版单词本完全互通。", { label: "去背单词 →", page: "vocab" })}
            ${tipCard("研习案台 · 精选样卷", "内置四级、六级与考研阅读样卷，可在线判分、划词入本、收藏题目与写随篇札记。", { label: "打开案台 →", page: "workbench" })}
            ${tipCard("完整真题与听力 · 桌面版", "168 套完整真题、76 套听力录音、限时模考与 ESQ 题库在 Windows 桌面版提供，缓存后可离线练习。", { label: "下载桌面版 ↗", href: RELEASES_URL })}
            ${tipCard("双端接力 · 进度合并", "在电脑用桌面版刷套题，出门用网页版温故词卡，通过 GitHub 云端同步即可合并进度。", { label: "去云端互通 →", page: "sync" })}
          </div>
          <div class="guide-focus row space-between">
            <div>
              <strong>需要完整题库和听力练习？</strong>
              <div class="muted">可先体验网页版，随时前往 Releases 下载 Windows 安装版。</div>
            </div>
            <a class="btn-secondary" style="text-decoration:none;" href="${RELEASES_URL}" target="_blank" rel="noopener">下载 Windows 桌面版 ↗</a>
          </div>
        `,
        `
          <h2 class="guide-title">认识左侧栏</h2>
          <p class="muted">所有栏目按「研习 → 省思 → 器用」排列，点卡片右上角「前往」可直接进入对应页面；手机端可点左上角「☰ 栏目」展开。</p>
          <div class="guide-grid">
            ${tipCard("今日日课", "设置目标考试和日期，按三步日课温故词卡、攻克错题错词和完成实战。", { label: "前往 →", page: "today" })}
            ${tipCard("拾词温故", "可拼写、语境默写、看词或听音选义，也可用闪卡速刷翻面自评。答对与认识计入每日词汇目标。生词本可筛选标签、批量整理并直接开始专练。形近词对比来自本机生词本与已缓存词书。", { label: "前往 →", page: "vocab" })}
            ${tipCard("研习案台", "打开听力精听可逐句听写，核对后点漏词或拼错词收词。也可精读、作答或写札记。点击「制作试卷」可粘贴纯文本解析、增删题目并保存或导出标准 JSON。", { label: "前往 →", page: "workbench" })}
            ${tipCard("错题拾遗", "自动汇总做错或收藏的题目，附带解析方便集中回看。", { label: "前往 →", page: "mistakes" })}
            ${tipCard("学情析微", "查看备考准备度、每日目标达成日历与 14/30 天专注累计。学习复盘可对比近 7 天或 30 天的进度并导出 Markdown。", { label: "前往 →", page: "analytics" })}
            ${tipCard("AI 研习助教", "配置 OpenAI 兼容接口后，选用六类学习任务。可从题卡、错题或词卡带上下文提问，按卷切换会话或停止生成。", { label: "前往 →", page: "assistant" })}
            ${tipCard("沉浸书斋", "在研习案台或拾词温故开启，保留番茄钟和专注音。案台可调三级阅读字号，按 Ctrl+P 可打印带解析与标注的试卷。", { label: "前往案台 →", page: "workbench" })}
            ${tipCard("云端互通", "选定云端通道后可先预览合并差异，也可在当前设备开启自动静默同步。填写可选同步口令后，云端档案会加密，其他设备需使用相同口令。", { label: "前往 →", page: "sync" })}
            ${tipCard("书斋设置", "切换牛津 / 晨曦 / 青黛配色方案、深色护眼模式与 4 类字体搭配。", { label: "前往 →", page: "settings" })}
          </div>
        `,
        `
          <h2 class="guide-title">实用小技巧</h2>
          <p class="muted">几个能让网页版更好用的快捷操作：</p>
          <div class="guide-grid">
            ${tipCard("选词秒查与荧光标注", "在研习案台选中文字。浮层可从本机词本和已缓存词书查词并试听，也可标注黄、绿、蓝三色并写随堂札记。点击已有标注可编辑，原文下方可导出精读笔记。", { label: "前往案台 →", page: "workbench" })}
            ${tipCard("写作与翻译工坊", "打开含主观题的试卷，切换到「写作 / 翻译」可计时作答、自查、交给 AI 精批并对照参考稿。", { label: "前往案台 →", page: "workbench" })}
            ${tipCard("命令面板", "按 Ctrl+K（macOS 用 ⌘K）可搜索试卷、栏目、词条与动作。用方向键和回车执行，按 Esc 返回。")}
            ${tipCard("专注白噪音与番茄钟", "从栏目的专注音和番茄钟入口选好预设，再点击开始。专注自然结束后计入时长，也可按设置淡出环境音。")}
          </div>
        `,
        `
          <h2 class="guide-title">数据保存与跨端互传</h2>
          <p class="muted">网页版默认把数据保存在当前浏览器的本地存储（localStorage）中，清除浏览器缓存前请先同步或备份。</p>
          <div class="guide-grid">
            ${tipCard("GitHub 云端互通", "通过私密 Gist（零配置）或私有仓库，在桌面版与网页版之间双向合并词卡与练习统计。", { label: "去配置 →", page: "sync" })}
            ${tipCard("离线 JSON 互传", "不配置 Token 也能导出互通 JSON，或直接导入桌面版导出的备份文件。", { label: "去导出/导入 →", page: "sync" })}
            ${tipCard("切勿混用无痕模式", "无痕/隐私窗口关闭后浏览器会清空本地数据；在公用电脑登录后请及时清理。")}
            ${tipCard("再次查看指引", "随时可在左侧栏底部或「书斋设置」重新打开本指引与数据互传教程。", { label: "去书斋设置 →", page: "settings" })}
          </div>
          <div class="guide-focus">
            <strong>准备好了？</strong>
            <p class="muted" style="margin:4px 0 10px;">点「开始学习」进入今日日课；如果想马上和桌面版连通数据，可先看互传教程。</p>
            <div class="row">
              <button type="button" class="btn-secondary" id="guide-open-sync-help">查看数据互传教程</button>
              <button type="button" class="btn-quiet" id="guide-go-sync">直接去云端互通 →</button>
            </div>
          </div>
        `,
      ];

      const dots = Array.from({ length: total }, (_, idx) =>
        `<span class="guide-dot ${idx === step ? "active" : ""}" aria-hidden="true"></span>`
      ).join("");

      const dismiss = mountModal(
        `
          <div class="modal-header">
            <span class="guide-kicker">第 ${step + 1} / ${total} 步</span>
            <button type="button" class="btn-quiet" id="guide-close-x" aria-label="关闭">✕</button>
          </div>
          <div class="modal-body">${pages[step]}</div>
          <div class="modal-footer">
            <button type="button" class="btn-quiet" id="guide-skip" ${step === total - 1 ? 'style="visibility:hidden;"' : ""}>跳过指引</button>
            <div class="guide-dots">${dots}</div>
            <div class="row">
              <button type="button" class="btn-secondary" id="guide-prev" ${step === 0 ? "disabled" : ""}>上一步</button>
              <button type="button" class="btn-primary" id="guide-next">${step === total - 1 ? "开始学习" : "下一步"}</button>
            </div>
          </div>
        `,
        () => {
          if (ctx && typeof ctx.markSeen === "function") ctx.markSeen();
        }
      );

      const examEl = document.getElementById("guide-exam-select");
      if (examEl && ctx && typeof ctx.setExam === "function") {
        examEl.onchange = () => ctx.setExam(examEl.value);
      }

      document.querySelectorAll(".jump-page").forEach((btn) => {
        btn.onclick = () => finishAndClose(dismiss, btn.dataset.go);
      });

      document.getElementById("guide-close-x").onclick = () => finishAndClose(dismiss);
      document.getElementById("guide-skip").onclick = () => finishAndClose(dismiss);
      document.getElementById("guide-prev").onclick = () => {
        if (step > 0) {
          step -= 1;
          renderStep();
        }
      };
      document.getElementById("guide-next").onclick = () => {
        if (step + 1 < total) {
          step += 1;
          renderStep();
        } else {
          finishAndClose(dismiss);
        }
      };

      const syncHelpBtn = document.getElementById("guide-open-sync-help");
      if (syncHelpBtn) {
        syncHelpBtn.onclick = () => {
          if (ctx && typeof ctx.markSeen === "function") ctx.markSeen();
          dismiss();
          document.getElementById("open-guide-btn")?.focus({ preventScroll: true });
          openSyncHelp(ctx, "overview");
        };
      }
      const goSyncBtn = document.getElementById("guide-go-sync");
      if (goSyncBtn) {
        goSyncBtn.onclick = () => finishAndClose(dismiss, "sync");
      }
    };

    renderStep();
  }

  function openSyncHelp(ctx, initialTopic = "overview") {
    let topic = initialTopic || "overview";
    const tabs = [
      ["overview", "怎么选"],
      ["cloud", "云端同步"],
      ["file", "离线 JSON 互传"],
      ["faq", "安全与常见问题"],
    ];

    const renderHelp = () => {
      const panels = {
        overview: `
          <p class="muted" style="margin-top:0;">把单词本、练习记录、网页作答与札记带到桌面版或另一台设备。所有合并都会保留较新内容，不会清空已有记录。</p>
          <div class="guide-grid">
            <div class="guide-card">
              <strong>方式一 · 云端双向同步</strong>
              <p class="muted">桌面版与网页版可通过 GitHub、WebDAV、Gitee 或自建 HTTP 端点合并记录。</p>
              <div class="row" style="margin-top:8px;">
                <button type="button" class="guide-inline-link jump-tab" data-topic="cloud">查看 5 步配置 →</button>
                <button type="button" class="guide-inline-link jump-sync" data-go="sync">前往云端互通 →</button>
              </div>
            </div>
            <div class="guide-card">
              <strong>方式二 · 离线 JSON 文件互传</strong>
              <p class="muted">不配置 Token 也能导出和导入 .json 文件，适合单次备份、更换浏览器或与桌面版传词卡。</p>
              <div class="row" style="margin-top:8px;">
                <button type="button" class="guide-inline-link jump-tab" data-topic="file">查看文件互传说明 →</button>
                <button type="button" class="guide-inline-link jump-sync" data-go="sync">去导出 / 导入 →</button>
              </div>
            </div>
          </div>
          ${tipsBox("双端同步内容对照", [
            "单词本（拾词温故词卡）：网页版与桌面版完全双向合并，新词和较新的复习进度都会保留。",
            "桌面端真题练习记录：经云端或备份带到网页版后，会安全保留并在「学情析微」展示，回到桌面版不会丢失。",
            "网页样卷作答、收藏与札记：可在多个浏览器之间同步；桌面端双向同步时会自动保留，不会覆盖。",
            "不会同步：完整题库与听力录音（在桌面版按需下载）、AI API Key 与云端凭据。主题与阅读字号可同步。",
          ])}
        `,
        cloud: `
          ${tipsBox("其他存储通道", [
            "WebDAV 填 HTTPS 目录或 JSON 文件、用户名和应用密码。Gitee 填私人令牌、owner/repo、分支和路径，默认 master。",
            "自定义 HTTP 填支持 GET / PUT JSON 的 HTTPS 地址，可用 Bearer Token。网页登录失败时，请检查 CORS 或使用桌面版直连。",
            "「有未同步变更」出现时，点侧栏或移动端顶栏的同步入口即可双向合并。",
          ])}
          <p class="muted" style="margin-top:0;">记录保存在你自己的 GitHub 账号下（默认自动创建私密 Gist 文件 <code class="mono">verba-folio-sync.json</code>），只有持有 Token 的设备能访问。</p>
          <div class="step-list">
            ${stepCard(
              1,
              "准备 GitHub 账号",
              "还没有账号可先在 github.com 免费注册并登录。",
              `<div class="row" style="margin-top:8px;">
                <a class="guide-inline-link" href="${GITHUB_LOGIN_URL}" target="_blank" rel="noopener">登录 GitHub ↗</a>
                <a class="guide-inline-link" href="${GITHUB_SIGNUP_URL}" target="_blank" rel="noopener">免费注册 GitHub ↗</a>
              </div>`
            )}
            ${stepCard(
              2,
              "创建访问令牌（Token）",
              "两个按钮权限不同：默认「私密 Gist」只点蓝色按钮（仅勾选最小 gist 权限，建议向下滚一点即可看到 gist）；只有改用下方「私有仓库」方案时才点「创建仓库 Token」（勾选读写仓库的 repo 权限）。填写 Note、选好有效期后点底部「Generate token」，复制 ghp_ 开头的字符串（仅显示一次）。",
              `<div class="row" style="margin-top:8px;">
                <a class="btn-primary" style="text-decoration:none;" href="${tokenCreateUrl("gist")}" target="_blank" rel="noopener">创建 Gist Token（推荐 · 仅 gist 权限）↗</a>
                <a class="btn-secondary" style="text-decoration:none;" href="${tokenCreateUrl("repo")}" target="_blank" rel="noopener">创建仓库 Token（私有仓库用 repo）↗</a>
                <a class="guide-inline-link" href="${TOKENS_MANAGE_URL}" target="_blank" rel="noopener">管理已有 Token ↗</a>
              </div>`
            )}
            ${stepCard(
              3,
              "在当前网页版登录",
              "打开「云端互通」页面，存储后端选「GitHub 私密 Gist」，粘贴 Token 点「登录验证」。Gist ID 可留空。",
              `<div class="row" style="margin-top:8px;">
                <button type="button" class="btn-secondary jump-sync" data-go="sync">前往「云端互通」填写 →</button>
              </div>`
            )}
            ${stepCard(4, "首次双向同步", "点「双向同步（推荐）」。如果云端还没有同步文件，程序会自动创建一个私密 Gist 并上传。")}
            ${stepCard(
              5,
              "在桌面版或另一台设备登录",
              "Windows 桌面版打开「书斋设置 → 备份与同步 → 云端同步」，填入同一个 Token 后点「双向同步」。以后每次换设备前后各点一次「双向同步」即可。",
              `<div class="row" style="margin-top:8px;">
                <a class="guide-inline-link" href="${RELEASES_URL}" target="_blank" rel="noopener">下载 Windows 桌面版 ↗</a>
              </div>`
            )}
          </div>
          ${tipsBox("各按钮的作用", [
            "双向同步（推荐）：先拉取云端并与本地合并，再把合并结果回传云端，日常只需点这个。",
            "仅拉取云端：只把云端记录合并到当前浏览器，不改写云端。",
            "仅上传网页端：直接用当前浏览器数据覆盖更新云端文件，适合首次初始化或确定以本端为准时。",
          ])}
          ${tipsBox(
            "改用私有仓库（可选）",
            [
              "若不想用 Gist，可先在 GitHub 新建一个 Private 仓库（如 yourname/verba-folio-data），并创建勾选 repo 权限的 Token。",
              "两边都将存储后端改为「GitHub 私有仓库」，填写相同的 owner/repo 和分支名（默认 main）即可。",
            ],
            `<div class="row" style="margin-top:8px;">
              <a class="guide-inline-link" href="${NEW_REPO_URL}" target="_blank" rel="noopener">前往 GitHub 新建私有仓库 ↗</a>
              <a class="guide-inline-link" href="${tokenCreateUrl("repo")}" target="_blank" rel="noopener">创建仓库 Token (repo) ↗</a>
            </div>`
          )}
        `,
        file: `
          <p class="muted" style="margin-top:0;">适合暂不方便使用 GitHub Token 时，手工导出 / 导入 <code class="mono">.json</code> 快照。</p>
          <div class="step-list">
            ${stepCard(
              1,
              "从桌面版传到网页版",
              "桌面版打开「书斋设置 → 备份与同步 → 导出备份」保存 .json；再到网页版「云端互通 → 离线文件互传」点「导入桌面端备份 JSON」选择该文件。",
              `<div class="row" style="margin-top:8px;">
                <button type="button" class="btn-secondary jump-sync" data-go="sync">前往「云端互通」导入 →</button>
              </div>`
            )}
            ${stepCard(
              2,
              "从网页版传到桌面版 / 另一浏览器",
              "网页版点「导出互通 JSON」下载 verba-folio-sync-日期.json；桌面版打开「书斋设置 → 备份与同步 → 导入并合并」（或另一浏览器点导入）即可合并。",
              `<div class="row" style="margin-top:8px;">
                <button type="button" class="btn-secondary jump-sync" data-go="sync">前往「云端互通」导出 →</button>
              </div>`
            )}
          </div>
          ${tipsBox("文件互传注意事项", [
            "所有导入均为「合并」，本地原有词卡与记录不会被清空。",
            "如果备份里包含桌面端真题练习记录，目标桌面端需先在「真题文库」下载题库才能合并练习历史；仅迁移词卡随时都可以导入。",
            "在桌面版两台 Windows 电脑面对面互传，也可以直接在桌面版使用「局域网同步」（同 Wi‑Fi 一次性配对码直传，无需文件也无需 GitHub）。",
          ])}
        `,
        faq: `
          <div class="step-list">
            ${tipsBox(
              "Token 安全性",
              [
                "网页版 Token 仅保存在当前浏览器的 localStorage，请求直接发往 api.github.com，不经过任何第三方中转服务器。",
                "Windows 桌面版使用系统 DPAPI 对 Token 加密后保存在本机。",
                "如在公用/网吧电脑使用，结束后请清除 Token 或浏览器站点数据；不再需要时可在 GitHub Settings → Developer settings → Personal access tokens 吊销。",
              ],
              `<div class="row" style="margin-top:8px;">
                <a class="guide-inline-link" href="${TOKENS_MANAGE_URL}" target="_blank" rel="noopener">前往 GitHub 管理 / 吊销 Token ↗</a>
              </div>`
            )}
            ${tipsBox("常见报错排查", [
              "401 / Token 无效或已过期：检查是否完整复制了 Token（无多余空格），或是否已过期 / 被吊销。",
              "404 / 未找到：使用私有仓库时检查 owner/repo 拼写和分支名（main / master），并确认 Token 勾选了 repo 权限。",
              "403 / 权限不足或限流：确认 Token 权限范围（Gist 模式需 gist，仓库模式需 repo），或稍等几分钟再同步。",
              "浏览器请求失败（Failed to fetch）：当前网络无法直接访问 GitHub API，可检查网络环境或先使用离线 JSON 互传。",
            ])}
          </div>
        `,
      };

      const dismiss = mountModal(`
        <div class="modal-header">
          <div>
            <h2 class="guide-title" style="font-size:22px; margin:0;">数据互传帮助</h2>
            <p class="muted" style="margin:2px 0 0;">跨设备、桌面端与网页版的数据互通说明</p>
          </div>
          <button type="button" class="btn-quiet" id="help-close-x" aria-label="关闭">✕</button>
        </div>
        <div class="help-tabs" role="tablist">
          ${tabs
            .map(
              ([id, label]) =>
                `<button type="button" class="help-tab ${id === topic ? "active" : ""}" data-tab="${id}">${escapeHtml(label)}</button>`
            )
            .join("")}
        </div>
        <div class="modal-body">${panels[topic] || panels.overview}</div>
        <div class="modal-footer">
          <button type="button" class="btn-quiet" id="help-go-sync">前往「云端互通」页面</button>
          <button type="button" class="btn-primary" id="help-ok">知道了</button>
        </div>
      `);

      document.getElementById("help-close-x").onclick = dismiss;
      document.getElementById("help-ok").onclick = dismiss;
      document.getElementById("help-go-sync").onclick = () => {
        dismiss();
        if (ctx && typeof ctx.navigate === "function") ctx.navigate("sync");
      };
      document.querySelectorAll(".jump-sync").forEach((btn) => {
        btn.onclick = () => {
          dismiss();
          if (ctx && typeof ctx.navigate === "function") ctx.navigate(btn.dataset.go || "sync");
        };
      });
      document.querySelectorAll(".help-tab").forEach((btn) => {
        btn.onclick = () => {
          topic = btn.dataset.tab;
          renderHelp();
        };
      });
      document.querySelectorAll(".jump-tab").forEach((btn) => {
        btn.onclick = () => {
          topic = btn.dataset.topic;
          renderHelp();
        };
      });
    };

    renderHelp();
  }

  window.VerbaGuide = {
    GUIDE_VERSION,
    RELEASES_URL,
    NEW_REPO_URL,
    TOKENS_MANAGE_URL,
    tokenCreateUrl,
    openWelcomeGuide,
    openSyncHelp,
  };
})();
