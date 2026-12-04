"""Quiet, locally synthesized ambient tracks with an in-memory WAV loop."""
from array import array
from io import BytesIO
import math
import sys
import wave

from PySide6.QtCore import QBuffer, QObject, QTimer, QIODevice, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer

PRESETS = {"off": "关闭", "rain": "细雨落窗", "brown": "书斋暖噪", "wind": "林间微风", "cafe": "静谧自习"}
RATE = 22050


def volume_level(value):
    return max(0, min(100, value))


def synthesize(preset, rate=RATE):
    if preset not in PRESETS or preset == "off":
        raise ValueError("请选择环境音预设。")
    length, overlap = rate * 8, rate // 4
    samples = []
    seed = 0x414D42
    fast = low = bass = 0.0
    for i in range(-overlap, length + overlap):
        seed = (seed * 1664525 + 1013904223) & 0xFFFFFFFF
        white = seed / 2147483648 - 1
        fast += (white - fast) * 0.26
        low += (white - low) * 0.052
        bass += (white - bass) * 0.014
        if i < 0:
            continue
        phase = math.tau * i / length
        if preset == "rain":
            sample = (0.42 * fast + 0.32 * low) * (0.78 + 0.12 * math.sin(phase * 2))
        elif preset == "brown":
            sample = 0.85 * low + 1.04 * bass
        elif preset == "wind":
            sample = (0.36 * fast + 0.30 * low - 0.60 * bass) * (0.47 + 0.27 * math.sin(phase))
        else:
            sample = 0.80 * low + 0.27 * bass + 0.05 * fast * (1 + math.sin(phase * 3))
        samples.append(sample)
    for i in range(overlap):
        mix = (1 - math.cos(math.pi * i / overlap)) / 2
        samples[i] = samples[length + i] * (1 - mix) + samples[i] * mix
    pcm = array("h", (round(sample * 30000) for sample in samples[:length]))
    if sys.byteorder == "big":
        pcm.byteswap()
    output = BytesIO()
    with wave.open(output, "wb") as track:
        track.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        track.writeframes(pcm.tobytes())
    return output.getvalue()


class AmbientAudio(QObject):
    changed = Signal()

    def __init__(self, parent=None, *, devices=QMediaDevices.audioOutputs):
        super().__init__(parent)
        self.devices = devices
        self.playing = self.requested = "off"
        self.volume = 35
        self.player = self.output = self.buffer = None
        self.buffers = {}
        self.fade = QTimer(self)
        self.fade.setInterval(20)
        self.fade.timeout.connect(self._step)

    def play(self, preset, volume):
        self.volume = volume_level(volume)
        if preset not in PRESETS or preset == "off":
            self.stop()
            return False
        if not self.devices():
            return False
        self.requested = preset
        if self.playing == "off":
            self._start()
        else:
            self.fade.start()
        return self.playing != "off"

    def set_volume(self, volume):
        self.volume = volume_level(volume)
        if self.output and self.playing != "off":
            self.fade.start()

    def stop(self):
        self.requested = "off"
        if self.playing != "off":
            self.fade.start()

    def close(self):
        self.requested = "off"
        self.fade.stop()
        self._release()

    def _release(self):
        was_playing = self.playing != "off"
        self.playing = "off"
        if self.player and was_playing:
            self.player.stop()
            self.player.setSource(QUrl())
        if self.buffer:
            self.buffer.close()
            self.buffer.deleteLater()
            self.buffer = None
        if was_playing:
            self.changed.emit()

    def _start(self):
        preset = self.requested
        if preset not in self.buffers:
            self.buffers[preset] = synthesize(preset)
        if self.player is None:
            self.player = QMediaPlayer(self)
            self.output = QAudioOutput(self)
            self.player.setAudioOutput(self.output)
            self.player.setLoops(QMediaPlayer.Loops.Infinite)
            self.player.errorOccurred.connect(self._error)
        self.output.setVolume(0)
        self.buffer = QBuffer(self)
        self.buffer.setData(self.buffers[preset])
        self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.playing = preset
        self.player.setSourceDevice(self.buffer, QUrl("memory:/ambient.wav"))
        self.player.play()
        self.fade.start()
        self.changed.emit()

    def _error(self, *_):
        self.close()

    def _step(self):
        target = self.volume / 100 * 0.32 if self.playing == self.requested else 0
        current = self.output.volume()
        step = 0.02
        if abs(target - current) > step:
            self.output.setVolume(current + math.copysign(step, target - current))
            return
        self.output.setVolume(target)
        self.fade.stop()
        if self.playing != self.requested:
            self._release()
            if self.requested != "off" and self.devices():
                self._start()
