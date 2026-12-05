"""A monotonic two-phase focus timer and a synthesized, in-memory chime."""
from array import array
from io import BytesIO
import math
import sys
import time
import wave

from PySide6.QtCore import QBuffer, QIODevice, QObject, QSignalBlocker, QTimer, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
from PySide6.QtWidgets import QCheckBox, QDialog, QSpinBox, QVBoxLayout

from ui import button, label, toolbar


class FocusTimer:
    def __init__(self, minutes, complete, clock=time.monotonic):
        self.minutes = minutes
        self.complete = complete
        self.clock = clock
        self.phase = "focus"
        self.reset()

    def reset(self):
        self.deadline = self.paused = self.duration = None

    def advance(self):
        self.phase = "break" if self.phase == "focus" else "focus"
        self.reset()

    def remaining(self):
        if self.deadline is not None:
            return max(0, self.deadline - self.clock())
        return self.paused if self.paused is not None else self.minutes(self.phase) * 60

    def start(self):
        if self.deadline is None:
            if self.duration is None:
                self.duration = self.minutes(self.phase)
            self.deadline = self.clock() + (self.paused if self.paused is not None else self.duration * 60)
            self.paused = None

    def pause(self):
        if self.deadline is not None and not self.tick():
            self.paused = self.remaining()
            self.deadline = None

    def tick(self):
        if self.deadline is None or self.remaining() > 0:
            return False
        phase, minutes = self.phase, self.duration
        self.advance()
        self.complete(phase, minutes)
        return True


def chime_wave(rate=22050):
    samples = array("h")
    for index in range(round(rate * .42)):
        t = index / rate
        sample = 0
        for start, hz in ((0, 523.25), (.14, 659.25)):
            elapsed = t - start
            if 0 <= elapsed < .24:
                fade = min(elapsed / .025, (.24 - elapsed) / .215)
                sample += math.sin(math.tau * hz * elapsed) * fade * .16
        samples.append(round(sample * 32767))
    if sys.byteorder == "big":
        samples.byteswap()
    data = BytesIO()
    with wave.open(data, "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        stream.writeframes(samples.tobytes())
    return data.getvalue()


class FocusChime(QObject):
    def __init__(self, parent=None, *, devices=QMediaDevices.audioOutputs):
        super().__init__(parent)
        self.devices = devices
        self.player = self.buffer = None

    def play(self):
        if not self.devices():
            return False
        if self.player is None:
            self.player = QMediaPlayer(self)
            self.output = QAudioOutput(self)
            self.output.setVolume(.4)
            self.player.setAudioOutput(self.output)
            self.buffer = QBuffer(self)
            self.buffer.setData(chime_wave())
            self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        else:
            self.player.stop()
        self.buffer.seek(0)
        self.player.setSourceDevice(self.buffer, QUrl("memory:/focus-chime.wav"))
        self.player.setPosition(0)
        self.player.play()
        return True


class FocusDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.study = window.book.study
        self.chime = FocusChime(self)
        self.timer = FocusTimer(lambda phase: self.study.setting("focus_minutes" if phase == "focus" else "break_minutes"),
                                self.finish_phase)
        self.setWindowTitle("番茄专注钟")
        self.setMinimumWidth(370)
        layout = QVBoxLayout(self)
        layout.addWidget(label("番茄专注钟", "Heading"))
        self.clock = label("", "Title")
        layout.addWidget(self.clock)
        self.toggle = button("开始", self.toggle_clock, "Primary")
        layout.addLayout(toolbar(self.toggle, button("重置", self.reset), button("跳过阶段", self.skip)))
        layout.addLayout(toolbar(button("25 / 5", lambda: self.apply_preset(25, 5)),
                                 button("45 / 10", lambda: self.apply_preset(45, 10)), None))
        self.minutes = QSpinBox(minimum=5, maximum=120)
        self.rest = QSpinBox(minimum=1, maximum=30)
        self.minutes.setAccessibleName("专注分钟")
        self.rest.setAccessibleName("休息分钟")
        layout.addLayout(toolbar(label("专注分钟"), self.minutes, label("休息分钟"), self.rest))
        self.auto_stop = QCheckBox("专注完成后停止环境音")
        layout.addWidget(self.auto_stop)
        self.minutes.valueChanged.connect(lambda value: self.edit("focus_minutes", value))
        self.rest.valueChanged.connect(lambda value: self.edit("break_minutes", value))
        self.auto_stop.toggled.connect(lambda enabled: self.edit("focus_auto_stop_ambient", enabled))
        layout.addLayout(toolbar(None, button("关闭", self.accept, "Quiet")))
        ticker = QTimer(self)
        ticker.setInterval(250)
        ticker.timeout.connect(self.refresh)
        ticker.start()

    def open_panel(self, parent=None):
        # The dialog stays owned by the main window so its timer survives practice dialogs.
        handle = parent.windowHandle() if parent is not None else None
        self.winId()
        self.windowHandle().setTransientParent(handle)
        self.load_values()
        self.refresh()
        self.toggle.setFocus()
        self.exec()

    def load_values(self):
        for control, key in ((self.minutes, "focus_minutes"), (self.rest, "break_minutes")):
            with QSignalBlocker(control):
                control.setValue(self.study.setting(key))
        with QSignalBlocker(self.auto_stop):
            self.auto_stop.setChecked(self.study.setting("focus_auto_stop_ambient"))

    def edit(self, key, value):
        self.window.study_action(lambda: self.study.set_setting(key, value))
        self.refresh()

    def apply_preset(self, minutes, rest):
        self.window.study_action(lambda: self.study.set_settings({"focus_minutes": minutes, "break_minutes": rest}))
        self.load_values()
        self.refresh()

    def reset(self):
        self.timer.reset()
        self.refresh()

    def skip(self):
        self.timer.advance()
        self.refresh()

    def toggle_clock(self):
        if self.timer.deadline is None:
            self.timer.start()
        else:
            self.timer.pause()
        self.refresh()

    def finish_phase(self, phase, minutes):
        if phase == "focus":
            self.window.study_action(lambda: self.study.record("wordbook", delta={"focus_minutes": minutes}))
            if self.study.setting("focus_auto_stop_ambient"):
                self.window.ambient.stop()
            if self.window.current in ("today", "study"):
                self.window.study_action(self.window.stack.currentWidget().refresh)
        self.chime.play()

    def refresh(self):
        self.timer.tick()
        seconds = math.ceil(self.timer.remaining())
        phase = "专注" if self.timer.phase == "focus" else "休息"
        self.clock.setText(f"{phase} {seconds // 60:02d}:{seconds % 60:02d}")
        active = self.timer.deadline is not None
        self.toggle.setText("暂停" if active else "继续" if self.timer.paused is not None else "开始")
        self.window.refresh_focus_status(self.clock.text() if active else "番茄专注钟")
