// GitHub Cloud Sync & Snapshot Merge for Verba Folio Web Edition
(function () {
  const GITHUB_API = "https://api.github.com";
  const SYNC_FORMAT = "verba-folio-sync-1";
  const LAN_FORMAT = "cet-lan-snapshot-1";
  const DEFAULT_GIST_FILE = "verba-folio-sync.json";
  const DEFAULT_REPO_PATH = "verba-folio-sync.json";
  const DEFAULT_GIST_DESC = "Verba Folio Cloud Sync (素笺研习云端同步)";
  const MAX_CLOUD_BYTES = 9 * 1024 * 1024;
  const MAX_BACKUP_BYTES = 32 * 1024 * 1024;
  const skills = window.VerbaVocabStudy;
  const core = window.VerbaVocabCore;

  function serializeForCloud(payload, maxBytes = MAX_CLOUD_BYTES) {
    const study = payload.snapshot && payload.snapshot.vocab_study;
    if (study) skills.checkSyncStudy(study);
    for (const row of payload.snapshot?.vocabulary || []) if (Object.hasOwn(row, "tags")) core.normalizeTags(row.tags, true);
    const text = JSON.stringify(payload);
    if (new TextEncoder().encode(text).byteLength > maxBytes) {
      throw new Error(maxBytes === MAX_CLOUD_BYTES ? "云端同步文件超过 9 MiB，请使用文件备份。" : "备份文件超过 32 MiB。");
    }
    return text;
  }

  function bytesToBase64(bytes) {
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  function utf8ToBase64(text) { return bytesToBase64(new TextEncoder().encode(text)); }

  function base64ToBytes(b64) {
    const clean = (b64 || "").replace(/\s+/g, "");
    const binary = atob(clean);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) {
      bytes[i] = binary.charCodeAt(i);
    }
    return bytes;
  }

  function base64ToUtf8(b64) { return new TextDecoder("utf-8").decode(base64ToBytes(b64)); }

  const ENCRYPTED_FORMAT = "verba-folio-encrypted-1";
  const KDF = "PBKDF2-SHA256", ITERATIONS = 210000, CIPHER = "AES-256-GCM";

  function requireCrypto() {
    if (!globalThis.crypto?.subtle || !globalThis.crypto?.getRandomValues) {
      throw new Error("当前环境不支持 Web Crypto。请使用 HTTPS 或本机安全页面进行加密同步。");
    }
    return globalThis.crypto;
  }

  async function syncKey(crypto, passphrase, salt) {
    const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(passphrase), "PBKDF2", false, ["deriveKey"]);
    return crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations: ITERATIONS },
      key, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  }

  async function encryptPayload(payload, passphrase, maxBytes = MAX_CLOUD_BYTES) {
    if (!passphrase) return payload;
    const crypto = requireCrypto();
    const salt = crypto.getRandomValues(new Uint8Array(16));
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const key = await syncKey(crypto, passphrase, salt);
    const data = new TextEncoder().encode(serializeForCloud(payload, maxBytes));
    const encrypted = await crypto.subtle.encrypt({ name: "AES-GCM", iv, tagLength: 128 }, key, data);
    const envelope = { format: ENCRYPTED_FORMAT, version: 1, kdf: KDF, iterations: ITERATIONS,
      salt: bytesToBase64(salt), cipher: CIPHER, iv: bytesToBase64(iv), ciphertext: bytesToBase64(new Uint8Array(encrypted)) };
    serializeForCloud(envelope, maxBytes);
    return envelope;
  }

  async function decryptPayload(payload, passphrase, maxBytes = MAX_CLOUD_BYTES) {
    if (payload?.format !== ENCRYPTED_FORMAT) return payload;
    if (!passphrase) throw new Error("云端档案已加密，请填写同步口令。");
    const crypto = requireCrypto();
    const invalid = () => new Error("云端加密信封格式无效或版本不受支持。");
    if (payload.version !== 1 || payload.kdf !== KDF || payload.iterations !== ITERATIONS || payload.cipher !== CIPHER) throw invalid();
    const decode = (base64, max) => {
      if (typeof base64 !== "string" || base64.length > max || !/^[A-Za-z0-9+/]+={0,2}$/.test(base64) || base64.length % 4) throw invalid();
      const bytes = base64ToBytes(base64);
      if (bytesToBase64(bytes) !== base64) throw invalid();
      return bytes;
    };
    const salt = decode(payload.salt, 24);
    const iv = decode(payload.iv, 16);
    const ciphertext = decode(payload.ciphertext, maxBytes);
    if (salt.length !== 16 || iv.length !== 12 || ciphertext.length < 16) throw invalid();
    const key = await syncKey(crypto, passphrase, salt);
    let clear;
    try { clear = await crypto.subtle.decrypt({ name: "AES-GCM", iv, tagLength: 128 }, key, ciphertext); }
    catch { throw new Error("同步口令错误，或云端加密档案已损坏。"); }
    let decoded;
    try { decoded = parseRemoteJSON(new TextDecoder("utf-8", { fatal: true }).decode(clear)); }
    catch { throw invalid(); }
    if (!decoded || decoded.format === ENCRYPTED_FORMAT) throw invalid();
    return decoded;
  }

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

  function parseRemoteJSON(text) {
    if (!text.trim()) return null;
    let data;
    try { data = JSON.parse(text); } catch { throw new Error("云端同步文件不是有效的 JSON。"); }
    if (!core.isObject(data)) throw new Error("云端同步数据格式无效。");
    return data;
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

  function trackChanges(cloud, before, after) {
    if (before !== after) cloud.revision = (cloud.revision || 0) + 1;
  }

  function markSynced(cloud, target, revision, at) {
    if (target) cloud.checkpoints = { ...cloud.checkpoints, [target]: { revision, at } };
  }

  function hasUnsynced(cloud, target) {
    return !!target && (cloud.revision || 0) > (cloud.checkpoints?.[target]?.revision || 0);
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

  function normalizeSnapshot(raw, strict = false) {
    const snap = core.isObject(raw) ? raw : {};
    const study = core.isObject(snap.study) ? snap.study : null;
    const vocabulary = Array.isArray(snap.vocabulary) ? snap.vocabulary : [];
    if (strict && Object.prototype.hasOwnProperty.call(snap, "vocab_study")) skills.checkSyncStudy(snap.vocab_study);
    const progress = Object.prototype.hasOwnProperty.call(snap, "vocab_study")
      ? skills.normalize(snap.vocab_study, strict) : skills.normalize({});
    return {
      format: LAN_FORMAT,
      study,
      vocabulary: vocabulary.filter((w) => core.isObject(w) && typeof w.term === "string" && w.term.trim())
        .map((row) => normalizeCard(row, strict)),
      ...(Object.values(progress).some((part) => Object.keys(part).length) ? { vocab_study: progress } : {}),
    };
  }

  function normalizeCard(row, strict = false) {
    const { usphone, ukphone, book_id, wrong_count, letter_mistakes, ...card } = row;
    const optional = core.normalizeWord(row) || {};
    for (const key of ["usphone", "ukphone", "book_id"]) {
      if (optional[key]) card[key] = optional[key];
    }
    card.tags = Object.hasOwn(row, "tags") ? core.normalizeTags(row.tags, strict) : [];
    return { ...card, reviewed_at: Number(card.reviewed_at) || 0, ...skills.cardMistakes({ ...(wrong_count === undefined ? {} : { wrong_count }),
      ...(letter_mistakes === undefined ? {} : { letter_mistakes }) }) };
  }

  function cardRank(row) {
    const time = (value) => Math.min(4102444800, Math.max(0, Number(value) || 0));
    return [time(row.updated_at), time(row.due), Math.min(4, Math.max(0, Number(row.stage) || 0)),
      Boolean(row.meaning), String(row.meaning || "")];
  }

  function wordContexts(...groups) {
    const contexts = new Map();
    for (const group of groups) {
      if (!Array.isArray(group)) continue;
      for (const item of group.slice(0, 24)) {
        if (!core.isObject(item)) continue;
        const row = {};
        for (const [field, limit] of [["paper_key", 250], ["uid", 300], ["title", 200], ["sentence", 800], ["section", 32]]) {
          row[field] = core.textField(item[field], limit);
        }
        if (!row.paper_key || !row.uid || !row.sentence) continue;
        if (Number.isFinite(item.audio_pos) && item.audio_pos >= 0 && item.audio_pos <= 36000) {
          row.audio_pos = Math.round(item.audio_pos * 100) / 100;
        }
        const key = JSON.stringify([row.uid, row.sentence, row.audio_pos]);
        if (!contexts.has(key)) contexts.set(key, row);
      }
    }
    return Array.from(contexts.values()).slice(0, 12);
  }

  function mergeVocabulary(left, right, progress) {
    const cards = new Map();
    for (const card of [...left, ...right]) {
      const key = core.wordKey(card.term);
      const previous = cards.get(key);
      if (!previous) {
        cards.set(key, card);
        continue;
      }
      const a = cardRank(card);
      const b = cardRank(previous);
      const difference = a.findIndex((value, index) => value !== b[index]);
      const next = difference !== -1 && a[difference] > b[difference] ? card : previous;
      const other = next === card ? previous : card;
      const result = { ...other, ...next, ...skills.mergeCardMistakes(previous, card) };
      if (previous.tags || card.tags) result.tags = core.mergeTags(previous, card);
      const contexts = wordContexts(next.contexts, other.contexts);
      if (contexts.length) result.contexts = contexts;
      result.reviewed_at = Math.max(Number(previous.reviewed_at) || 0, Number(card.reviewed_at) || 0);
      cards.set(key, result);
    }
    return Array.from(cards.values(), (card) => skills.projectWord(progress, card));
  }

  function normalizeWebRecords(raw, strict = false) {
    const rec = core.isObject(raw) ? raw : {};
    if (strict && raw !== undefined && !core.isObject(raw)) throw new Error("web_records 应为对象。");
    const list = (field, valid) => {
      if (strict && field in rec && (!Array.isArray(rec[field]) ||
          rec[field].some((row) => !core.isObject(row) || !valid(row)))) throw new Error("web_records." + field + " 含无效记录。");
      return Array.isArray(rec[field]) ? rec[field].filter((row) => core.isObject(row) && valid(row)) : [];
    };
    const id = (value) => typeof value === "string" && value.length > 0 && value.length <= 300;
    const compositionId = (value) => typeof value === "string" && value.length > 0 && Array.from(value).length <= 300;
    const stamp = (value) => Number.isFinite(value) && value >= 0 && value <= 4102444800;
    return {
      bookmarks: list("bookmarks", (row) => (id(row.uid) || id(row.paper_key)) && stamp(row.updated_at ?? 0)),
      notes: list("notes", (row) => (id(row.uid) || id(row.paper_key)) && typeof row.note === "string" && stamp(row.updated_at ?? 0)),
      attempts: list("attempts", (row) => id(row.uid) && typeof row.chosen === "string" &&
        stamp(row.submitted_at ?? 0) && [0, 1, false, true].includes(row.is_correct) &&
          (!("round_finished" in row) || typeof row.round_finished === "boolean")),
      highlights: list("highlights", (row) => compositionId(row.id) && compositionId(row.paper_key) &&
        ["passage", "transcript"].includes(row.target) && Number.isInteger(row.start) && Number.isInteger(row.end) &&
        row.start >= 0 && row.end > row.start && row.end <= 3000000 &&
        typeof row.text === "string" && row.text.length === row.end - row.start && row.text.length <= 8000 &&
        ![row.id, row.paper_key, row.text].some((value) => /[\uD800-\uDFFF]/u.test(value)) &&
        ["yellow", "green", "blue"].includes(row.color) &&
        typeof row.note === "string" && Array.from(row.note).length <= 4000 && !/[\uD800-\uDFFF]/u.test(row.note) &&
        typeof row.deleted === "boolean" && stamp(row.updated_at))
        .map(({ id, paper_key, target, start, end, text, color, note, deleted, updated_at }) =>
          ({ id, paper_key, target, start, end, text, color, note, deleted, updated_at })),
      compositions: list("compositions", (row) => compositionId(row.uid) && compositionId(row.paper_key) &&
        ["writing", "translation"].includes(row.type) && typeof row.draft === "string" &&
        typeof row.ai_feedback === "string" && stamp(row.updated_at) &&
        (!("completed_at" in row) || stamp(row.completed_at)) && Array.isArray(row.rubric_checks) &&
        row.rubric_checks.every((i) => Number.isInteger(i) && i >= 0 && i < 20))
        .map(({ uid, paper_key, type, draft, rubric_checks, ai_feedback, updated_at, completed_at }) => ({
          uid, paper_key, type, draft, rubric_checks: [...new Set(rubric_checks)].sort((a, b) => a - b), ai_feedback, updated_at,
          ...(completed_at === undefined ? {} : { completed_at }),
        })),
      mastery: list("mastery", (row) => id(row.uid) && typeof row.resolved === "boolean" && stamp(row.updated_at))
        .map(({ uid, resolved, updated_at }) => ({ uid, resolved, updated_at })),
    };
  }

  function mergeMastery(left, right) {
    const rows = new Map();
    for (const row of [...left, ...right]) {
      const previous = rows.get(row.uid);
      if (!previous || row.updated_at > previous.updated_at ||
          (row.updated_at === previous.updated_at && row.resolved && !previous.resolved)) rows.set(row.uid, row);
    }
    return Array.from(rows.values()).sort((a, b) => a.uid < b.uid ? -1 : Number(a.uid > b.uid));
  }

  function mergeCompositions(left, right) {
    const key = (row) => JSON.stringify([row.paper_key, row.uid]);
    const compare = (a, b) => a === b ? 0 : a > b ? 1 : -1;
    const rank = (row) => [row.updated_at, row.type, row.draft, row.ai_feedback, row.rubric_checks.join(","), row.completed_at ?? -1];
    const rows = new Map();
    for (const row of [...left, ...right]) {
      const prior = rows.get(key(row));
      const a = rank(row);
      const b = prior && rank(prior);
      const index = b ? a.findIndex((value, i) => value !== b[i]) : -1;
      const winner = !prior || (index >= 0 && compare(a[index], b[index]) > 0) ? row : prior;
      const completed = Math.max(prior?.completed_at ?? -1, row.completed_at ?? -1);
      rows.set(key(row), completed < 0 ? winner : { ...winner, completed_at: completed });
    }
    return [...rows.values()].sort((a, b) => compare(a.paper_key, b.paper_key) || compare(a.uid, b.uid));
  }

  function mergeHighlights(left, right) {
    const rows = new Map();
    const compare = (a, b) => a === b ? 0 : a < b ? -1 : 1;
    const rank = (row) => [row.updated_at, row.deleted, row.target, row.start, row.end, row.text, row.color, row.note];
    for (const row of [...left, ...right]) {
      const key = JSON.stringify([row.paper_key, row.id]);
      const prior = rows.get(key);
      if (!prior) { rows.set(key, row); continue; }
      const previous = rank(prior);
      const next = rank(row);
      const i = next.findIndex((value, index) => value !== previous[index]);
      if (i !== -1 && compare(next[i], previous[i]) > 0) rows.set(key, row);
    }
    return [...rows.values()].sort((a, b) => compare(a.paper_key, b.paper_key) || compare(a.id, b.id));
  }

  const NATIVE_TABLES = ["sessions", "wrong_book", "favorites", "notes", "text_marks", "manual_fixes"];
  const nativeStamp = (value) => (Date.parse(value) || 0) / 1000;
  function mergeNativeStudy(left, right) {
    if (left?.format !== "cet6-backup" || right?.format !== "cet6-backup") return right || left || null;
    const sessions = new Map();
    const refs = [];
    const rank = (row) => [Boolean(row.submitted_at), nativeStamp(row.submitted_at || row.updated_at), row.state_revision || 0];
    const newer = (a, b) => {
      const first = rank(a), second = rank(b);
      const difference = first.findIndex((value, index) => value !== second[index]);
      return difference >= 0 && first[difference] > second[difference];
    };
    for (const study of [left, right]) {
      const ids = new Map();
      for (const row of study.sessions) {
        const key = row.session_key || JSON.stringify([row.paper_key, row.started_at, row.mode, row.scope_json, row.answers_json]);
        const prior = sessions.get(key);
        if (!prior || newer(row, prior)) sessions.set(key, row);
        ids.set(row.id, key);
      }
      refs.push(ids);
    }
    const ids = new Map();
    const merged = { ...left, ...right, sessions: Array.from(sessions, ([key, row], index) => {
      ids.set(key, index + 1);
      return { ...row, id: index + 1 };
    }) };
    for (const table of NATIVE_TABLES.slice(1)) {
      const records = new Map();
      [left, right].forEach((study, side) => {
        for (const original of study[table] || []) {
          const row = { ...original };
          const key = table === "manual_fixes" ? JSON.stringify([row.uid, row.field]) :
            table === "text_marks" ? JSON.stringify([row.uid, row.paper_key, row.text, row.created_at]) : row.uid;
          const prior = records.get(key);
          if (table === "wrong_book") {
            row.session_id = ids.get(refs[side].get(row.session_id)) ?? null;
            row.first_wrong_at ??= null;
            row.last_wrong_at ??= null;
            if (prior) {
              const latest = nativeStamp(row.updated_at || row.last_wrong_at) > nativeStamp(prior.updated_at || prior.last_wrong_at) ? row : prior;
              const last = nativeStamp(row.last_wrong_at) > nativeStamp(prior.last_wrong_at) ? row : prior;
              records.set(key, { ...latest, session_id: last.session_id, last_wrong_at: last.last_wrong_at,
                first_wrong_at: [row.first_wrong_at, prior.first_wrong_at].filter(Boolean).sort()[0] ?? null,
                wrong_count: Math.max(row.wrong_count, prior.wrong_count) });
              continue;
            }
          }
          if (!prior || nativeStamp(row.updated_at || row.created_at) > nativeStamp(prior.updated_at || prior.created_at)) records.set(key, row);
        }
      });
      merged[table] = Array.from(records.values(), (row, index) => table === "text_marks" ? { ...row, id: index + 1 } : row);
    }
    return merged;
  }

  function validateNativeArchive(study) {
    if (!core.isObject(study) || study.format !== "cet6-backup" || study.version !== 1) {
      throw new Error("桌面练习记录 study 格式无效。");
    }
    for (const field of NATIVE_TABLES) {
      if (field === "text_marks" && !(field in study)) continue;
      const rows = study[field];
      if (!Array.isArray(rows) || rows.some((row) => !core.isObject(row))) {
        throw new Error("桌面练习记录 study." + field + " 格式无效。");
      }
      if (field === "sessions") {
        if (rows.some((row) => !Number.isInteger(row.id) || row.id < 1 || typeof row.paper_key !== "string")) {
          throw new Error("桌面练习会话的编号或试卷格式无效。");
        }
      } else if (field !== "text_marks" && rows.some((row) => typeof row.uid !== "string" || !row.uid)) {
        throw new Error("桌面练习记录 study." + field + " 含无效题目标识。");
      }
    }
  }

  function validateBackupObject(raw) {
    if (raw?.format === "cet6-backup") raw = { format: LAN_FORMAT, study: raw, vocabulary: [] };
    else if (raw?.format === "cet-practice-qt-backup") raw = { ...raw, format: LAN_FORMAT };
    if (!core.isObject(raw) || ![SYNC_FORMAT, LAN_FORMAT].includes(raw.format)) throw new Error("无法识别学习档案格式。");
    let snap = raw.format === SYNC_FORMAT ? raw.snapshot : raw;
    if (!core.isObject(snap) || snap.format !== LAN_FORMAT || !Array.isArray(snap.vocabulary) || snap.vocabulary.length > 30000) {
      throw new Error("学习档案缺少有效的 snapshot 或 vocabulary。");
    }
    if (!("vocab_study" in snap) && "vocab_study" in raw) snap = { ...snap, vocab_study: raw.vocab_study };
    for (const [index, row] of snap.vocabulary.entries()) {
      if (!core.isObject(row) || !core.normalizeWord(row) || (row.meaning !== undefined && typeof row.meaning !== "string") ||
          ["stage", "due", "updated_at", "reviewed_at"].some((field) => field in row && !Number.isFinite(row[field])) ||
          ("book_id" in row && !core.validBookId(row.book_id)) ||
          ("contexts" in row && (!Array.isArray(row.contexts) || row.contexts.some((item) => wordContexts([item]).length !== 1)))) {
        throw new Error("vocabulary[" + index + "] 格式无效。");
      }
      skills.cardMistakes(row, true);
    }
    if (snap.study !== null) validateNativeArchive(snap.study);
    normalizeSnapshot(snap, true);
    normalizeWebRecords(raw.web_records, true);
    return raw;
  }

  function parseBackupJson(text) {
    if (new TextEncoder().encode(text).byteLength > MAX_BACKUP_BYTES) throw new Error("备份文件超过 32 MiB。");
    try { return JSON.parse(text.replace(/^\uFEFF/, "")); }
    catch { throw new Error("文件不是有效的 JSON。"); }
  }

  function parseBackup(text) {
    return validateBackupObject(parseBackupJson(text));
  }

  async function serializeBackupAsync(payload, passphrase = "") {
    if (!passphrase) return JSON.stringify(payload, null, 2);
    const envelope = await encryptPayload(payload, passphrase, MAX_BACKUP_BYTES);
    return JSON.stringify(envelope, null, 2);
  }

  async function parseBackupAsync(text, passphrase = "") {
    let raw = parseBackupJson(text);
    if (raw?.format === ENCRYPTED_FORMAT) raw = await decryptPayload(raw, passphrase, MAX_BACKUP_BYTES);
    return validateBackupObject(raw);
  }

  function mergeByKey(a, b, keyFn) {
    const map = new Map();
    [...(a || []), ...(b || [])].forEach((item) => {
      if (!item || typeof item !== "object") return;
      const k = keyFn(item);
      const prev = map.get(k);
      if (!prev) {
        map.set(k, item);
        return;
      }
      const prevTs = Number(prev.updated_at || prev.reviewed_at || prev.submitted_at || 0);
      const nextTs = Number(item.updated_at || item.reviewed_at || item.submitted_at || 0);
      map.set(k, nextTs >= prevTs ? { ...prev, ...item } : prev);
    });
    return Array.from(map.values());
  }

  function mergeState(localSnap, localWebRecords, remotePayload, fromCloud = true) {
    if (remotePayload?.format === ENCRYPTED_FORMAT) throw new Error("请先解密云端档案。");
    const aSnap = normalizeSnapshot(localSnap);
    const aWeb = normalizeWebRecords(localWebRecords);
    if (!remotePayload || typeof remotePayload !== "object") {
      return { snapshot: aSnap, web_records: aWeb };
    }
    let rawRemoteSnap = "snapshot" in remotePayload ? remotePayload.snapshot : remotePayload;
    if (core.isObject(rawRemoteSnap) && !("vocab_study" in rawRemoteSnap) && "vocab_study" in remotePayload) {
      rawRemoteSnap = { ...rawRemoteSnap, vocab_study: remotePayload.vocab_study };
    }
    const bSnap = normalizeSnapshot(rawRemoteSnap, fromCloud);
    const remoteRecords = remotePayload.web_records;
    if (fromCloud && core.isObject(remoteRecords) && Object.hasOwn(remoteRecords, "highlights")) {
      normalizeWebRecords({ highlights: remoteRecords.highlights }, true);
    }
    const bWeb = normalizeWebRecords(remoteRecords);
    const progress = skills.merge(aSnap.vocab_study, bSnap.vocab_study);
    const vocabulary = mergeVocabulary(aSnap.vocabulary, bSnap.vocabulary, progress);
    const study = mergeNativeStudy(aSnap.study, bSnap.study);

    const web_records = {
      bookmarks: mergeByKey(aWeb.bookmarks, bWeb.bookmarks, (x) => x.uid || `${x.paper_key}::${x.q_no}`),
      notes: mergeByKey(aWeb.notes, bWeb.notes, (x) => x.uid || x.paper_key),
      attempts: mergeByKey(
        aWeb.attempts,
        bWeb.attempts,
        (x) => `${x.uid || ""}::${x.submitted_at || ""}::${x.chosen || ""}`
      ),
      mastery: mergeMastery(aWeb.mastery, bWeb.mastery),
      compositions: mergeCompositions(aWeb.compositions, bWeb.compositions),
      highlights: mergeHighlights(aWeb.highlights, bWeb.highlights),
    };
    return {
      snapshot: { format: LAN_FORMAT, study, vocabulary,
        ...(Object.values(progress).some((part) => Object.keys(part).length) ? { vocab_study: progress } : {}) },
      web_records,
    };
  }

  function createSyncGate(clock = () => Date.now(), cooldown = 30000) {
    let busy = false, last = -Infinity;
    return {
      get busy() { return busy; },
      delay: () => Math.max(0, cooldown - (clock() - last)),
      begin(automatic = false) {
        if (busy || (automatic && clock() - last < cooldown)) return false;
        busy = true;
        last = clock();
        return true;
      },
      finish() { busy = false; },
    };
  }

  const previewFields = {
    vocabulary: (row) => core.wordKey(row.term),
    highlights: (row) => JSON.stringify([row.paper_key, row.id]),
    compositions: (row) => JSON.stringify([row.paper_key, row.uid]),
    mastery: (row) => row.uid,
  };

  function stableRecord(value) {
    if (Array.isArray(value)) return value.map(stableRecord);
    if (!core.isObject(value)) return value;
    return Object.fromEntries(Object.keys(value).sort().map((key) => [key, stableRecord(value[key])]));
  }

  function diffSyncPreview(snapshot, records, remote) {
    const merged = mergeState(snapshot, records, remote);
    const summarize = (snap, web) => Object.fromEntries(Object.entries(previewFields).map(([field, key]) => {
      const vocab = field === "vocabulary";
      const rows = vocab ? merged.snapshot.vocabulary : merged.web_records[field];
      const previous = new Map((vocab ? snap.vocabulary : web[field]).map((row) => [key(row), row]));
      const comparable = (row) => vocab ? { ...row, tags: row.tags || [],
        stage: Number(row.stage) || 0, due: Number(row.due) || 0, updated_at: Number(row.updated_at) || 0,
        meaning: row.meaning || "", contexts: wordContexts(row.contexts).map((item) => JSON.stringify(stableRecord(item))).sort(),
      } : row;
      const counts = { added: 0, updated: 0 };
      for (const row of rows) {
        const prior = previous.get(key(row));
        if (!prior) counts.added++;
        else if (JSON.stringify(stableRecord(comparable(prior))) !== JSON.stringify(stableRecord(comparable(row)))) counts.updated++;
      }
      return [field, counts];
    }));
    return {
      incoming: summarize(normalizeSnapshot(snapshot), normalizeWebRecords(records)),
      outgoing: summarize(normalizeSnapshot(remote?.snapshot || remote), normalizeWebRecords(remote?.web_records)),
    };
  }

  function buildPayload(snapshot, webRecords, userLogin) {
    return {
      format: SYNC_FORMAT,
      lan_format: LAN_FORMAT,
      updated_at: Math.floor(Date.now() / 1000),
      client: "web",
      user: userLogin || "",
      version: "3.5.0",
      snapshot: normalizeSnapshot(snapshot),
      web_records: normalizeWebRecords(webRecords),
    };
  }

  window.VerbaSync = {
    SYNC_FORMAT,
    LAN_FORMAT,
    ENCRYPTED_FORMAT,
    diffSyncPreview, createSyncGate, encryptPayload, decryptPayload, serializeBackupAsync, parseBackupAsync,
    remoteEndpoint, validateCloudConfig, verifyRemote, pullRemote, pushRemote, cloudConfig, cloudTarget,
    trackChanges, markSynced, hasUnsynced,
    verifyToken,
    pullGist,
    pushGist,
    pullRepo,
    pushRepo,
    normalizeSnapshot,
    normalizeWebRecords,
    mergeMastery,
    mergeCompositions,
    mergeHighlights,
    parseBackup,
    mergeState,
    buildPayload,
    wordContexts,
  };
})();
