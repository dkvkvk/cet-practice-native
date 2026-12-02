"""Nonblocking word pronunciation with a bounded MP3 cache and native speech fallback."""
import hashlib
import os
import re
from uuid import uuid4

from PySide6.QtCore import QLocale, QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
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
