// Listening player shared by built-in and imported workbench papers.
(function (root) {
  "use strict";

  function createListeningPanel(paper, escapeHtml) {
    const panel = document.createElement("section");
    panel.className = "card listening-panel";
    panel.innerHTML = `
      <h2 class="card-title">听力精听</h2>
      <div class="row">
        <button type="button" data-audio-open class="btn-secondary">打开听力音频</button>
        <input type="file" accept="audio/*,.m4a" hidden>
        ${paper.listening_file ? `<a class="sidebar-help-btn" href="https://github.com/dkvkvk/cet-practice-native/releases/tag/cet-content-v1.5.0"
          target="_blank" rel="noopener">下载听力素材</a>
        <span class="mono listening-file">${escapeHtml(paper.listening_file)}</span>` : ""}
      </div>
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
    if (paper.audio_url) audio.src = paper.audio_url;
    const file = panel.querySelector("input");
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
    panel.querySelector("[data-audio-open]").onclick = () => file.click();
    file.onchange = () => {
      const selected = file.files[0];
      if (!selected) return;
      file.value = "";
      audio.pause();
      if (url) URL.revokeObjectURL(url);
      url = URL.createObjectURL(selected);
      audio.src = url;
      audio.playbackRate = Number(rate.value);
      clearMarkers();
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
    audio.addEventListener("loadedmetadata", refresh);
    audio.addEventListener("durationchange", refresh);
    audio.addEventListener("timeupdate", () => { if (!audio.paused) repeat(); });
    audio.addEventListener("play", () => {
      if (active() && (audio.currentTime < a || audio.currentTime >= b)) audio.currentTime = a;
      syncLoop();
    });
    audio.addEventListener("pause", syncLoop);
    audio.addEventListener("ended", () => {
      if (active()) {
        audio.currentTime = a;
        audio.play().catch(() => {});
      }
    });
    audio.addEventListener("error", () => { status.textContent = "无法播放此音频，请选择其他文件。"; });
    refresh();
    return {
      panel,
      key: paper.paper_key,
      pause: () => audio.pause(),
      dispose: () => {
        audio.pause();
        cancelAnimationFrame(frame);
        if (url) URL.revokeObjectURL(url);
      },
    };
  }

  root.VerbaListening = { createListeningPanel };
})(window);
