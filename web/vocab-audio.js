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

    beep() {
      const AudioContext = this.platform.AudioContext || this.platform.webkitAudioContext;
      if (!AudioContext) return;
      try {
        this.context = this.context || new AudioContext();
        if (this.context.state === "suspended") this.context.resume().catch(() => {});
        const tone = this.context.createOscillator();
        const volume = this.context.createGain();
        const start = this.context.currentTime;
        tone.frequency.value = 230;
        volume.gain.setValueAtTime(0.09, start);
        volume.gain.exponentialRampToValueAtTime(0.001, start + 0.12);
        tone.connect(volume).connect(this.context.destination);
        tone.start(start);
        tone.stop(start + 0.12);
      } catch {
        // A visual error marker remains available when sound is unavailable.
      }
    }
  }

  root.VerbaPronunciation = Pronunciation;
})(typeof window !== "undefined" ? window : globalThis);
