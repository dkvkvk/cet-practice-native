// Cloud and local backup interface.
(function (root) {
  "use strict";

  function render(root, { state, escapeHtml, openSyncHelp, saveState, showToast, applyAppearance, exportBackup }) {
    const c = state.cloud;
    root.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">云端互通</h1>
          <p class="page-sub">使用 GitHub Personal Access Token 登录，借用免费私密 Gist 或私有仓库与桌面端双向互通学习数据。</p>
        </div>
        <div class="row">
          <button id="open-sync-help-page-btn" class="btn-secondary" type="button">数据互传教程</button>
        </div>
      </div>

      <div class="sync-guide-strip">
        <div>
          <strong>第一次在多端同步？</strong>
          <span class="muted">选「私密 Gist」无需建仓库，生成一个 Token 即可与桌面版合并单词本与记录；也可不登录直接导出/导入 JSON。</span>
        </div>
        <div class="row">
          <button id="sync-strip-cloud-btn" class="btn-quiet" type="button">5 步配置 GitHub 同步</button>
          <button id="sync-strip-file-btn" class="btn-quiet" type="button">离线文件说明</button>
        </div>
      </div>

      <div class="card">
        <h2 class="card-title">1. GitHub 账号与存储仓库设置</h2>
        <div class="form-grid">
          <label for="cloud-mode">存储后端</label>
          <select id="cloud-mode" class="select-control">
            <option value="gist" ${c.mode === "gist" ? "selected" : ""}>GitHub 私密 Gist（零配置，自动读写 verba-folio-sync.json）</option>
            <option value="repo" ${c.mode === "repo" ? "selected" : ""}>GitHub 私有仓库（owner/repo，与桌面端共用）</option>
          </select>

          <label for="cloud-token">GitHub Token</label>
          <div>
            <input id="cloud-token" type="password" class="input-control" value="${escapeHtml(c.token)}" placeholder="ghp_... 或 github_pat_...（需勾选 gist 或 repo 权限）" />
            <div class="row space-between" style="margin-top:6px;">
              <span class="muted">只需在 GitHub 生成一次令牌，自动预设好权限。</span>
              <div class="row" style="gap:12px;">
                <a id="token-help-link" class="repo-link" href="https://github.com/settings/tokens/new?scopes=gist&description=Verba%20Folio%20Sync" target="_blank" rel="noopener">一键创建 Gist Token (gist) ↗</a>
                <a class="repo-link" href="https://github.com/settings/tokens" target="_blank" rel="noopener">管理已有 Token ↗</a>
              </div>
            </div>
          </div>

          <label id="gist-row-label" for="cloud-gist-id">Gist ID</label>
          <input id="cloud-gist-id" class="input-control" value="${escapeHtml(c.gistId)}" placeholder="可留空，首次同步自动定位/创建私密 Gist" />

          <label id="repo-row-label" for="cloud-repo">私有仓库</label>
          <div id="repo-input-wrap">
            <input id="cloud-repo" class="input-control" value="${escapeHtml(c.repo)}" placeholder="owner/repo（例如 alice/verba-folio-data）" />
            <div class="row space-between" style="margin-top:6px;">
              <span class="muted">需先在 GitHub 建好 Private 仓库。</span>
              <a class="repo-link" href="https://github.com/new" target="_blank" rel="noopener">前往新建私有仓库 ↗</a>
            </div>
          </div>

          <label id="branch-row-label" for="cloud-branch">分支</label>
          <input id="cloud-branch" class="input-control" value="${escapeHtml(c.branch || "main")}" placeholder="main" />
        </div>

        <p id="cloud-status-line" class="muted" style="margin-top:12px;">
          ${c.user ? `当前已绑定 GitHub 账号：@${escapeHtml(c.user)}` : "Token 仅保存在当前浏览器 localStorage 中，不经过任何第三方服务器。"}
        </p>

        <div class="row" style="margin-top:12px;">
          <button id="cloud-verify-btn" class="btn-secondary">登录验证</button>
          <button id="cloud-sync-btn" class="btn-primary">双向同步（推荐）</button>
          <button id="cloud-pull-btn" class="btn-secondary">仅拉取云端</button>
          <button id="cloud-push-btn" class="btn-secondary">仅上传网页端</button>
        </div>
      </div>

      <div class="card">
        <div class="row space-between" style="margin-bottom:8px;">
          <h2 class="card-title" style="margin:0;">2. 离线文件互传（兼容桌面端 JSON 备份）</h2>
          <button id="sync-file-help-btn" class="btn-quiet" type="button">文件互传注意事项</button>
        </div>
        <p class="muted">如暂不配置 Token，也可直接导出互通 JSON 或导入 Windows 桌面端「导出备份」的 .json 文件（所有导入均为合并）。</p>
        <div class="row">
          <button id="export-json-btn" class="btn-secondary">导出本地备份 JSON</button>
          <label class="btn-secondary" style="display:inline-block; cursor:pointer;">
            导入桌面端备份 JSON
            <input id="import-json-input" type="file" accept=".json" class="hidden" />
          </label>
        </div>
      </div>
    `;

    document.getElementById("open-sync-help-page-btn").onclick = () => openSyncHelp("overview");
    document.getElementById("sync-strip-cloud-btn").onclick = () => openSyncHelp("cloud");
    document.getElementById("sync-strip-file-btn").onclick = () => openSyncHelp("file");
    document.getElementById("sync-file-help-btn").onclick = () => openSyncHelp("file");

    const toggleRows = () => {
      const mode = document.getElementById("cloud-mode").value;
      const isRepo = mode === "repo";
      document.getElementById("gist-row-label").classList.toggle("hidden", isRepo);
      document.getElementById("cloud-gist-id").classList.toggle("hidden", isRepo);
      document.getElementById("repo-row-label").classList.toggle("hidden", !isRepo);
      document.getElementById("repo-input-wrap").classList.toggle("hidden", !isRepo);
      document.getElementById("branch-row-label").classList.toggle("hidden", !isRepo);
      document.getElementById("cloud-branch").classList.toggle("hidden", !isRepo);
      const tokenLink = document.getElementById("token-help-link");
      if (tokenLink && window.VerbaGuide) {
        tokenLink.href = window.VerbaGuide.tokenCreateUrl(mode);
        tokenLink.textContent = isRepo ? "一键创建仓库 Token (repo) ↗" : "一键创建 Gist Token (gist) ↗";
      }
    };
    const saveCloudInputs = () => {
      state.cloud.mode = document.getElementById("cloud-mode").value;
      state.cloud.token = document.getElementById("cloud-token").value.trim();
      state.cloud.gistId = document.getElementById("cloud-gist-id").value.trim();
      state.cloud.repo = document.getElementById("cloud-repo").value.trim();
      state.cloud.branch = document.getElementById("cloud-branch").value.trim() || "main";
      saveState();
    };
    document.getElementById("cloud-mode").onchange = () => { saveCloudInputs(); toggleRows(); };
    toggleRows();

    const statusLine = document.getElementById("cloud-status-line");
    const gistField = document.getElementById("cloud-gist-id");
    const setStatus = (msg) => {
      statusLine.textContent = msg;
      if (statusLine.isConnected) showToast(msg);
    };

    document.getElementById("cloud-verify-btn").onclick = async () => {
      try {
        saveCloudInputs();
        const user = await window.VerbaSync.verifyToken(state.cloud.token);
        state.cloud.user = user.login;
        saveState();
        setStatus(`验证成功：@${user.login}`);
      } catch (e) {
        setStatus(e.message);
      }
    };

    document.getElementById("cloud-pull-btn").onclick = async () => {
      try {
        saveCloudInputs();
        const res = state.cloud.mode === "repo"
          ? await window.VerbaSync.pullRepo(state.cloud.token, state.cloud.repo, state.cloud.branch)
          : await window.VerbaSync.pullGist(state.cloud.token, state.cloud.gistId);
        if (res.gist_id) {
          state.cloud.gistId = res.gist_id;
          gistField.value = res.gist_id;
        }
        if (!res.payload) {
          setStatus("云端尚无同步文件，可点击「双向同步」首次创建。");
          return;
        }
        const merged = window.VerbaSync.mergeState(state.snapshot, state.webRecords, res.payload);
        state.snapshot = merged.snapshot;
        state.webRecords = merged.web_records;
        applyAppearance();
        state.cloud.lastSyncAt = Math.floor(Date.now() / 1000);
        saveState();
        setStatus(`已拉取并合并：词卡 ${state.snapshot.vocabulary.length} 条 · 桌面练习 ${(state.snapshot.study && state.snapshot.study.sessions ? state.snapshot.study.sessions.length : 0)} 次。`);
      } catch (e) {
        setStatus(e.message);
      }
    };

    document.getElementById("cloud-push-btn").onclick = async () => {
      try {
        saveCloudInputs();
        const payload = window.VerbaSync.buildPayload(state.snapshot, state.webRecords, state.cloud.user);
        const res = state.cloud.mode === "repo"
          ? await window.VerbaSync.pushRepo(state.cloud.token, state.cloud.repo, payload, state.cloud.branch)
          : await window.VerbaSync.pushGist(state.cloud.token, payload, state.cloud.gistId);
        if (res.gist_id) {
          state.cloud.gistId = res.gist_id;
          gistField.value = res.gist_id;
        }
        state.cloud.lastSyncAt = Math.floor(Date.now() / 1000);
        saveState();
        setStatus("已将网页端最新进度上传至 GitHub。");
      } catch (e) {
        setStatus(e.message);
      }
    };

    document.getElementById("cloud-sync-btn").onclick = async () => {
      try {
        saveCloudInputs();
        if (!state.cloud.user) {
          const user = await window.VerbaSync.verifyToken(state.cloud.token);
          state.cloud.user = user.login;
        }
        const remote = state.cloud.mode === "repo"
          ? await window.VerbaSync.pullRepo(state.cloud.token, state.cloud.repo, state.cloud.branch)
          : await window.VerbaSync.pullGist(state.cloud.token, state.cloud.gistId);
        if (remote.gist_id) {
          state.cloud.gistId = remote.gist_id;
          gistField.value = remote.gist_id;
        }
        const merged = window.VerbaSync.mergeState(state.snapshot, state.webRecords, remote.payload);
        state.snapshot = merged.snapshot;
        state.webRecords = merged.web_records;
        applyAppearance();
        const mergedPayload = window.VerbaSync.buildPayload(state.snapshot, state.webRecords, state.cloud.user);
        const saved = state.cloud.mode === "repo"
          ? await window.VerbaSync.pushRepo(state.cloud.token, state.cloud.repo, mergedPayload, state.cloud.branch, undefined, remote.sha)
          : await window.VerbaSync.pushGist(state.cloud.token, mergedPayload, state.cloud.gistId);
        if (saved.gist_id) {
          state.cloud.gistId = saved.gist_id;
          gistField.value = saved.gist_id;
        }
        state.cloud.lastSyncAt = Math.floor(Date.now() / 1000);
        saveState();
        setStatus(`双向互通完成：共 ${state.snapshot.vocabulary.length} 条词卡 · 桌面练习 ${(state.snapshot.study && state.snapshot.study.sessions ? state.snapshot.study.sessions.length : 0)} 次 · 网页作答 ${state.webRecords.attempts.length} 次。`);
      } catch (e) {
        setStatus(e.message);
      }
    };

    document.getElementById("export-json-btn").onclick = exportBackup;

    document.getElementById("import-json-input").onchange = async (e) => {
      const file = e.target.files && e.target.files[0];
      e.target.value = "";
      if (!file) return;
      try {
        if (file.size > 32 * 1024 * 1024) throw new Error("备份文件超过 32 MiB。");
        const parsed = window.VerbaSync.parseBackup(await file.text());
        const before = state.snapshot, records = state.webRecords;
        const merged = window.VerbaSync.mergeState(before, records, parsed);
        const cards = new Map(before.vocabulary.map((card) => [window.VerbaVocabCore.wordKey(card.term), JSON.stringify(card)]));
        const changed = merged.snapshot.vocabulary.filter((card) => cards.get(window.VerbaVocabCore.wordKey(card.term)) !== JSON.stringify(card)).length;
        state.snapshot = merged.snapshot;
        state.webRecords = merged.web_records;
        try { saveState(); } catch (error) {
          state.snapshot = before;
          state.webRecords = records;
          if (error.name === "QuotaExceededError") throw new Error("浏览器存储空间不足，原有学习记录已保留。");
          throw error;
        }
        applyAppearance();
        setStatus(`已合并导入备份 · 新增或更新 ${changed} 张词卡 · 桌面练习 ${state.snapshot.study?.sessions.length || 0} 次 · 网页作答 ${state.webRecords.attempts.length} 次 · 掌握状态 ${state.webRecords.mastery.length} 条`);
      } catch (err) {
        setStatus(`导入失败：${err.message}`);
      }
    };
  }

  root.VerbaSyncPage = { render };
})(window);
