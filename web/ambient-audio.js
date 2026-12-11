// Generate a quiet, periodic noise texture in memory; audio starts only on a user action.
(function (root) {
  "use strict";
  const PRESETS = { off: "关闭", rain: "细雨落窗", brown: "书斋暖噪", wind: "林间微风", cafe: "静谧自习" };
  const FILTERS = { rain: ["lowpass", 2100], brown: ["lowpass", 460], wind: ["bandpass", 500], cafe: ["lowpass", 950] };
  const RATE = 22050;
  const FADE = 0.32;
  const volumeLevel = (value) => Math.max(0, Math.min(100, Number(value) || 0));

  function synthesize(preset, rate = RATE) {
    const length = rate * 8;
    const overlap = Math.floor(rate / 4);
    const data = new Float32Array(length + overlap);
    let seed = 0x414d42, fast = 0, low = 0, bass = 0;
    for (let i = -overlap; i < data.length; i++) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      const white = seed / 2147483648 - 1;
      fast += (white - fast) * 0.26;
      low += (white - low) * 0.052;
      bass += (white - bass) * 0.014;
      if (i < 0) continue;
      const phase = 2 * Math.PI * i / length;
      if (preset === "rain") data[i] = (0.54 * fast + 0.22 * low) * (0.78 + 0.12 * Math.sin(phase * 2));
      if (preset === "brown") data[i] = 1.35 * low + 0.54 * bass;
      if (preset === "wind") data[i] = (0.32 * fast + 0.58 * low + 0.14 * bass) * (0.47 + 0.27 * Math.sin(phase));
      if (preset === "cafe") data[i] = 0.80 * low + 0.27 * bass + 0.05 * fast * (1 + Math.sin(phase * 3));
    }
    for (let i = 0; i < overlap; i++) {
      const mix = (1 - Math.cos(Math.PI * i / overlap)) / 2;
      data[i] = data[length + i] * (1 - mix) + data[i] * mix;
    }
    return data.subarray(0, length);
  }

  class AmbientAudio {
    constructor(platform = root) {
      this.platform = platform;
      this.context = null;
      this.track = null;
      this.volume = 35;
      this.generation = 0;
      this.buffers = new Map();
      this.idleTimer = null;
      this.suspending = null;
    }

    get playing() { return this.track?.preset || "off"; }

    fade(track, value, now) {
      const gain = track.gain.gain;
      if (gain.cancelAndHoldAtTime) gain.cancelAndHoldAtTime(now);
      else {
        const current = gain.value;
        gain.cancelScheduledValues(now);
        gain.setValueAtTime(current, now);
      }
      gain.linearRampToValueAtTime(value * 0.32, now + FADE);
    }

    setVolume(value) {
      this.volume = volumeLevel(value);
      if (this.track) this.fade(this.track, this.volume / 100, this.context.currentTime);
    }

    fadeOut() {
      const track = this.track;
      this.track = null;
      if (track) {
        const now = this.context.currentTime;
        this.fade(track, 0, now);
        track.source.stop(now + FADE);
      }
    }

    stop() {
      const turn = ++this.generation;
      this.fadeOut();
      clearTimeout(this.idleTimer);
      const ctx = this.context;
      if (!ctx?.suspend) return;
      this.idleTimer = setTimeout(() => {
        this.idleTimer = null;
        if (turn !== this.generation || ctx.state !== "running") return;
        const pending = Promise.resolve().then(() => {
          if (turn === this.generation && ctx.state === "running") return ctx.suspend();
        }).catch(() => {}).finally(() => {
          if (this.suspending === pending) this.suspending = null;
        });
        this.suspending = pending;
      }, FADE * 1000 + 40);
    }

    async play(preset, volume = this.volume) {
      if (!FILTERS[preset] || !Object.hasOwn(FILTERS, preset)) {
        this.stop();
        this.setVolume(volume);
        return false;
      }
      if (preset === this.playing) { this.setVolume(volume); return true; }
      const turn = ++this.generation;
      clearTimeout(this.idleTimer);
      this.idleTimer = null;
      try {
        const AudioContext = this.platform.AudioContext || this.platform.webkitAudioContext;
        if (!AudioContext) return false;
        const ctx = this.context ||= new AudioContext();
        if (this.suspending) await this.suspending;
        if (turn !== this.generation) return false;
        if (ctx.state === "suspended") await ctx.resume();
        if (turn !== this.generation) return false;
        this.fadeOut();
        this.setVolume(volume);
        if (!this.buffers.has(preset)) {
          const data = synthesize(preset);
          const buffer = ctx.createBuffer(1, data.length, RATE);
          buffer.getChannelData(0).set(data);
          this.buffers.set(preset, buffer);
        }
        const source = ctx.createBufferSource();
        const filter = ctx.createBiquadFilter();
        const gain = ctx.createGain();
        [filter.type, filter.frequency.value] = FILTERS[preset];
        filter.Q.value = preset === "wind" ? 0.55 : 0.7;
        gain.gain.setValueAtTime(0, ctx.currentTime);
        source.buffer = this.buffers.get(preset);
        source.loop = true;
        source.connect(filter);
        filter.connect(gain);
        gain.connect(ctx.destination);
        source.onended = () => { source.disconnect(); filter.disconnect(); gain.disconnect(); };
        source.start();
        this.track = { source, gain, preset };
        this.fade(this.track, this.volume / 100, ctx.currentTime);
        return true;
      } catch {
        if (turn === this.generation) this.stop();
        return false;
      }
    }
  }

  root.VerbaAmbientAudio = { PRESETS, AmbientAudio, synthesize, volumeLevel };
})(typeof window === "undefined" ? globalThis : window);
