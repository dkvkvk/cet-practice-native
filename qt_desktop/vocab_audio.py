"""Nonblocking word pronunciation with a bounded MP3 cache, native speech fallback, and typing SFX."""
import hashlib
import math
import os
import re
import struct
from uuid import uuid4
import wave

from PySide6.QtCore import QLocale, QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer, QSoundEffect
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtTextToSpeech import QTextToSpeech

from vocab_practice import pronunciation_url, speech_term

MAX_CLIP = 1024 * 1024
MAX_CACHE = 24 * 1024 * 1024
AUDIO_TIMEOUT = 4500


def mp3_header(data):
    return data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 0xff and data[1] & 0xe0 == 0xe0)


class AudioCache:
    def __init__(self, profile, limit=MAX_CACHE):
        self.root = profile / "audio_cache"
        self.limit = limit

    def path(self, term, accent):
        key = hashlib.sha256(f"{accent}\0{term}".encode("utf-8")).hexdigest()
        return self.root / (key + ".mp3")

    def find(self, term, accent):
        path = self.path(term, accent)
        try:
            if not 0 < path.stat().st_size <= MAX_CLIP:
                return None
            with path.open("rb") as file:
                if not mp3_header(file.read(3)):
                    return None
            os.utime(path, None)
        except OSError:
            return None
        return path

    def save(self, term, accent, data):
        if not 0 < len(data) <= MAX_CLIP or not mp3_header(data):
            raise ValueError("有道发音没有返回有效音频。")
        path = self.path(term, accent)
        self.root.mkdir(parents=True, exist_ok=True)
        files = []
        for other in self.root.glob("*.mp3"):
            if other == path or not re.fullmatch("[0-9a-f]{64}", other.stem):
                continue
            try:
                stat = other.stat()
                files.append((stat.st_mtime_ns, stat.st_size, other))
            except OSError:
                continue
        size = len(data) + sum(item[1] for item in files)
        for _, length, other in sorted(files):
            if size <= self.limit:
                break
            try:
                other.unlink(missing_ok=True)
                size -= length
            except OSError:
                continue
        if size > self.limit:
            raise OSError("发音缓存空间不足。")
        temp = path.with_suffix("." + uuid4().hex + ".tmp")
        try:
            temp.write_bytes(data)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        return path


