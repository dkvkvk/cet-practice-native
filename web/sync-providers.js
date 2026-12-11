// Five cloud providers and their endpoint and credential validation.
(function () {
  const GITHUB_API = "https://api.github.com";
  const DEFAULT_GIST_FILE = "verba-folio-sync.json";
  const DEFAULT_REPO_PATH = "verba-folio-sync.json";
  const DEFAULT_GIST_DESC = "Verba Folio Cloud Sync (素笺研习云端同步)";
  const { serializeForCloud, utf8ToBase64, base64ToUtf8, parseRemoteJSON, requireCrypto,
    encryptPayload, decryptPayload } = window.VerbaSyncEnvelope;

  function apiHeaders(token) {
    const clean = (token || "").trim();
    if (!clean) {
      throw new Error("请先输入 GitHub Personal Access Token。");
    }
    return {
      Authorization: `Bearer ${clean}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
    };
  }

  async function apiFetch(url, options) {
    const res = await fetch(url, options);
    if (res.status === 404) {
      return { status: 404, data: null };
    }
    const text = await res.text();
    let json = null;
    try {
      json = text ? JSON.parse(text) : null;
    } catch {
      json = null;
    }
    if (!res.ok) {
      const msg = (json && json.message) || text || `HTTP ${res.status}`;
      if (res.status === 401) {
        throw new Error("GitHub Token 无效或已过期，请检查权限（需 gist 或 repo）。");
      }
      throw new Error(`GitHub 请求失败（${res.status}）：${msg}`);
    }
    return { status: res.status, data: json };
  }

  async function verifyToken(token) {
    const { data } = await apiFetch(`${GITHUB_API}/user`, { headers: apiHeaders(token) });
    return {
      login: data.login || "",
      name: data.name || data.login || "",
      html_url: data.html_url || "",
    };
  }

  async function findGist(token, gistId) {
    const headers = apiHeaders(token);
    const cleanId = (gistId || "").trim();
    if (cleanId) {
      const res = await apiFetch(`${GITHUB_API}/gists/${encodeURIComponent(cleanId)}`, { headers });
      return res.status === 404 ? null : res.data;
    }
    const res = await apiFetch(`${GITHUB_API}/gists?per_page=100`, { headers });
    const list = Array.isArray(res.data) ? res.data : [];
    const hit = list.find(
      (g) => (g.files && g.files[DEFAULT_GIST_FILE]) || g.description === DEFAULT_GIST_DESC
    );
    if (!hit) return null;
    const detail = await apiFetch(`${GITHUB_API}/gists/${encodeURIComponent(hit.id)}`, { headers });
    return detail.data;
  }

  async function pullGist(token, gistId) {
    const gist = await findGist(token, gistId);
    if (!gist) return { mode: "gist", gist_id: "", payload: null };
    const entry = gist.files && gist.files[DEFAULT_GIST_FILE];
    if (!entry) return { mode: "gist", gist_id: gist.id, payload: null };
    let content = entry.content || "";
    if (entry.truncated && entry.raw_url) {
      const rawRes = await fetch(entry.raw_url, { credentials: "omit" });
      if (!rawRes.ok) throw new Error("读取 Gist 同步文件失败（HTTP " + rawRes.status + "）。");
      content = await rawRes.text();
    }
    const payload = content.trim() ? JSON.parse(content) : null;
    return { mode: "gist", gist_id: gist.id, payload };
  }

  async function pushGist(token, payload, gistId, prechecked = false) {
    const headers = { ...apiHeaders(token), "Content-Type": "application/json" };
    const existing = prechecked ? (gistId ? { id: gistId } : null) : await findGist(token, gistId);
    const serialized = serializeForCloud(payload);
    const body = {
      description: DEFAULT_GIST_DESC,
      files: { [DEFAULT_GIST_FILE]: { content: serialized } },
    };
    let saved;
    if (existing) {
      const res = await apiFetch(`${GITHUB_API}/gists/${encodeURIComponent(existing.id)}`, {
        method: "PATCH",
        headers,
        body: JSON.stringify(body),
      });
      saved = res.data;
    } else {
      body.public = false;
      const res = await apiFetch(`${GITHUB_API}/gists`, {
        method: "POST",
        headers,
        body: JSON.stringify(body),
      });
      saved = res.data;
    }
    return { mode: "gist", gist_id: saved.id, html_url: saved.html_url || "" };
  }

  function validateRepo(repo) {
    const clean = (repo || "").trim().replace(/^\/+|\/+$/g, "");
    if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(clean)) {
      throw new Error("私有仓库格式应为 owner/repo（例如 alice/verba-folio-data）。");
    }
    return clean;
  }

  async function pullRepo(token, repo, branch = "main", path = DEFAULT_REPO_PATH) {
    const slug = validateRepo(repo);
    const cleanBranch = (branch || "main").trim() || "main";
    const encodedPath = (path || DEFAULT_REPO_PATH).split("/").map(encodeURIComponent).join("/");
    const headers = apiHeaders(token);
    const res = await apiFetch(
      `${GITHUB_API}/repos/${slug}/contents/${encodedPath}?ref=${encodeURIComponent(cleanBranch)}`,
      { headers }
    );
    if (res.status === 404 || !res.data) {
      return { mode: "repo", sha: null, payload: null };
    }
    let raw = res.data.content ? base64ToUtf8(res.data.content) : "";
    if (!raw && (res.data.download_url || res.data.encoding === "none")) {
      const download = await fetch(
        `${GITHUB_API}/repos/${slug}/contents/${encodedPath}?ref=${encodeURIComponent(cleanBranch)}`,
        { headers: { ...headers, Accept: "application/vnd.github.raw+json" } }
      );
      if (!download.ok) throw new Error("读取仓库同步文件失败（HTTP " + download.status + "）。");
      raw = await download.text();
    }
    const payload = raw.trim() ? JSON.parse(raw) : null;
    return { mode: "repo", sha: res.data.sha || null, payload };
  }

  async function pushRepo(token, repo, payload, branch = "main", path = DEFAULT_REPO_PATH, sha = null, prechecked = false) {
    const slug = validateRepo(repo);
    const cleanBranch = (branch || "main").trim() || "main";
    const encodedPath = (path || DEFAULT_REPO_PATH).split("/").map(encodeURIComponent).join("/");
    let currentSha = sha;
    if (!currentSha && !prechecked) {
      const existing = await pullRepo(token, slug, cleanBranch, path);
      currentSha = existing.sha;
    }
    const body = {
      message: `chore(sync): update Verba Folio snapshot (${payload.updated_at || Math.floor(Date.now() / 1000)})`,
      content: utf8ToBase64(serializeForCloud(payload)),
      branch: cleanBranch,
    };
    if (currentSha) body.sha = currentSha;
    const res = await apiFetch(`${GITHUB_API}/repos/${slug}/contents/${encodedPath}`, {
      method: "PUT",
      headers: { ...apiHeaders(token), "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return {
      mode: "repo",
      repo: slug,
      sha: (res.data.content && res.data.content.sha) || "",
      html_url: (res.data.content && res.data.content.html_url) || "",
    };
  }

  const remoteModes = ["webdav", "gitee_repo", "custom_http"];
  const giteeApi = "https://gitee.com/api/v5";

  function safeEndpoint(value) {
    const raw = String(value || "").trim();
    const match = /^(https?):\/\/([^/?#]+)/i.exec(raw);
    if (!match || /[\s\\#]/.test(raw) || match[2].includes("@")) {
      throw new Error("请输入完整 HTTPS URL，禁止内嵌账号、密码或片段。");
    }
    if (match[1].toLowerCase() === "http" && !/^(localhost|127\.0\.0\.1)(:\d+)?$/i.test(match[2])) {
      throw new Error("仅本机 localhost 或 127.0.0.1 可使用 HTTP。");
    }
    try { return new URL(raw); }
    catch { throw new Error("同步 URL 无效。"); }
  }

  function remotePath(value) {
    const parts = String(value || DEFAULT_REPO_PATH).trim().split("/");
    if (parts.some((part) => !part || part === "." || part === ".." || /[\\\u0000-\u001f]/.test(part))) {
      throw new Error("同步文件路径无效，请使用相对文件路径。");
    }
    return parts.map(encodeURIComponent).join("/");
  }

  function remoteEndpoint(config) {
    if (config.mode === "gitee_repo") {
      const repo = validateRepo(config.repo);
      if (repo.split("/").some((item) => item === "." || item === "..")) throw new Error("私有仓库格式应为 owner/repo。");
      const branch = config.branch || "master";
      if (/^[-.]|\.\.|@\{|[~^:?*\[\s\u0000-\u001f\u007f]/.test(branch) || branch.includes("\\") ||
          branch.split("/").some((part) => !part || part.startsWith(".") || part.endsWith(".") || part.endsWith(".lock"))) {
        throw new Error("Gitee 分支名无效，请填写已初始化的分支。");
      }
      return `${giteeApi}/repos/${repo}/contents/${remotePath(config.path)}`;
    }
    const url = safeEndpoint(config.url);
    if (config.mode === "webdav") {
      const file = remotePath(config.path);
      if (file.includes("/")) throw new Error("WebDAV 文件名不能包含目录。");
      const name = url.pathname.split("/").pop();
      if (!/\.json$/i.test(name) && name !== file) {
        url.pathname = url.pathname.replace(/\/?$/, "/") + file;
      }
    }
    return url.href;
  }

  function remoteHeaders(config) {
    const token = String(config.token || "").trim();
    const headers = { Accept: "application/json" };
    if (config.mode === "webdav") {
      const user = String(config.username || "").trim();
      if (!user || user.includes(":") || !token) throw new Error("请填写 WebDAV 用户名和应用密码。");
      headers.Authorization = `Basic ${utf8ToBase64(`${user}:${token}`)}`;
    } else if (token && config.mode === "custom_http") {
      headers.Authorization = `Bearer ${token}`;
    } else if (!token && config.mode === "gitee_repo") {
      throw new Error("请填写 Gitee 私人令牌。");
    }
    return headers;
  }

  async function storageFetch(url, options) {
    try {
      return await fetch(url, { ...options, credentials: "omit", redirect: "error" });
    } catch {
      throw new Error("连接失败或服务未开放 CORS。请检查地址与网络，在 Alist / Nextcloud 或自定义端点开放 CORS，或使用桌面端直连。");
    }
  }

  function storageStatus(res) {
    if (res.ok) return;
    const advice = {
      401: "认证失败，请检查用户名、应用密码或令牌。",
      403: "权限不足，请确认账号拥有同步文件的读写权限。",
      404: "找不到同步目标，请检查地址、仓库、分支及父目录。",
      409: "目标存在冲突，请检查父目录是否已建立，再拉取并合并。",
      412: "远端已更新，请重新执行双向同步，先拉取并合并。",
    };
    throw new Error(`同步失败（${res.status}）。${advice[res.status] || "请检查服务配置后重试。"}`);
  }

  function giteeReadUrl(url, config) {
    const query = new URLSearchParams({ access_token: config.token.trim() });
    if (!url.endsWith("/user")) query.set("ref", config.branch || "master");
    return `${url}?${query}`;
  }

  function validateCloudConfig(config) {
    if (config.passphrase) requireCrypto();
    if (!remoteModes.includes(config.mode)) return;
    remoteEndpoint(config);
    remoteHeaders(config);
  }

  async function verifyRemote(config) {
    const { mode, token } = config;
    if (!remoteModes.includes(mode)) return verifyToken(token);
    const url = remoteEndpoint(config);
    const headers = remoteHeaders(config);
    if (mode === "gitee_repo") {
      const res = await storageFetch(giteeReadUrl(`${giteeApi}/user`, config), { headers });
      storageStatus(res);
      const { login } = await res.json();
      if (typeof login !== "string" || !login) throw new Error("Gitee 身份验证未返回账号。");
      return { login };
    }
    let denied;
    if (mode === "webdav") {
      const target = new URL(url);
      target.pathname = target.pathname.replace(/[^/]+$/, "");
      for (const method of ["OPTIONS", "PROPFIND"]) {
        let probe;
        try {
          probe = await storageFetch(target.href, { method, headers: method === "PROPFIND" ? { ...headers, Depth: "0" } : headers });
        } catch { continue; }
        if (probe.ok && method === "PROPFIND") return { login: "" };
        if ([401, 403].includes(probe.status)) denied = probe;
      }
    }
    const file = await pullRemote(config);
    if (denied && !file.payload) storageStatus(denied);
    return { login: "" };
  }

  async function pullRemote(config) {
    if (config.passphrase) requireCrypto();
    const remote = await pullWire(config);
    return { ...remote, payload: await decryptPayload(remote.payload, config.passphrase) };
  }

  async function pullWire(config) {
    const { mode, token, repo, branch, path, gistId } = config;
    if (mode === "repo") return pullRepo(token, repo, branch, path);
    if (mode === "gist") return pullGist(token, gistId);
    const url = remoteEndpoint(config);
    const res = await storageFetch(mode === "gitee_repo" ? giteeReadUrl(url, config) : url, { headers: remoteHeaders(config) });
    if (res.status === 404) return { mode, payload: null };
    storageStatus(res);
    if (mode === "gitee_repo") {
      const file = await res.json();
      if (typeof file.content !== "string" || typeof file.sha !== "string" || !file.sha) {
        throw new Error("Gitee 同步目标必须是可读取的文件。");
      }
      return { mode, sha: file.sha, payload: parseRemoteJSON(base64ToUtf8(file.content)) };
    }
    return { mode, etag: res.headers.get("ETag"), payload: parseRemoteJSON(await res.text()) };
  }

  async function pushRemote(config, payload, remote) {
    const { mode, token, repo, branch, path } = config;
    const wire = await encryptPayload(payload, config.passphrase);
    // Check the current archive even for upload-only actions, before sending anything.
    const previous = remote || await pullRemote(config);
    if (mode === "repo") return pushRepo(token, repo, wire, branch, path, previous.sha, true);
    if (mode === "gist") return pushGist(token, wire, previous.gist_id, true);
    const url = remoteEndpoint(config);
    const headers = { ...remoteHeaders(config), "Content-Type": "application/json; charset=utf-8" };
    let body = serializeForCloud(wire);
    let method = "PUT";
    if (mode === "gitee_repo") {
      if (!previous.sha) method = "POST";
      body = JSON.stringify({ access_token: token.trim(), message: "Synchronize Verba Folio",
        branch: branch || "master", content: utf8ToBase64(body), ...(previous.sha ? { sha: previous.sha } : {}) });
    } else if (previous.etag) {
      headers["If-Match"] = previous.etag;
    }
    const res = await storageFetch(url, { method, headers, body });
    storageStatus(res);
    return { mode };
  }

  function cloudTarget(config) {
    const { mode, token, repo, branch, path, user, gistId, username } = config;
    try {
      if (remoteModes.includes(mode)) {
        remoteHeaders(config);
        return JSON.stringify([mode, remoteEndpoint(config), mode === "gitee_repo" ? branch || "master" : username || ""]);
      }
      if (!token) return "";
      return mode === "repo" ? JSON.stringify([mode, validateRepo(repo), branch || "main", path || DEFAULT_REPO_PATH])
        : JSON.stringify([mode, gistId || user || "auto"]);
    } catch { return ""; }
  }

  function cloudConfig(cloud) {
    const mode = cloud.mode || "gist";
    const passphrase = cloud.passphrases?.[mode] || "";
    if (!remoteModes.includes(mode)) {
      const { token, gistId, repo, branch, path, user } = cloud;
      return { mode, token, gistId, repo, branch, path, user, passphrase };
    }
    return { ...cloud.profiles?.[mode], mode, passphrase };
  }

  window.VerbaSyncProviders = {
    remoteEndpoint, validateCloudConfig, verifyRemote, pullRemote, pushRemote, cloudConfig, cloudTarget,
    verifyToken, pullGist, pushGist, pullRepo, pushRepo,
  };
})();
