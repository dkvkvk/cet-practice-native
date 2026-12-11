// The active phase owns its deadline. Only a natural finish counts as a completed session.
(function (root) {
  "use strict";

  class FocusTimer {
    constructor(minutes, complete, clock = () => performance.now()) {
      this.minutes = minutes;
      this.complete = complete;
      this.clock = clock;
      this.phase = "focus";
      this.reset();
    }

    reset() {
      this.deadline = null;
      this.duration = null;
      this.paused = null;
    }

    advance() {
      this.phase = this.phase === "focus" ? "break" : "focus";
      this.reset();
    }

    remaining(now = this.clock()) {
      if (this.deadline !== null) return Math.max(0, this.deadline - now);
      return this.paused ?? (this.minutes(this.phase) * 60000);
    }

    start() {
      if (this.deadline !== null) return;
      this.duration ??= this.minutes(this.phase);
      this.deadline = this.clock() + (this.paused ?? this.duration * 60000);
      this.paused = null;
    }

    pause() {
      if (this.deadline === null || this.tick()) return;
      this.paused = this.remaining();
      this.deadline = null;
    }

    tick() {
      if (this.deadline === null || this.remaining() > 0) return false;
      const phase = this.phase;
      const minutes = this.duration;
      this.advance();
      this.complete(phase, minutes);
      return true;
    }
  }

  class FocusChime {
    constructor(platform = root) {
      this.platform = platform;
      this.context = null;
    }
    unlock() {
      try {
        const Context = this.platform.AudioContext || this.platform.webkitAudioContext;
        if (!Context) return false;
        this.context ||= new Context();
        if (this.context.state === "suspended") this.context.resume()?.catch(() => {});
        return true;
      } catch { return false; }
    }
    play() {
      try {
        const context = this.context;
        if (!context || context.state !== "running") return false;
        for (const [index, frequency] of [523.25, 659.25].entries()) {
          const tone = context.createOscillator();
          const envelope = context.createGain();
          const start = context.currentTime + index * 0.14;
          tone.type = "sine";
          tone.frequency.value = frequency;
          envelope.gain.setValueAtTime(0, start);
          envelope.gain.linearRampToValueAtTime(0.08, start + 0.025);
          envelope.gain.linearRampToValueAtTime(0, start + 0.24);
          tone.connect(envelope);
          envelope.connect(context.destination);
          tone.onended = () => { tone.disconnect(); envelope.disconnect(); };
          tone.start(start);
          tone.stop(start + 0.25);
        }
        return true;
      } catch { return false; }
    }
  }

  function finishFocus(phase, minutes, callbacks) {
    if (phase === "focus") {
      callbacks.record(minutes);
      if (callbacks.autoStop()) callbacks.stopAmbient();
    }
    callbacks.chime();
  }

  function bind({ setting, saveSettings, record, stopAmbient, notify }, platform = root) {
    const dialog = document.getElementById("focus-dialog");
    const find = (id) => dialog.querySelector("#focus-" + id);
    const chime = new FocusChime(platform);
    const timer = new FocusTimer((phase) => setting(phase === "focus" ? "focus_minutes" : "break_minutes"),
      (phase, minutes) => {
        finishFocus(phase, minutes, { record, autoStop: () => setting("focus_auto_stop_ambient"),
          stopAmbient, chime: () => chime.play() });
        notify(phase === "focus" ? "专注完成，可以休息了。" : "休息结束，可以继续专注。");
      });
    const phaseName = () => timer.phase === "focus" ? "专注" : "休息";
    const settings = () => {
      find("minutes").value = setting("focus_minutes");
      find("break").value = setting("break_minutes");
      find("ambient").checked = setting("focus_auto_stop_ambient");
    };
    function paint() {
      const remaining = Math.ceil(timer.remaining() / 1000);
      const label = [Math.floor(remaining / 60), remaining % 60].map((n) => String(n).padStart(2, "0")).join(":");
      find("time").textContent = label;
      find("phase").textContent = phaseName();
      const running = timer.deadline !== null;
      find("start").textContent = running ? "暂停" : timer.paused !== null ? "继续" : "开始";
      for (const button of document.querySelectorAll("[data-focus]")) {
        button.classList.toggle("ambient-active", running);
        button.title = running ? phaseName() + " " + label : "番茄专注钟";
        if (button.closest("#zen-toolbar")) button.textContent = running ? button.title : "番茄钟";
      }
    }
    let wake = null;
    const cancelWake = () => {
      platform.clearTimeout(wake);
      wake = null;
    };
    const update = () => {
      cancelWake();
      timer.tick();
      paint();
      if (timer.deadline === null) return;
      const remaining = timer.remaining();
      const delay = document.hidden ? remaining : remaining % 1000 || Math.min(1000, remaining);
      wake = platform.setTimeout(update, Math.max(1, Math.ceil(delay)));
    };
    const open = (event) => {
      if (dialog.open) return;
      settings();
      update();
      platform.VerbaExperience.openDialog(dialog, "#focus-start", event?.currentTarget || document.activeElement);
    };
    for (const button of document.querySelectorAll("[data-focus]")) button.onclick = open;
    find("start").onclick = () => {
      if (timer.deadline !== null) timer.pause();
      else { chime.unlock(); timer.start(); }
      update();
    };
    find("reset").onclick = () => { timer.reset(); update(); };
    find("skip").onclick = () => { timer.advance(); update(); };
    for (const [id, key] of [["minutes", "focus_minutes"], ["break", "break_minutes"], ["ambient", "focus_auto_stop_ambient"]]) {
      find(id).onchange = (event) => {
        const input = event.target;
        if (input.validity.valid) saveSettings({ [key]: id === "ambient" ? input.checked : input.valueAsNumber });
        settings();
        update();
      };
    }
    for (const button of dialog.querySelectorAll("[data-focus-preset]")) button.onclick = () => {
      const [minutes, rest] = button.dataset.focusPreset.split("/").map(Number);
      saveSettings({ focus_minutes: minutes, break_minutes: rest });
      settings();
      update();
    };
    document.addEventListener("visibilitychange", update);
    platform.addEventListener("pagehide", cancelWake);
    platform.addEventListener("pageshow", update);
    return { open };
  }

  root.VerbaFocusTimer = { FocusTimer, FocusChime, finishFocus, bind };
})(typeof window === "undefined" ? globalThis : window);
