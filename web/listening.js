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
  const mirrors = { ghproxy: "https://gh-proxy.com/", ghfast: "https://ghfast.top/" };
  let preference;
  let manifest;

  function getSource() {
    if (preference) return preference;
    try { return JSON.parse(root.localStorage.getItem(SOURCE_KEY)) || {}; } catch { return {}; }
  }

  function customBase(value) {
    const url = new URL(value);
    if (url.protocol !== "https:" || url.username || url.password || url.search || url.hash) throw new Error();
    return url.href.replace(/\/+$/, "") + "/";
  }

  function trackUrl(track, source = {}, mode = "release") {
    if (!track || !/^[a-z0-9-]+\.m4a$/.test(track.filename)) return "";
    if (source.kind === "custom") return customBase(source.base) + track.filename;
    if (typeof track.url !== "string" || !track.url.startsWith("https://github.com/")) return "";
    if (Object.hasOwn(mirrors, source.kind)) return mirrors[source.kind] + track.url;
    return mode === "same-origin" ? "./content/audio/" + track.filename : track.url;
  }

  function loadManifest() {
    if (!manifest) {
      manifest = fetch("./listening-manifest.json", { signal: AbortSignal.timeout(10000) }).then((response) => {
        if (!response.ok) throw new Error("听力目录暂不可用。");
        return response.json();
      }).then((data) => data.tracks).catch((error) => { manifest = null; throw error; });
    }
    return manifest;
  }

  function sourceMarkup(id, mode = root.VerbaAssetsConfig?.listening) {
    const privateRelease = mode === "same-origin";
    return `<div class="form-grid">
      <label for="${id}-kind">音频来源</label><select id="${id}-kind" class="select-control">
        <option value="direct">${privateRelease ? "本站直连" : "GitHub Release 直连"}</option>
        <option value="ghproxy">GitHub 镜像 · gh-proxy.com</option>
        <option value="ghfast">GitHub 镜像 · ghfast.top</option>
        <option value="custom">自定义音频目录</option>
      </select>
      <label for="${id}-base">HTTPS 目录地址</label>
      <input id="${id}-base" class="input-control" type="url" placeholder="https://audio.example.com/cet/" inputmode="url">
      <button type="button" id="${id}-save" class="btn-secondary">应用音频来源</button>
      <span id="${id}-status" role="status"></span>
    </div>
    <p class="muted">${privateRelease ? "当前素材库位于私有仓库。GitHub 代理需要可公开访问的附件。 " : ""}自定义目录需提供相同文件名，可使用 R2、Alist 或 WebDAV 的 HTTPS 直链目录。</p>`;
  }

  function bindSource(panel, id, onSave = () => {}) {
    const find = (name) => panel.querySelector("#" + id + "-" + name);
    const kind = find("kind");
    const base = find("base");
    const status = find("status");
    const saved = getSource();
    kind.value = ["custom", ...Object.keys(mirrors)].includes(saved.kind) ? saved.kind : "direct";
    base.value = saved.base || "";
    kind.onchange = () => { base.disabled = kind.value !== "custom"; };
    kind.onchange();
    find("save").onclick = () => {
      try {
        preference = { kind: kind.value, base: kind.value === "custom" ? customBase(base.value.trim()) : "" };
      } catch {
        status.textContent = "请输入可直接访问的 HTTPS 音频目录。";
        return;
      }
      try { root.localStorage.setItem(SOURCE_KEY, JSON.stringify(preference)); } catch {}
      status.textContent = "已应用音频来源。";
      onSave();
    };
  }

  function createListeningPanel(paper, escapeHtml, collectWord) {
    const panel = document.createElement("section");
    panel.className = "card listening-panel";
    panel.innerHTML = `
      <h2 class="card-title">听力精听</h2>
      <div class="row">
        ${paper.listening_file ? '<button type="button" data-audio-mirror class="btn-secondary" aria-expanded="false">切换镜像</button>' : ""}
        <button type="button" data-audio-open class="btn-quiet">导入本地音频</button>
        <input type="file" accept="audio/*,.m4a" hidden>
      </div>
      ${paper.listening_file ? `<div data-audio-sources hidden>${sourceMarkup("listening-source")}</div>` : ""}
      <span class="mono muted" data-audio-duration></span>
      <audio controls preload="metadata" aria-label="听力音频"></audio>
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
    const ready = () => Number.isFinite(audio.duration) && audio.duration > 0;
    let a = null;
    let b = null;
    let url = "";
    let frame = 0;
    let timeout;
    let sourceRevision = 0;
    let sourceKind = "";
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
      clearTimeout(timeout);
      stopSpeech();
      audio.pause();
      sourceKind = kind;
      if (src) audio.src = src;
      else audio.removeAttribute("src");
      audio.load();
      audio.playbackRate = Number(rate.value);
      clearMarkers();
    }

    function waitForAudio(message) {
      clearTimeout(timeout);
      timeout = setTimeout(() => { status.textContent = message; }, 12000);
    }

    async function playOnline() {
      const revision = ++sourceRevision;
      if (url) URL.revokeObjectURL(url);
      url = "";
      durationLabel.textContent = "";
      if (root.navigator?.onLine === false && (paper.audio_url || paper.listening_file)) {
        resetSource("", "");
        status.textContent = "当前离线。联网后可在线播放，也可导入本地音频。";
        return;
      }
      if (paper.audio_url) {
        resetSource(paper.audio_url, "online");
      } else {
        resetSource("", "");
        const mode = root.VerbaAssetsConfig?.listening;
        const source = getSource();
        if (!paper.listening_file) {
          if (paper.transcript) status.textContent = "本卷未附录音，可导入本地音频或使用逐句听写。";
          return;
        }
        if (!mode && source.kind !== "custom") {
          status.textContent = "此网页副本未附带在线录音，可导入本地音频。";
          return;
        }
        status.textContent = "正在查找本卷录音…";
        try {
          const track = (await loadManifest())?.[paper.listening_file.replaceAll("\\", "/")];
          if (revision !== sourceRevision || lifecycle.signal.aborted) return;
          const src = trackUrl(track, source, mode);
          if (!src) {
            status.textContent = "此试卷没有对应的在线录音，可导入本地音频。";
            return;
          }
          if (track.duration > 0) durationLabel.textContent = "录音时长 " + stamp(track.duration).split(".")[0];
          resetSource(src, "online");
        } catch {
          if (revision === sourceRevision && !lifecycle.signal.aborted) {
            status.textContent = "听力目录加载失败，请重试或导入本地音频。";
          }
          return;
        }
      }
      status.textContent = "正在加载在线音频…";
      waitForAudio("在线音频加载超时，可切换镜像或导入本地音频。");
    }

    const mirrorButton = panel.querySelector("[data-audio-mirror]");
    if (mirrorButton) {
      const sources = panel.querySelector("[data-audio-sources]");
      mirrorButton.onclick = () => {
        sources.hidden = !sources.hidden;
        mirrorButton.setAttribute("aria-expanded", String(!sources.hidden));
        if (!sources.hidden) sources.querySelector("select").focus();
      };
      bindSource(sources, "listening-source", () => {
        if (!sources.hidden) mirrorButton.click();
        playOnline();
      });
    }
    panel.querySelector("[data-audio-open]").onclick = () => file.click();
    file.onchange = () => {
      const selected = file.files[0];
      if (!selected) return;
      file.value = "";
      sourceRevision++;
      if (url) URL.revokeObjectURL(url);
      url = URL.createObjectURL(selected);
      durationLabel.textContent = "";
      resetSource(url, "local");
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
      clearTimeout(timeout);
      durationLabel.textContent = "录音时长 " + stamp(audio.duration).split(".")[0];
      status.textContent = sourceKind === "online" ? "在线音频已就绪。" : "已加载本地音频。";
      refresh();
    }, options);
    audio.addEventListener("durationchange", refresh, options);
    audio.addEventListener("timeupdate", () => { if (!audio.paused) repeat(); }, options);
    audio.addEventListener("play", () => {
      stopSpeech();
      if (active() && (audio.currentTime < a || audio.currentTime >= b)) audio.currentTime = a;
      syncLoop();
    }, options);
    audio.addEventListener("pause", syncLoop, options);
    audio.addEventListener("ended", () => {
      if (active()) {
        audio.currentTime = a;
        audio.play().catch(() => {});
      }
    }, options);
    audio.addEventListener("waiting", () => {
      if (sourceKind === "online" && !audio.paused) waitForAudio("在线音频缓冲超时，可切换镜像或导入本地音频。");
    }, options);
    audio.addEventListener("playing", () => { clearTimeout(timeout); status.textContent = ""; }, options);
    audio.addEventListener("error", () => {
      clearTimeout(timeout);
      if (!sourceKind) return;
      status.textContent = sourceKind === "online" ? "在线音频加载失败，可切换镜像或导入本地音频。"
        : "无法播放此音频，请选择其他文件。";
    }, options);
    root.addEventListener("online", () => { if (!sourceKind) playOnline(); }, options);
    refresh();
    playOnline();
    return {
      panel,
      key: paper.paper_key,
      pause: () => { audio.pause(); stopSpeech(); },
      dispose: () => {
        lifecycle.abort();
        clearTimeout(timeout);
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

  root.VerbaListening = { createListeningPanel, diffTranscript, transcriptSentences, trackUrl, sourceMarkup, bindSource, getSource };
})(typeof window === "undefined" ? globalThis : window);
