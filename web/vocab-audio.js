// Word playback uses Youdao first and system speech when online playback fails.
(function (root) {
  "use strict";

  const core = root.VerbaVocabCore;
  const TIMEOUT = 4500;

  function keyBuffers(ctx) {
    const rate = ctx.sampleRate;
    const make = (seconds) => ctx.createBuffer(1, Math.floor(rate * seconds), rate);
    const buffers = { mechanical: make(0.026), soft: make(0.026), correct: make(0.145), wrong: make(0.115) };
    const mechanical = buffers.mechanical.getChannelData(0);
    const soft = buffers.soft.getChannelData(0);
    const wave = (frequency, index) => Math.sin(2 * Math.PI * frequency * index / rate);
    const decay = (index, seconds) => Math.exp(-index / (rate * seconds));
    let seed = 0x51a7;
    for (let i = 0; i < mechanical.length; i += 1) {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      const noise = ((seed / 0xffffffff) * 2 - 1) * decay(i, 0.0022);
      mechanical[i] = (noise * 0.32 + wave(310, i) * decay(i, 0.0068) * 0.55 +
                       wave(1950, i) * decay(i, 0.0014) * 0.25) * 0.42;
      soft[i] = (noise * 0.12 + wave(240, i) * decay(i, 0.0078) * 0.68) * 0.38;
    }
    const correct = buffers.correct.getChannelData(0);
    const secondNote = Math.floor(rate * 0.045);
    const attack = (i, seconds) => Math.min(1, i / (rate * seconds));
    for (let i = 0; i < correct.length; i += 1) {
      const j = i - secondNote;
      if (i < Math.floor(rate * 0.08)) correct[i] = wave(523.25, i) * attack(i, 0.006) * decay(i, 0.028) * 0.22;
      if (j >= 0) correct[i] += wave(659.25, j) * attack(j, 0.006) * decay(j, 0.036) * 0.22;
    }
    const wrong = buffers.wrong.getChannelData(0);
    for (let i = 0; i < wrong.length; i += 1) {
      wrong[i] = wave(210 - 65 * i / wrong.length, i) * attack(i, 0.005) * decay(i, 0.042) * 0.28;
    }
    return buffers;
  }

  class Pronunciation {
    constructor(report, platform = root) {
      this.platform = platform;
      this.report = report;
      this.audio = null;
      this.preloaded = null;
      this.utterance = null;
      this.timer = null;
      this.generation = 0;
      this.context = null;
      this.buffers = null;
      this.sounds = new Map();
      this.resuming = null;
      this.voiceTimer = null;
    }

    stopAudio() {
      clearTimeout(this.timer);
      this.timer = null;
      if (this.audio) {
        const audio = this.audio;
        this.audio = null;
        audio.onplaying = audio.onerror = null;
        audio.pause();
        audio.removeAttribute("src");
        audio.load?.();
      }
    }

    stop() {
      this.generation += 1;
      clearTimeout(this.voiceTimer);
      this.voiceTimer = null;
      this.stopAudio();
      if (this.utterance) {
        this.utterance.onend = this.utterance.onerror = null;
        this.utterance = null;
        this.platform.speechSynthesis.cancel();
      }
    }

    clearPreload() {
      const pending = this.preloaded;
      this.preloaded = null;
      if (!pending) return;
      pending.audio.removeAttribute("src");
      pending.audio.load?.();
    }

    keepPreload(term, accent = "us") {
      if (!this.preloaded) return;
      const word = core.speechTerm(term);
      if (!word || this.preloaded.url !== core.pronunciationUrl(word, accent)) this.clearPreload();
    }

    preload(term, accent = "us") {
      const word = core.speechTerm(term);
      const url = word && core.pronunciationUrl(word, accent);
      if (url && this.preloaded?.url === url) return;
      this.clearPreload();
      if (!url || this.platform.navigator?.connection?.saveData) return;
      try {
        const audio = new this.platform.Audio();
        audio.preload = "auto";
        audio.src = url;
        this.preloaded = { audio, url };
        audio.load?.();
      } catch {
        this.clearPreload();
      }
    }

    speak(term, accent = "us", repeat = false, rate = 1) {
      this.stop();
      const word = core.speechTerm(term);
      if (!word) return;
      const generation = this.generation;
      const url = core.pronunciationUrl(word, accent);
      let audio;
      try {
        if (this.preloaded?.url === url) {
          audio = this.preloaded.audio;
          this.preloaded = null;
        } else audio = new this.platform.Audio();
      } catch {
        this.synthesize(word, accent, repeat, generation, false, rate);
        return;
      }
      this.audio = audio;
      const fallback = () => {
        if (this.audio !== audio) return;
        this.stopAudio();
        this.synthesize(word, accent, repeat, generation, false, rate);
      };
      audio.loop = repeat;
      audio.onplaying = () => { if (this.audio === audio) clearTimeout(this.timer); };
      audio.onerror = fallback;
      audio.playbackRate = rate;
      if (audio.src !== url) audio.src = url;
      this.timer = setTimeout(fallback, TIMEOUT);
      try {
        const playing = audio.play();
        if (playing) playing.catch(fallback);
      } catch {
        fallback();
      }
    }

    speakOffline(term, accent = "us") {
      this.stop();
      const word = core.speechTerm(term);
      if (word) this.synthesize(word, accent, false, this.generation, true);
    }

    speakSentence(sentence, accent = "us", rate = 1) {
      this.stop();
      if (sentence.trim()) this.synthesize(sentence, accent, false, this.generation, true, rate);
    }

    synthesize(word, accent, repeat, generation, localOnly = false, rate = 1) {
      if (this.generation !== generation) return;
      const engine = this.platform.speechSynthesis;
      if (!engine || !this.platform.SpeechSynthesisUtterance) {
        this.report("当前浏览器的语音不可用。");
        return;
      }
      const voice = new this.platform.SpeechSynthesisUtterance(word);
      voice.lang = accent === "uk" ? "en-GB" : "en-US";
      voice.rate = rate;
      const english = engine.getVoices().filter((item) => /^en\b/i.test(item.lang) && (!localOnly || item.localService));
      if (localOnly && !english.length) {
        this.report("当前设备没有可用的离线英文语音。");
        return;
      }
      const matching = english.filter((item) => item.lang.replace("_", "-").toLowerCase() === voice.lang.toLowerCase());
      const candidates = matching.length ? matching : english;
      if (candidates.length) voice.voice = candidates.find((item) => item.localService) || candidates[0];
      voice.onend = () => {
        if (this.utterance !== voice) return;
        this.utterance = null;
        if (repeat) this.voiceTimer = setTimeout(() => this.synthesize(word, accent, true, generation, localOnly, rate), 140);
      };
      voice.onerror = () => {
        if (this.utterance !== voice) return;
        this.utterance = null;
        this.report("无法朗读。可按 Ctrl+J 重试或检查系统英文语音。");
      };
      this.utterance = voice;
      try {
        engine.speak(voice);
      } catch {
        voice.onerror();
      }
    }

    prepareKeySounds(volume = 70) {
      if (!volume) {
        this.stopKeySounds();
        return;
      }
      try {
        const AudioContext = this.platform.AudioContext || this.platform.webkitAudioContext;
        if (!AudioContext) return;
        const ctx = this.context || (this.context = new AudioContext());
        if (!this.buffers) this.buffers = keyBuffers(ctx);
        this.unlockKeySounds();
      } catch {
        // Typing remains available when audio initialization fails.
      }
    }

    unlockKeySounds() {
      const ctx = this.context;
      if (ctx?.state === "suspended" && !this.resuming) {
        try {
          const resume = ctx.resume().catch(() => {}).finally(() => {
            if (this.resuming === resume) this.resuming = null;
          });
          this.resuming = resume;
        } catch {
          // A browser may reject audio while its output is unavailable.
        }
      }
    }

    playKeySound(key, volume, channel = key) {
      const ctx = this.context;
      if (!volume || !ctx || ctx.state !== "running" || !this.buffers) return;
      const playing = this.sounds.get(channel) || [];
      this.sounds.set(channel, playing);
      const maxSounds = channel === "click" ? 3 : 1;
      if (playing.length >= maxSounds) playing[0]();
      let source;
      let gain;
      const release = () => {
        const index = playing.indexOf(stop);
        if (index === -1) return;
        playing.splice(index, 1);
        if (source) {
          source.onended = null;
          source.disconnect();
        }
        if (gain) gain.disconnect();
      };
      playing.push(stop);
      try {
        source = ctx.createBufferSource();
        source.buffer = this.buffers[key];
        gain = ctx.createGain();
        gain.gain.value = volume / 100;
        source.connect(gain).connect(ctx.destination);
        source.onended = release;
        source.start();
      } catch {
        stop();
      }

      function stop() {
        if (source) {
          try { source.stop(); } catch {}
        }
        release();
      }
    }

    stopKeySounds() {
      for (const playing of this.sounds.values()) {
        while (playing.length) playing[0]();
      }
      this.sounds.clear();
    }

    releaseKeySounds() {
      this.stopKeySounds();
      const ctx = this.context;
      this.context = this.buffers = this.resuming = null;
      if (ctx && ctx.state !== "closed") ctx.close().catch(() => {});
    }

    keyClick(style = "mechanical", volume = 70) {
      this.playKeySound(style, volume, "click");
    }

    wordComplete(volume = 70) {
      this.playKeySound("correct", volume);
    }

    beep(volume = 70) {
      this.playKeySound("wrong", volume);
    }
  }

  root.VerbaPronunciation = Pronunciation;
})(typeof window !== "undefined" ? window : globalThis);
