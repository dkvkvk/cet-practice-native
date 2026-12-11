// Listening player shared by built-in and imported workbench papers.
(function (root) {
  "use strict";

  function transcriptSentences(text) {
    const clean = String(text || "").trim();
    if (!clean) return [];
    if (typeof Intl.Segmenter === "function") {
      return [...new Intl.Segmenter("en", { granularity: "sentence" }).segment(clean)].map(({ segment }) => segment.trim()).filter(Boolean);
    }
    return clean.split(/(?<=[.!?])\s+/).filter(Boolean);
  }

  function diffTranscript(expected, typed) {
    const words = (text) => String(text).match(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu) || [];
    const key = (word) => word.toLowerCase().replace(/['’]/g, "");
    const gold = words(expected);
    const input = words(typed);
    const a = gold.map(key), b = input.map(key);
    const distance = Array.from({ length: a.length + 1 }, () => new Uint32Array(b.length + 1));
    for (let i = a.length; i >= 0; i--) {
      for (let j = b.length; j >= 0; j--) {
        distance[i][j] = i === a.length ? b.length - j : j === b.length ? a.length - i
          : a[i] === b[j] ? distance[i + 1][j + 1]
          : 1 + Math.min(distance[i + 1][j], distance[i][j + 1], distance[i + 1][j + 1]);
      }
    }
    const rows = [];
    let i = 0, j = 0;
    while (i < a.length || j < b.length) {
      if (i < a.length && j < b.length && a[i] === b[j]) rows.push({ kind: "match", expected: gold[i++], typed: input[j++] });
      else if (i < a.length && distance[i][j] === 1 + distance[i + 1][j]) rows.push({ kind: "missing", expected: gold[i++] });
      else if (j < b.length && distance[i][j] === 1 + distance[i][j + 1]) rows.push({ kind: "extra", typed: input[j++] });
      else rows.push({ kind: "spelling", expected: gold[i++], typed: input[j++] });
    }
    return { rows, accuracy: a.length ? Math.max(0, Math.round(100 * (1 - distance[0][0] / a.length))) : b.length ? 0 : 100 };
  }

  function attachDictation(panel, paper, { audio, rate, ready, active, status, collectWord }) {
    const sentences = transcriptSentences(paper.transcript);
    if (!sentences.length) return () => {};
    const form = document.createElement("form");
    form.className = "listening-dictation";
    form.hidden = true;
    form.innerHTML = `
      <div class="row">
        <button type="button" class="btn-quiet" data-line-prev>上一句</button>
        <output data-line-count></output>
        <button type="button" class="btn-quiet" data-line-next>下一句</button>
        <button type="button" class="btn-secondary" data-line-play>播放本句</button>
      </div>
      <textarea class="textarea-control" aria-label="逐句听写输入" maxlength="1600" rows="3"></textarea>
      <button type="submit" class="btn-primary">核对本句</button>
      <div data-line-result aria-live="polite"></div>`;
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "btn-secondary";
    toggle.textContent = "逐句听写";
    toggle.setAttribute("aria-expanded", "false");
    panel.append(toggle, form);
    const find = (selector) => form.querySelector(selector);
    const entry = find("textarea");
    const result = find("[data-line-result]");
    const drafts = new Map();
    let index = 0, utterance = null;
    const synth = root.speechSynthesis;
    const stop = () => {
      if (utterance) {
        utterance = null;
        synth.cancel();
      }
    };
    const refresh = () => {
      find("[data-line-count]").textContent = `${index + 1} / ${sentences.length}`;
      find("[data-line-prev]").disabled = !index;
      find("[data-line-next]").disabled = index + 1 === sentences.length;
      entry.value = drafts.get(index) || "";
      result.replaceChildren();
    };
    const move = (delta) => {
      stop();
      audio.pause();
      index += delta;
      refresh();
    };
    toggle.onclick = () => {
      form.hidden = !form.hidden;
      toggle.setAttribute("aria-expanded", String(!form.hidden));
      if (form.hidden) stop();
      else entry.focus({ preventScroll: true });
    };
    entry.oninput = () => { drafts.set(index, entry.value); };
    find("[data-line-prev]").onclick = () => move(-1);
    find("[data-line-next]").onclick = () => move(1);
    find("[data-line-play]").onclick = () => {
      stop();
      if (ready()) {
        status.textContent = active() ? "正在播放 A-B 区间。" : "正在播放音频当前位置，可设 A-B 点复读本句。";
        audio.play().catch(() => { status.textContent = "无法播放此音频。"; });
        return;
      }
      const voice = synth?.getVoices().find((item) => item.localService && /^en(?:[-_]|$)/i.test(item.lang));
      if (!voice || typeof root.SpeechSynthesisUtterance !== "function") {
        status.textContent = "当前设备没有可用的离线英语语音，可选择本地音频。";
        return;
      }
      utterance = new root.SpeechSynthesisUtterance(sentences[index]);
      utterance.voice = voice;
      utterance.lang = voice.lang;
      utterance.rate = Number(rate.value);
      const playing = utterance;
      utterance.onend = utterance.onerror = (event) => {
        if (utterance !== playing) return;
        utterance = null;
        status.textContent = event.type === "error" ? "离线语音播放失败。" : "";
      };
      status.textContent = "";
      synth.speak(utterance);
    };
    form.onsubmit = (event) => {
      event.preventDefault();
      const sentence = sentences[index];
      const diff = diffTranscript(sentence, entry.value);
      const summary = document.createElement("p");
      summary.textContent = `本句准确率 ${diff.accuracy}%`;
      const original = document.createElement("p");
      original.textContent = sentence;
      const line = document.createElement("div");
      line.className = "dictation-diff";
      for (const row of diff.rows) {
        const collect = (row.kind === "missing" || row.kind === "spelling") && collectWord;
        const node = document.createElement(collect ? "button" : "span");
        node.dataset.diff = row.kind;
        const label = { match: "", missing: "漏词", extra: "多词", spelling: "拼写偏差" }[row.kind];
        node.textContent = row.kind === "spelling" ? `${label} ${row.typed} → ${row.expected}`
          : [label, row.expected || row.typed].filter(Boolean).join(" ");
        if (collect) {
          node.type = "button";
          node.title = "收入生词本";
          node.onclick = () => { collectWord(row.expected, sentence); node.disabled = true; };
        }
        line.append(node);
      }
      result.replaceChildren(summary, original, line);
    };
    refresh();
    return stop;
  }

  const SOURCE_KEY = "verba-listening-source";
  const PRIORITY_KEY = "verba-listening-preferred-node";
  const DEFAULT_MIRRORS = ["https://gh-proxy.com/", "https://ghfast.top/"];
  const NODE_TIMEOUT = 7500;
  const PRIORITY_TTL = 30 * 60 * 1000;
  const AUDIO_FILE = /^[a-z0-9-]+\.m4a$/;
  let preference;
  let preferred;
  let manifest;

  function readLocal(key) {
    try { return JSON.parse(root.localStorage.getItem(key)); } catch { return null; }
  }

  function storeLocal(key, value) {
    try { root.localStorage.setItem(key, JSON.stringify(value)); } catch {}
  }

  function sourcePattern(input) {
    const value = input.trim();
    const placeholder = "{url}";
    const marker = "verba-release-url-placeholder";
    if (!/^https:\/\/[^/?]+/i.test(value) || /[\s\\#\u0000-\u001f\u007f]/.test(value) || value.includes(marker) ||
        value.slice(8).split(/[/?]/, 1)[0].includes("@")) throw new Error();
    const parts = value.split(placeholder);
    if (parts.length > 2 || /[{}]/.test(parts.join(""))) throw new Error();
    const url = new URL(parts.join(marker));
    if (url.username || url.password || url.host.includes(marker) || url.hash) throw new Error();
    if (parts.length === 1) {
      if (url.search) throw new Error();
      return { pattern: url.href.replace(/\/+$/, "") + "/", template: false, query: false };
    }
    if (!url.href.includes(marker)) throw new Error();
    return { pattern: url.href.replace(marker, placeholder), template: true, query: url.search.includes(marker) };
  }

  function getSource() {
    const saved = preference || readLocal(SOURCE_KEY) || {};
    // Migrate the previous single-mirror setting without dropping that preference.
    const legacy = DEFAULT_MIRRORS[["ghproxy", "ghfast"].indexOf(saved.kind)];
    return { base: typeof saved.base === "string" ? saved.base : "",
      mirrors: Array.isArray(saved.mirrors) ? saved.mirrors
        : [...new Set([legacy, ...DEFAULT_MIRRORS].filter(Boolean))] };
  }

  function buildCandidates(track, settings = getSource()) {
    if (!track || !AUDIO_FILE.test(track.filename) || !/^https:\/\/github\.com\/[\w./-]+$/.test(track.url)) return [];
    const candidates = [];
    function add(value, custom, label) {
      if (typeof value !== "string" || !value.trim()) return;
      try {
        const { pattern, template, query } = sourcePattern(value);
        const url = template ? pattern.replace("{url}", query ? encodeURIComponent(track.url) : track.url)
          : pattern + (custom ? track.filename : track.url);
        candidates.push({ id: (custom ? "custom:" : "mirror:") + pattern, url, label, priority: true });
      } catch { /* Ignore malformed settings from an older browser session. */ }
    }
    add(settings.base, true, "自定义音频源");
    candidates.push({ id: "same-origin", url: "./content/audio/" + track.filename, label: "同源音频", priority: true });
    for (const [i, mirror] of (settings.mirrors || DEFAULT_MIRRORS).entries()) add(mirror, false, "镜像 " + (i + 1));
    candidates.push({ id: "release", url: track.url, label: "GitHub Release", priority: true });
    return candidates.filter((candidate, index) => candidates.findIndex((entry) => entry.url === candidate.url) === index);
  }

  function preferCandidate(candidates, saved, now = Date.now()) {
    const index = saved && saved.until > now ? candidates.findIndex(({ id }) => id === saved.id) : -1;
    return index > 0 ? [candidates[index], ...candidates.slice(0, index), ...candidates.slice(index + 1)] : candidates;
  }

  function rememberCandidate(candidate) {
    if (!candidate?.priority) return;
    preferred = { id: candidate.id, until: Date.now() + PRIORITY_TTL };
    storeLocal(PRIORITY_KEY, preferred);
  }

  function createFailover(candidates, { start, exhausted, onPlaying = rememberCandidate,
    schedule = setTimeout, unschedule = clearTimeout, timeout = NODE_TIMEOUT, hasMetadata } = {}) {
    let index = -1;
    let watchdog;
    let closed = false;
    const clear = () => { unschedule(watchdog); watchdog = undefined; };
    function wait(ready = () => false) {
      clear();
      if (!closed && candidates[index]) watchdog = schedule(() => { if (!ready()) next("超时"); }, timeout);
    }
    function next(reason = "") {
      clear();
      if (closed) return;
      const candidate = candidates[++index];
      if (!candidate) { closed = true; exhausted(reason); return; }
      const previous = candidates[index - 1];
      start(candidate, { index: index + 1, total: candidates.length, previous, reason });
      wait(hasMetadata);
    }
    return { start: next, fail: next, wait, ready: clear,
      playing() { clear(); if (!closed) onPlaying(candidates[index]); },
      stop() { closed = true; clear(); } };
  }

  // Kept separate from the shell and paper caches so releases and updates leave saved recordings intact.
  function audioStorage() {
    return root.caches.open("verba-folio-listening:" + new URL("./", root.location.href).href);
  }

  function cacheKey(track) {
    return "./content/audio/" + track.filename + "?offline=" + (track.sha256 || track.bytes);
  }

  async function saveAudio(track, src, signal) {
    const response = await fetch(src, { credentials: "omit", signal });
    if (response.status !== 200 || Number(response.headers.get("Content-Length")) > track.bytes || !response.body) throw new Error();
    const reader = response.body.getReader();
    const blocks = [];
    let size = 0;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > track.bytes) { await reader.cancel(); throw new Error(); }
      blocks.push(value);
    }
    if (size !== track.bytes) throw new Error();
    const blob = new Blob(blocks, { type: "audio/mp4" });
    if (root.crypto?.subtle && track.sha256) {
      const digest = await root.crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
      const checksum = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
      if (checksum !== track.sha256) throw new Error();
    }
    const storage = await audioStorage();
    signal.throwIfAborted();
    await storage.put(cacheKey(track), new Response(blob, { headers: { "Content-Type": blob.type, "Content-Length": size } }));
  }

  function loadManifest() {
    if (!manifest) {
      const request = root.navigator?.onLine === false
        ? Promise.resolve(root.caches?.match(new URL("./listening-manifest.json", root.location.href)))
        : fetch("./listening-manifest.json", { signal: AbortSignal.timeout(10000) });
      manifest = request.then((response) => {
        if (!response?.ok) throw new Error("听力目录暂不可用。");
        return response.json();
      }).then((data) => data.tracks).catch((error) => { manifest = null; throw error; });
    }
    return manifest;
  }

  function sourceMarkup(id, withCache = false) {
    return `<div class="form-grid">
      <label for="${id}-base">自定义 HTTPS 音频源</label>
      <input id="${id}-base" class="input-control" type="text" placeholder="https://audio.example.com/cet/" inputmode="url">
      <label for="${id}-mirrors">GitHub 加速镜像</label>
      <textarea id="${id}-mirrors" class="textarea-control" rows="3" spellcheck="false"
        placeholder="每行填写一个 HTTPS 前缀或 {url} 模板"></textarea>
      <button type="button" id="${id}-save" class="btn-secondary">保存加速源</button>
      <span id="${id}-status" role="status"></span>
    </div>
    <p class="muted">自定义源可填音频目录（自动附加文件名）或含 {url} 的反代模板。镜像按行尝试，可留空。GitHub 代理只适用于公开附件。</p>
    ${withCache ? `<div class="row"><span id="${id}-usage" role="status">正在读取听力缓存…</span>
      <button type="button" id="${id}-clear" class="btn-quiet" disabled>一键清理听力缓存</button></div>` : ""}`;
  }

  function bindSource(panel, id, onSave = () => {}) {
    const find = (name) => panel.querySelector("#" + id + "-" + name);
    const base = find("base");
    const mirrors = find("mirrors");
    const status = find("status");
    const saved = getSource();
    base.value = saved.base;
    mirrors.value = saved.mirrors.join("\n");
    find("save").onclick = () => {
      try {
        preference = { base: base.value.trim() ? sourcePattern(base.value).pattern : "",
          mirrors: [...new Set(mirrors.value.split(/\r?\n/).filter((line) => line.trim()).map((line) => sourcePattern(line).pattern))] };
      } catch {
        status.textContent = "请填写 HTTPS 目录或含 {url} 的模板，地址中不能带账号密码。";
        return;
      }
      storeLocal(SOURCE_KEY, preference);
      preferred = {};
      storeLocal(PRIORITY_KEY, null);
      status.textContent = "已保存加速源。";
      onSave();
    };
    const usage = find("usage");
    const clear = find("clear");
    if (!usage || !clear) return;
    async function updateUsage() {
      try {
        const storage = await audioStorage();
        const keys = await storage.keys();
        const entries = await Promise.all(keys.map((key) => storage.match(key)));
        const bytes = entries.reduce((sum, response) => sum + (Number(response?.headers.get("Content-Length")) || 0), 0);
        usage.textContent = `已缓存 ${keys.length} 套听力 · ${(bytes / 1024 ** 2).toFixed(2)} MiB`;
        clear.disabled = keys.length === 0;
      } catch {
        usage.textContent = "当前浏览器无法读取听力缓存。";
      }
    }
    clear.onclick = async () => {
      clear.disabled = true;
      try {
        const storage = await audioStorage();
        await Promise.all((await storage.keys()).map((key) => storage.delete(key)));
        await updateUsage();
      } catch {
        usage.textContent = "暂时无法清理听力缓存，可重试。";
        clear.disabled = false;
      }
    };
    updateUsage();
  }

  function createListeningPanel(paper, escapeHtml, collectWord) {
    const panel = document.createElement("section");
    panel.className = "card listening-panel";
    panel.innerHTML = `
      <h2 class="card-title">听力精听</h2>
      <span class="mono muted" data-audio-duration></span>
      <audio controls preload="metadata" aria-label="听力音频" hidden></audio>
      <div class="row">
        <span role="status" data-media-status></span>
        <button type="button" data-audio-retry class="btn-secondary" hidden>重试当前源</button>
        ${paper.listening_file ? '<button type="button" data-audio-mirror class="btn-quiet" aria-expanded="false">配置加速源</button>' : ""}
        <button type="button" data-audio-open class="btn-quiet">选择本地 .m4a 音频</button>
        <button type="button" data-audio-cache class="btn-secondary" hidden>缓存本套听力离线听</button>
        <input type="file" accept="audio/*,.m4a" hidden>
      </div>
      <p class="muted" data-cache-note role="status" hidden></p>
      ${paper.listening_file ? `<div data-audio-sources hidden>${sourceMarkup("listening-source")}</div>` : ""}
      <div class="row listening-controls">
        <label>倍速 <select class="select-control" aria-label="听力播放速度" data-rate>
          <option value="0.75">0.75×</option><option value="1" selected>1.0×</option><option value="1.25">1.25×</option>
        </select></label>
        <button type="button" class="btn-quiet" data-seek="-3">快退 3 秒</button>
        <button type="button" class="btn-quiet" data-seek="3">快进 3 秒</button>
        <button type="button" class="btn-secondary" data-marker="a">设 A 点</button>
        <button type="button" class="btn-secondary" data-marker="b">设 B 点</button>
        <button type="button" class="btn-quiet" data-clear>清除复读</button>
        <span class="mono" data-range></span>
      </div>
      <div role="status" data-audio-status></div>`;
    const audio = panel.querySelector("audio");
    const file = panel.querySelector('input[type="file"]');
    const rate = panel.querySelector("[data-rate]");
    const jumps = Array.from(panel.querySelectorAll("[data-seek]"));
    const setA = panel.querySelector('[data-marker="a"]');
    const setB = panel.querySelector('[data-marker="b"]');
    const clear = panel.querySelector("[data-clear]");
    const range = panel.querySelector("[data-range]");
    const status = panel.querySelector("[data-audio-status]");
    const mediaStatus = panel.querySelector("[data-media-status]");
    const retry = panel.querySelector("[data-audio-retry]");
    const openFile = panel.querySelector("[data-audio-open]");
    const save = panel.querySelector("[data-audio-cache]");
    const cacheNote = panel.querySelector("[data-cache-note]");
    const ready = () => audio.readyState >= 1 && Number.isFinite(audio.duration) && audio.duration > 0;
    let a = null;
    let b = null;
    let url = "";
    let frame = 0;
    let sourceRevision = 0;
    let sourceKind = "";
    let track, current, lastAttempt, failover;
    let lastTime = 0;
    let resume = false;
    const durationLabel = panel.querySelector("[data-audio-duration]");
    const active = () => ready() && a !== null && b !== null && b <= audio.duration;
    const position = (point) => Math.max(0, Math.min(point, audio.duration));
    const stamp = (time) => {
      if (time === null) return "—";
      const tenths = Math.floor(time * 10);
      return String(Math.floor(tenths / 600)).padStart(2, "0") + ":" + ((tenths % 600) / 10).toFixed(1).padStart(4, "0");
    };
    function refresh() {
      for (const control of [...jumps, setA]) control.disabled = !ready();
      setB.disabled = !ready() || a === null;
      clear.disabled = a === null;
      range.textContent = `A ${stamp(a)} · B ${stamp(b)}`;
    }
    function repeat() {
      if (active() && !audio.seeking && audio.currentTime >= b) audio.currentTime = a;
    }
    function tick() {
      repeat();
      frame = active() && !audio.paused ? requestAnimationFrame(tick) : 0;
    }
    function syncLoop() {
      cancelAnimationFrame(frame);
      frame = active() && !audio.paused ? requestAnimationFrame(tick) : 0;
    }
    function clearMarkers() {
      a = b = null;
      status.textContent = "";
      refresh();
      syncLoop();
    }
    const stopSpeech = attachDictation(panel, paper, { audio, rate, ready, active, status, collectWord });
    const lifecycle = new AbortController();
    const options = { signal: lifecycle.signal };

    function resetSource(src, kind) {
      stopSpeech();
      sourceKind = kind;
      audio.hidden = true;
      save.hidden = true;
      if (src) audio.src = src;
      else audio.removeAttribute("src");
      audio.load();
      audio.playbackRate = Number(rate.value);
      refresh();
      syncLoop();
    }

    function unavailable(message) {
      failover?.stop();
      current = null;
      resetSource("", "");
      mediaStatus.textContent = message;
      retry.hidden = !(paper.audio_url || paper.listening_file);
      openFile.hidden = false;
    }

    async function playOnline(force = false, from = null) {
      const revision = ++sourceRevision;
      const stale = () => revision !== sourceRevision || lifecycle.signal.aborted;
      failover?.stop();
      if (url) URL.revokeObjectURL(url);
      url = "";
      resetSource("", "");
      retry.hidden = true;
      openFile.hidden = true;
      cacheNote.hidden = true;
      mediaStatus.textContent = "正在准备听力录音…";
      let candidates;
      if (paper.audio_url) {
        candidates = [{ id: "imported", url: paper.audio_url, label: "试卷提供的音频" }];
      } else {
        const source = getSource();
        if (!paper.listening_file) {
          unavailable("本卷未附录音。");
          return;
        }
        try {
          track = (await loadManifest())?.[paper.listening_file.replaceAll("\\", "/")];
          if (stale()) return;
          candidates = buildCandidates(track, source);
          if (!candidates.length) {
            unavailable("此试卷没有对应的在线录音。");
            return;
          }
          if (track.duration > 0) durationLabel.textContent = "录音时长 " + stamp(track.duration).split(".")[0];
          const saved = root.caches ? await audioStorage().then((storage) => storage.match(cacheKey(track)))
            .then((response) => response?.blob()).catch(() => null) : null;
          if (stale()) return;
          if (saved) {
            url = URL.createObjectURL(saved);
            resetSource(url, "cached");
            return;
          }
          const localPreview = ["localhost", "127.0.0.1", "[::1]", ""].includes(root.location.hostname);
          if (!force && localPreview && !root.VerbaAssetsConfig?.listening && !source.base && root.navigator?.onLine !== false) {
            unavailable("此网页副本未附带在线录音。");
            return;
          }
        } catch {
          if (!stale()) unavailable(root.navigator?.onLine === false ? "当前离线 · 本套听力尚未缓存" : "听力目录暂不可达");
          return;
        }
      }
      if (root.navigator?.onLine === false) { unavailable("当前离线 · 本套听力尚未缓存"); return; }
      const remembered = from ? { id: from, until: Infinity } : preferred || readLocal(PRIORITY_KEY);
      failover = createFailover(preferCandidate(candidates, remembered), {
        hasMetadata: ready,
        start(candidate, { previous, reason, index, total }) {
          current = lastAttempt = candidate;
          mediaStatus.textContent = previous ? `${previous.label}${reason}，已切换至${candidate.label} ${index}/${total}`
            : `正在连接${candidate.label} ${index}/${total}…`;
          resetSource(candidate.url, "online");
        },
        exhausted() { unavailable("在线节点暂不可达"); },
      });
      failover.start();
    }

    const mirrorButton = panel.querySelector("[data-audio-mirror]");
    if (mirrorButton) {
      const sources = panel.querySelector("[data-audio-sources]");
      mirrorButton.onclick = () => {
        sources.hidden = !sources.hidden;
        mirrorButton.setAttribute("aria-expanded", String(!sources.hidden));
        if (!sources.hidden) sources.querySelector('input[type="text"]').focus();
      };
      bindSource(sources, "listening-source", () => {
        if (!sources.hidden) mirrorButton.click();
        playOnline(true);
      });
    }
    retry.onclick = () => playOnline(true, lastAttempt?.id);
    openFile.onclick = () => file.click();
    file.onchange = () => {
      const selected = file.files[0];
      if (!selected) return;
      file.value = "";
      sourceRevision++;
      failover?.stop();
      lastTime = 0;
      resume = false;
      if (url) URL.revokeObjectURL(url);
      url = URL.createObjectURL(selected);
      durationLabel.textContent = "";
      mediaStatus.textContent = "正在读取本地音频…";
      cacheNote.hidden = true;
      retry.hidden = true;
      clearMarkers();
      resetSource(url, "local");
    };
    save.onclick = async () => {
      if (sourceKind !== "online" || !track || !current) return;
      const node = current;
      save.disabled = true;
      cacheNote.hidden = false;
      cacheNote.textContent = "正在缓存本套听力…";
      try {
        await saveAudio(track, node.url, AbortSignal.any([lifecycle.signal, AbortSignal.timeout(90000)]));
        cacheNote.textContent = "已缓存本套听力，断网也可播放。";
        save.hidden = true;
      } catch (error) {
        if (error.name === "TypeError") {
          cacheNote.textContent = "当前来源暂不支持离线保存，可继续在线播放。";
          if (current === node) save.hidden = true;
        } else if (error.name === "QuotaExceededError") {
          cacheNote.textContent = "本机存储空间不足，可在设置中清理听力缓存。";
        } else {
          cacheNote.textContent = "离线缓存未完成，可继续在线播放。";
        }
      } finally {
        save.disabled = false;
      }
    };
    rate.onchange = () => {
      audio.defaultPlaybackRate = audio.playbackRate = Number(rate.value);
    };
    for (const jump of jumps) {
      jump.onclick = () => { if (ready()) audio.currentTime = position(audio.currentTime + Number(jump.dataset.seek)); };
    }
    setA.onclick = () => {
      a = audio.currentTime;
      if (b !== null && b - a < 0.3) b = null;
      status.textContent = "";
      refresh();
      syncLoop();
    };
    setB.onclick = () => {
      if (audio.currentTime - a < 0.3) {
        status.textContent = "B 点须至少晚于 A 点 0.3 秒。";
        return;
      }
      b = audio.currentTime;
      audio.currentTime = a;
      status.textContent = "";
      refresh();
      syncLoop();
    };
    clear.onclick = clearMarkers;
    audio.addEventListener("loadedmetadata", () => {
      if (!ready()) return;
      failover?.ready();
      audio.hidden = false;
      openFile.hidden = false;
      durationLabel.textContent = "录音时长 " + stamp(audio.duration).split(".")[0];
      mediaStatus.textContent = sourceKind === "online" ? "在线音频已就绪 · " + current.label
        : sourceKind === "cached" ? "正在使用离线缓存" : "已加载本地音频";
      save.hidden = sourceKind !== "online" || !root.caches || !Number.isSafeInteger(track?.bytes) || track.bytes <= 0;
      if (lastTime) audio.currentTime = position(lastTime);
      if (resume) audio.play().catch(() => { if (ready()) mediaStatus.textContent += " · 点击继续播放"; });
      refresh();
    }, options);
    audio.addEventListener("durationchange", refresh, options);
    audio.addEventListener("timeupdate", () => {
      if (ready()) lastTime = audio.currentTime;
      if (!audio.paused) repeat();
    }, options);
    audio.addEventListener("play", () => {
      stopSpeech();
      resume = true;
      if (active() && (audio.currentTime < a || audio.currentTime >= b)) audio.currentTime = a;
      syncLoop();
    }, options);
    audio.addEventListener("pause", () => {
      if (ready() && !audio.error) { resume = false; failover?.ready(); }
      syncLoop();
    }, options);
    audio.addEventListener("ended", () => {
      if (active()) {
        audio.currentTime = a;
        audio.play().catch(() => {});
      }
    }, options);
    audio.addEventListener("waiting", () => {
      if (sourceKind === "online" && resume) failover?.wait(() => !resume || audio.readyState >= 3);
    }, options);
    audio.addEventListener("playing", () => { if (sourceKind === "online") failover?.playing(); }, options);
    audio.addEventListener("error", () => {
      if (!audio.error) return;
      if (sourceKind === "online") failover?.fail("加载失败");
      else if (sourceKind === "cached") {
        unavailable("无法播放已缓存的录音。");
        audioStorage().then((storage) => storage.delete(cacheKey(track))).catch(() => {});
      } else if (sourceKind === "local") unavailable("无法播放此音频，请选择其他文件。");
    }, options);
    root.addEventListener("online", () => { if (!sourceKind) playOnline(); }, options);
    root.addEventListener("offline", () => {
      if (sourceKind === "online" || !sourceKind) playOnline();
    }, options);
    refresh();
    playOnline();
    return {
      panel,
      key: paper.paper_key,
      pause: () => { resume = false; audio.pause(); stopSpeech(); },
      dispose: () => {
        lifecycle.abort();
        failover?.stop();
        stopSpeech();
        audio.pause();
        cancelAnimationFrame(frame);
        audio.removeAttribute("src");
        audio.load();
        if (url) URL.revokeObjectURL(url);
        url = "";
      },
    };
  }

  root.VerbaListening = { createListeningPanel, diffTranscript, transcriptSentences, sourcePattern,
    buildCandidates, preferCandidate, createFailover, sourceMarkup, bindSource };
})(typeof window === "undefined" ? globalThis : window);
