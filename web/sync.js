// GitHub Cloud Sync & Snapshot Merge for Verba Folio Web Edition
(function () {
  const GITHUB_API = "https://api.github.com";
  const SYNC_FORMAT = "verba-folio-sync-1";
  const LAN_FORMAT = "cet-lan-snapshot-1";
  const DEFAULT_GIST_FILE = "verba-folio-sync.json";
  const DEFAULT_REPO_PATH = "verba-folio-sync.json";
  const DEFAULT_GIST_DESC = "Verba Folio Cloud Sync (素笺研习云端同步)";
  const MAX_CLOUD_BYTES = 9 * 1024 * 1024;
  const skills = window.VerbaVocabStudy;
  const core = window.VerbaVocabCore;

  function serializeForCloud(payload) {
    const study = payload.snapshot && payload.snapshot.vocab_study;
    if (study) skills.checkSyncStudy(study);
    const text = JSON.stringify(payload);
    if (new TextEncoder().encode(text).byteLength > MAX_CLOUD_BYTES) {
      throw new Error("云端同步文件超过 9 MiB，请使用文件备份。");
    }
    return text;
  }

  function utf8ToBase64(text) {
    const bytes = new TextEncoder().encode(text);
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  function base64ToUtf8(b64) {
    const clean = (b64 || "").replace(/\s+/g, "");
    const binary = atob(clean);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) {
      bytes[i] = binary.charCodeAt(i);
    }
    return new TextDecoder("utf-8").decode(bytes);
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

  async function pushGist(token, payload, gistId) {
    const headers = { ...apiHeaders(token), "Content-Type": "application/json" };
    const existing = await findGist(token, gistId);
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

  async function pushRepo(token, repo, payload, branch = "main", path = DEFAULT_REPO_PATH, sha = null) {
    const slug = validateRepo(repo);
    const cleanBranch = (branch || "main").trim() || "main";
    const encodedPath = (path || DEFAULT_REPO_PATH).split("/").map(encodeURIComponent).join("/");
    let currentSha = sha;
    if (!currentSha) {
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
        .map((row) => normalizeCard(row)),
      ...(Object.values(progress).some((part) => Object.keys(part).length) ? { vocab_study: progress } : {}),
    };
  }

  function normalizeCard(row) {
    const { usphone, ukphone, book_id, wrong_count, letter_mistakes, ...card } = row;
    const optional = core.normalizeWord(row) || {};
    for (const key of ["usphone", "ukphone", "book_id"]) {
      if (optional[key]) card[key] = optional[key];
    }
    return { ...card, ...skills.cardMistakes({ ...(wrong_count === undefined ? {} : { wrong_count }),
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
      const contexts = wordContexts(next.contexts, other.contexts);
      if (contexts.length) result.contexts = contexts;
      result.reviewed_at = Math.max(Number(previous.reviewed_at) || 0, Number(card.reviewed_at) || 0);
      cards.set(key, result);
    }
    return Array.from(cards.values(), (card) => skills.projectWord(progress, card));
  }

  function normalizeWebRecords(raw) {
    const rec = Object.assign({}, raw || {});
    return {
      bookmarks: Array.isArray(rec.bookmarks) ? rec.bookmarks : [],
      notes: Array.isArray(rec.notes) ? rec.notes : [],
      attempts: Array.isArray(rec.attempts) ? rec.attempts : [],
    };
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
    const bWeb = normalizeWebRecords(remotePayload.web_records);
    const progress = skills.merge(aSnap.vocab_study, bSnap.vocab_study);
    const vocabulary = mergeVocabulary(aSnap.vocabulary, bSnap.vocabulary, progress);
    const study = bSnap.study || aSnap.study || null;

    const web_records = {
      bookmarks: mergeByKey(aWeb.bookmarks, bWeb.bookmarks, (x) => x.uid || `${x.paper_key}::${x.q_no}`),
      notes: mergeByKey(aWeb.notes, bWeb.notes, (x) => x.uid || x.paper_key),
      attempts: mergeByKey(
        aWeb.attempts,
        bWeb.attempts,
        (x) => `${x.uid || ""}::${x.submitted_at || ""}::${x.chosen || ""}`
      ),
    };
    return {
      snapshot: { format: LAN_FORMAT, study, vocabulary,
        ...(Object.values(progress).some((part) => Object.keys(part).length) ? { vocab_study: progress } : {}) },
      web_records,
    };
  }

  function buildPayload(snapshot, webRecords, userLogin) {
    return {
      format: SYNC_FORMAT,
      lan_format: LAN_FORMAT,
      updated_at: Math.floor(Date.now() / 1000),
      client: "web",
      user: userLogin || "",
      version: "2.6.0",
      snapshot: normalizeSnapshot(snapshot),
      web_records: normalizeWebRecords(webRecords),
    };
  }

  window.VerbaSync = {
    SYNC_FORMAT,
    LAN_FORMAT,
    verifyToken,
    pullGist,
    pushGist,
    pullRepo,
    pushRepo,
    normalizeSnapshot,
    normalizeWebRecords,
    mergeState,
    buildPayload,
    wordContexts,
  };
})();