def _write_pcm_wav(path, samples, sample_rate=22050):
    if path.is_file() and path.stat().st_size > 44:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix("." + uuid4().hex + ".tmp")
    try:
        with wave.open(str(temp), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            pcm = bytearray()
            for sample in samples:
                clamped = max(-1.0, min(1.0, sample))
                pcm.extend(struct.pack("<h", int(clamped * 32767)))
            wav.writeframes(bytes(pcm))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def _build_sfx_files(root):
    sr = 22050
    seed = 0x51A7
    click_samples = []
    soft_samples = []
    for i in range(int(sr * 0.026)):
        seed = (seed * 1664525 + 1013904223) & 0xFFFFFFFF
        noise = ((seed / 0xFFFFFFFF) * 2.0 - 1.0) * math.exp(-i / (sr * 0.0022))
        thock = math.sin(2.0 * math.pi * 310.0 * i / sr) * math.exp(-i / (sr * 0.0068))
        snap = math.sin(2.0 * math.pi * 1950.0 * i / sr) * math.exp(-i / (sr * 0.0014))
        click_samples.append((noise * 0.32 + thock * 0.55 + snap * 0.25) * 0.42)
        wood = math.sin(2.0 * math.pi * 240.0 * i / sr) * math.exp(-i / (sr * 0.0078))
        soft_samples.append((noise * 0.12 + wood * 0.68) * 0.38)

    correct_samples = []
    total_correct = int(sr * 0.145)
    offset2 = int(sr * 0.045)
    for i in range(total_correct):
        val = 0.0
        if i < int(sr * 0.08):
            env1 = min(1.0, i / (sr * 0.006)) * math.exp(-i / (sr * 0.028))
            val += math.sin(2.0 * math.pi * 523.25 * i / sr) * env1 * 0.22
        if i >= offset2:
            j = i - offset2
            env2 = min(1.0, j / (sr * 0.006)) * math.exp(-j / (sr * 0.036))
            val += math.sin(2.0 * math.pi * 659.25 * j / sr) * env2 * 0.22
        correct_samples.append(val)

    wrong_samples = []
    total_wrong = int(sr * 0.115)
    for i in range(total_wrong):
        t = i / total_wrong
        freq = 210.0 - 65.0 * t
        env = min(1.0, i / (sr * 0.005)) * math.exp(-i / (sr * 0.042))
        wrong_samples.append(math.sin(2.0 * math.pi * freq * i / sr) * env * 0.28)

    return {
        "mechanical": _write_pcm_wav(root / "sfx_click_v1.wav", click_samples, sr),
        "soft": _write_pcm_wav(root / "sfx_soft_v1.wav", soft_samples, sr),
        "correct": _write_pcm_wav(root / "sfx_correct_v1.wav", correct_samples, sr),
        "wrong": _write_pcm_wav(root / "sfx_wrong_v1.wav", wrong_samples, sr),
    }


class KeySoundPlayer(QObject):
    """Preload bounded sound pools outside the typing path."""

    def __init__(self, profile, parent=None):
        super().__init__(parent)
        self.root = profile / "audio_cache"
        self.style = "mechanical"
        self.volume = 0
        self.effects = {}
        self.click_index = 0
        self.devices = QMediaDevices(self)
        self.devices.audioOutputsChanged.connect(self.reload_devices)

    def configure(self, style, volume):
        self.style, self.volume = style, volume
        if not volume:
            self.stop()
            return
        if not self.effects and not QMediaDevices.defaultAudioOutput().isNull():
            try:
                paths = _build_sfx_files(self.root)
            except OSError:
                return
            for key, path in paths.items():
                pool = [QSoundEffect(self) for _ in range(3 if key in ("soft", "mechanical") else 1)]
                for effect in pool:
                    effect.setSource(QUrl.fromLocalFile(str(path)))
                self.effects[key] = pool
        for pool in self.effects.values():
            for effect in pool:
                effect.setVolume(volume / 100)

    def reload_devices(self):
        self.stop()
        for pool in self.effects.values():
            for effect in pool:
                effect.deleteLater()
        self.effects.clear()
        self.configure(self.style, self.volume)

    def stop(self):
        for pool in self.effects.values():
            for effect in pool:
                if effect.isPlaying():
                    effect.stop()

    def _play(self, key, index=0):
        pool = self.effects.get(key)
        if pool and self.volume:
            effect = pool[index % len(pool)]
            if effect.status() == QSoundEffect.Status.Ready:
                effect.play()

    def click(self):
        self._play(self.style, self.click_index)
        self.click_index = (self.click_index + 1) % 3

    def correct(self):
        self._play("correct")

    def wrong(self):
        self._play("wrong")


class Pronunciation(QObject):
    status = Signal(str)

    def __init__(self, profile, parent=None):
        super().__init__(parent)
        self.cache = AudioCache(profile)
        self.network = QNetworkAccessManager(self)
        self.reply = None
        self.player = None
        self.output = None
        self.engine = None
        self.voice = None
        self.current = None
        self.started_voice = False
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self._fallback)

    def _stop_media(self):
        self.timer.stop()
        if self.reply:
            reply, self.reply = self.reply, None
            reply.abort()
            reply.deleteLater()
        if self.player:
            player, self.player = self.player, None
            player.stop()
            player.setSource(QUrl())
            player.deleteLater()

    def stop(self):
        self.current = self.voice = None
        self._stop_media()
        if self.engine:
            self.engine.stop()

    def speak(self, term, accent="us", repeat=False):
        self.stop()
        term = speech_term(term)
        if not term:
            return
        self.current = (term, accent, repeat)
        if path := self.cache.find(term, accent):
            self._play(path)
            return
        request = QNetworkRequest(QUrl(pronunciation_url(term, accent)))
        request.setTransferTimeout(AUDIO_TIMEOUT)
        self.reply = reply = self.network.get(request)
        reply.setReadBufferSize(MAX_CLIP + 1)
        reply.readyRead.connect(lambda: reply.abort() if reply.bytesAvailable() > MAX_CLIP else None)
        reply.finished.connect(lambda: self._downloaded(reply))
        self.timer.start(AUDIO_TIMEOUT)

    def _downloaded(self, reply):
        if reply is not self.reply:
            return
        self.reply = None
        self.timer.stop()
        okay = reply.error() == QNetworkReply.NetworkError.NoError
        kind = str(reply.header(QNetworkRequest.KnownHeaders.ContentTypeHeader) or "").lower()
        data = bytes(reply.readAll())
        reply.deleteLater()
        if okay and (kind.startswith("audio/") or "application/octet-stream" in kind):
            try:
                self._play(self.cache.save(*self.current[:2], data))
                return
            except (OSError, ValueError):
                pass
        self._fallback()

    def _play(self, path):
        if not self.output:
            self.output = QAudioOutput(self)
        self.player = player = QMediaPlayer(self)
        player.setAudioOutput(self.output)
        player.setLoops(QMediaPlayer.Infinite if self.current[2] else QMediaPlayer.Once)
        player.errorOccurred.connect(lambda *_: self._fallback() if player is self.player else None)
        player.playbackStateChanged.connect(
            lambda state: self.timer.stop() if player is self.player and state == QMediaPlayer.PlayingState else None)
        self.timer.start(AUDIO_TIMEOUT)
        player.setSource(QUrl.fromLocalFile(str(path)))
        if self.player is player:
            player.play()

    def _fallback(self):
        self._stop_media()
        if not self.current or self.voice is not None:
            return
        term, accent, repeat = self.current
        if not self.engine:
            self.engine = QTextToSpeech(self)
            self.engine.stateChanged.connect(self._voice_changed)
        locales = [locale for locale in self.engine.availableLocales() if locale.language() == QLocale.Language.English]
        wanted = QLocale("en_GB" if accent == "uk" else "en_US")
        if not locales:
            self.status.emit("无法朗读。请在系统语言设置中安装英文语音。")
            return
        locale = next((item for item in locales if item.name() == wanted.name()), locales[0])
        self.engine.setLocale(locale)
        self.voice = (term, repeat)
        self.started_voice = False
        self.engine.say(term)

    def _voice_changed(self, state):
        if self.voice is None:
            return
        if state == QTextToSpeech.State.Speaking:
            self.started_voice = True
        elif state == QTextToSpeech.State.Ready and self.started_voice:
            term, repeat = self.voice
            self.started_voice = False
            if repeat:
                voice = self.voice
                QTimer.singleShot(0, self, lambda: self.engine.say(term) if self.voice is voice else None)
            else:
                self.voice = None
        elif state == QTextToSpeech.State.Error:
            self.voice = None
            self.status.emit("无法朗读。请检查系统英文语音。")
