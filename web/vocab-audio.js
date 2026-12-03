// Word playback uses Youdao first and system speech when online playback fails.
(function (root) {
  "use strict";

  const core = root.VerbaVocabCore;
  const TIMEOUT = 4500;

  class Pronunciation {
    constructor(report, platform = root) {
      this.platform = platform;
      this.report = report;
      this.audio = null;
      this.utterance = null;
      this.timer = null;
      this.generation = 0;
      this.context = null;
      this.clickBuffer = null;
      this.voices = null;
    }

    stopAudio() {
      clearTimeout(this.timer);
      if (this.audio) {
        const audio = this.audio;
        this.audio = null;
        audio.onplaying = audio.onerror = null;
        audio.pause();
        audio.removeAttribute("src");
      }
    }

    stop() {
      this.generation += 1;
      this.stopAudio();
      if (this.utterance) {
        this.utterance = null;
        this.platform.speechSynthesis.cancel();
      }
    }

    speak(term, accent = "us", repeat = false) {
      this.stop();
      const word = core.speechTerm(term);
      if (!word) return;
      const generation = this.generation;
      const audio = new this.platform.Audio();
      this.audio = audio;
      const fallback = () => {
        if (this.audio !== audio) return;
        this.stopAudio();
        this.synthesize(word, accent, repeat, generation);
      };
      audio.loop = repeat;
      audio.onplaying = () => { if (this.audio === audio) clearTimeout(this.timer); };
      audio.onerror = fallback;
      audio.src = core.pronunciationUrl(word, accent);
      this.timer = setTimeout(fallback, TIMEOUT);
      try {
        const playing = audio.play();
        if (playing) playing.catch(fallback);
      } catch {
        fallback();
      }
    }

    synthesize(word, accent, repeat, generation) {
      if (this.generation !== generation) return;
      const engine = this.platform.speechSynthesis;
      if (!engine || !this.platform.SpeechSynthesisUtterance) {
        this.report("当前浏览器的语音不可用。");
        return;
      }
      const voice = new this.platform.SpeechSynthesisUtterance(word);
      voice.lang = accent === "uk" ? "en-GB" : "en-US";
      if (!this.voices || !this.voices.length) {
        this.voices = engine.getVoices();
        if (engine.addEventListener && !this._voicesBound) {
          this._voicesBound = true;
          engine.addEventListener("voiceschanged", () => { this.voices = engine.getVoices(); });
        }
      }
      const english = this.voices.filter((item) => /^en\b/i.test(item.lang));
      const matching = english.filter((item) => item.lang.replace("_", "-").toLowerCase() === voice.lang.toLowerCase());
      const candidates = matching.length ? matching : english;
      if (candidates.length) voice.voice = candidates.find((item) => item.localService) || candidates[0];
      voice.onend = () => {
        if (this.utterance !== voice) return;
        this.utterance = null;
        if (repeat) setTimeout(() => this.synthesize(word, accent, true, generation), 140);
      };
      voice.onerror = () => {
        if (this.utterance !== voice) return;
        this.utterance = null;
        this.report("无法朗读。可按 Ctrl+J 重试或检查系统英文语音。");
      };
      this.utterance = voice;
      engine.speak(voice);
    }

    _audioContext() {
      const AudioContext = this.platform.AudioContext || this.platform.webkitAudioContext;
      if (!AudioContext) return null;
      this.context = this.context || new AudioContext();
      if (this.context.state === "suspended") this.context.resume().catch(() => {});
      return this.context;
    }

    keyClick() {
      try {
        const ctx = this._audioContext();
        if (!ctx) return;
        if (!this.clickBuffer) {
          const sr = ctx.sampleRate || 44100;
          const length = Math.max(1, Math.floor(sr * 0.026));
          const buffer = ctx.createBuffer(1, length, sr);
          const data = buffer.getChannelData(0);
          let seed = 0x51a7;
          for (let i = 0; i < length; i += 1) {
            seed = (seed * 1664525 + 1013904223) >>> 0;
            const noise = ((seed / 0xffffffff) * 2 - 1) * Math.exp(-i / (sr * 0.0022));
            const thock = Math.sin((2 * Math.PI * 310 * i) / sr) * Math.exp(-i / (sr * 0.0068));
            const click = Math.sin((2 * Math.PI * 1950 * i) / sr) * Math.exp(-i / (sr * 0.0014));
            data[i] = (noise * 0.32 + thock * 0.55 + click * 0.25) * 0.42;
          }
          this.clickBuffer = buffer;
        }
        const source = ctx.createBufferSource();
        source.buffer = this.clickBuffer;
        source.playbackRate.value = 0.96 + Math.random() * 0.08;
        const gain = ctx.createGain();
        gain.gain.value = 0.72;
        source.connect(gain).connect(ctx.destination);
        source.start();
      } catch {
        // Sound feedback is optional when audio output is unavailable.
      }
    }

    wordComplete() {
      try {
        const ctx = this._audioContext();
        if (!ctx) return;
        const start = ctx.currentTime;
        [[523.25, 0, 0.075], [659.25, 0.045, 0.095]].forEach(([freq, offset, dur]) => {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = "triangle";
          osc.frequency.setValueAtTime(freq, start + offset);
          gain.gain.setValueAtTime(0.0001, start + offset);
          gain.gain.linearRampToValueAtTime(0.065, start + offset + 0.008);
          gain.gain.exponentialRampToValueAtTime(0.0008, start + offset + dur);
          osc.connect(gain).connect(ctx.destination);
          osc.start(start + offset);
          osc.stop(start + offset + dur + 0.01);
        });
      } catch {
        // Sound feedback is optional when audio output is unavailable.
      }
    }

    beep() {
      try {
        const ctx = this._audioContext();
        if (!ctx) return;
        const tone = ctx.createOscillator();
        const volume = ctx.createGain();
        const start = ctx.currentTime;
        tone.type = "triangle";
        tone.frequency.setValueAtTime(210, start);
        tone.frequency.exponentialRampToValueAtTime(145, start + 0.11);
        volume.gain.setValueAtTime(0.11, start);
        volume.gain.exponentialRampToValueAtTime(0.001, start + 0.12);
        tone.connect(volume).connect(ctx.destination);
        tone.start(start);
        tone.stop(start + 0.12);
      } catch {
        // A visual error marker remains available when sound is unavailable.
      }
    }
  }

  root.VerbaPronunciation = Pronunciation;
})(typeof window !== "undefined" ? window : globalThis);
