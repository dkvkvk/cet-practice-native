"""A separate listening workspace with an A–B loop and local dictation draft."""
from PySide6.QtCore import QTimer
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QCheckBox, QDialog, QVBoxLayout

from runtime import paper_title, read_json, write_json
from ui import box, button, label, reader, set_reading_document, toolbar


def timestamp(milliseconds):
    seconds = max(0, milliseconds) / 1000
    return f"{int(seconds) // 60:02d}:{seconds % 60:04.1f}"


class DictationDialog(QDialog):
    def __init__(self, parent, audio, paper, asset, position, draft_key, references, add_context):
        super().__init__(parent)
        self.audio, self.draft_key, self.add_context = audio, draft_key, add_context
        self.path = audio.content.profile / "dictation.json"
        saved = read_json(self.path, {}).get(draft_key, {})
        self.marker_a = saved.get("a") if type(saved.get("a")) is int else None
        self.marker_b = saved.get("b") if type(saved.get("b")) is int else None
        self.setWindowTitle("精听与听写")
        self.resize(1070, 720)
        body = QVBoxLayout(self)
        body.setContentsMargins(25, 19, 25, 20)
        body.setSpacing(12)
        body.addWidget(label("精听与听写", "Title"))
        selected = getattr(parent, "paper", {})
        body.addWidget(label(paper_title(selected if selected.get("paper_key") == paper else {"paper_key": paper}), "Muted"))
        player, tools = box("AudioShelf", 14, 8)
        tools.addWidget(audio)
        self.loop = QCheckBox("循环 A–B")
        self.range = label("", "MonoLabel")
        self.range.setWordWrap(False)
        self.set_a = button("设 A 点", lambda: self.set_marker(True))
        self.set_b = button("设 B 点", lambda: self.set_marker(False))
        tools.addLayout(toolbar(self.set_a, self.set_b, button("清除区间", self.clear_markers), self.loop, None, self.range))
        body.addWidget(player)

        self.draft = reader()
        self.draft.setReadOnly(False)
        self.draft.setPlaceholderText("边听边写，草稿自动保存。")
        self.draft.setPlainText(saved.get("text") or "")
        draft_panel, draft_layout = box("Card", 15, 9)
        draft_layout.addWidget(label("听写草稿", "Heading"))
        draft_layout.addWidget(self.draft, 1)
        body.addWidget(draft_panel, 1)
        self.transcript = reader()
        self.transcript.setMinimumHeight(122)
        set_reading_document(self.transcript, references)
        reference_panel, reference_layout = box("Card", 12, 9)
        self.reveal = button("展开原文", self.toggle_reference)
        reference_layout.addLayout(toolbar(label("原文核对", "Heading"), None, self.reveal))
        self.comparison = self.transcript
        self.comparison.hide()
        reference_layout.addWidget(self.comparison)
        body.addWidget(reference_panel)
        self.save_word = button("添加选词及原句", self.save_selection)
        self.save_word.setEnabled(False)
        self.transcript.selectionChanged.connect(lambda: self.save_word.setEnabled(self.transcript.textCursor().hasSelection()))
        self.status = label("", "Muted")
        self.status.setWordWrap(False)
        body.addLayout(toolbar(self.save_word, self.status, None, button("保存草稿", lambda: self.save(True)),
                               button("返回练习", self.reject)))

        self.saver = QTimer(self)
        self.saver.setSingleShot(True)
        self.saver.setInterval(400)
        self.saver.timeout.connect(self.save)
        self.draft.textChanged.connect(self.schedule_save)
        self.audio.player.positionChanged.connect(self.repeat)
        self.audio.player.durationChanged.connect(self.refresh_range)
        self.audio.player.mediaStatusChanged.connect(self.restart_at_end)
        self.audio.select(paper, asset)
        self.audio.initial_seek = max(0, position)
        self.refresh_range()

    def schedule_save(self):
        self.saver.start()

    def save(self, notify=False):
        try:
            drafts = read_json(self.path, {})
            drafts[self.draft_key] = {"a": self.marker_a, "b": self.marker_b, "text": self.draft.toPlainText()[:80000]}
            write_json(self.path, drafts)
            if notify:
                self.status.setText("草稿已保存。")
        except (OSError, ValueError):
            self.status.setText("听写草稿暂时无法保存。")

    def set_marker(self, beginning):
        point = self.audio.player.position()
        if beginning:
            self.marker_a = point
            if self.marker_b is not None and self.marker_b < point + 300:
                self.marker_b = None
        elif self.marker_a is None or point < self.marker_a + 300:
            self.status.setText("先设置 A 点，B 点至少晚 0.3 秒。")
            return
        else:
            self.marker_b = point
        self.status.setText("")
        self.refresh_range()
        self.schedule_save()

    def clear_markers(self):
        self.marker_a = self.marker_b = None
        self.refresh_range()
        self.schedule_save()

    def valid_interval(self):
        return (self.marker_a is not None and self.marker_b is not None
                and 0 <= self.marker_a <= self.marker_b - 300 and self.marker_b <= self.audio.player.duration())

    def refresh_range(self, *_):
        ready = self.audio.player.duration() > 0
        self.set_a.setEnabled(ready)
        self.set_b.setEnabled(ready)
        self.loop.setEnabled(self.valid_interval())
        if not self.valid_interval():
            self.loop.setChecked(False)
        a = timestamp(self.marker_a) if self.marker_a is not None else "—"
        b = timestamp(self.marker_b) if self.marker_b is not None else "—"
        self.range.setText(f"A {a}   B {b}")

    def repeat(self, position):
        if self.loop.isChecked() and self.valid_interval() and position >= self.marker_b:
            self.audio.player.setPosition(self.marker_a)

    def restart_at_end(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia and self.loop.isChecked() and self.valid_interval():
            self.audio.player.setPosition(self.marker_a)
            self.audio.player.play()

    def toggle_reference(self):
        visible = self.comparison.isHidden()
        self.comparison.setVisible(visible)
        self.reveal.setText("收起原文" if visible else "展开原文")

    def save_selection(self):
        position = self.marker_a if self.marker_a is not None else self.audio.player.position()
        try:
            self.status.setText(self.add_context(self.transcript.textCursor(), position / 1000))
        except (OSError, ValueError) as error:
            self.status.setText(str(error))

    def done(self, result):
        self.saver.stop()
        self.save()
        self.audio.close_media()
        super().done(result)
