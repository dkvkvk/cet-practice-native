"""A separate listening workspace with an A–B loop and local dictation draft."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QVBoxLayout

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
        self.setWindowTitle("精听摹写")
        self.resize(1070, 720)
        body = QVBoxLayout(self)
        body.setContentsMargins(25, 19, 25, 20)
        body.setSpacing(12)
        body.addWidget(label("精听摹写", "Title"))
        selected = getattr(parent, "paper", {})
        body.addWidget(label(paper_title(selected if selected.get("paper_key") == paper else {"paper_key": paper}), "Muted"))
        player, tools = box("AudioShelf", 14, 8)
        tools.addWidget(audio)
        self.loop = audio.loop
        self.loop.show()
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
        self.audio.select(paper, asset)
        self.audio.initial_seek = max(0, position)
        a, b = (saved.get(key) if type(saved.get(key)) is int else None for key in ("a", "b"))
        self.audio.set_markers(a, b)
        self.audio.markers_changed.connect(self.schedule_save)

    def schedule_save(self):
        self.saver.start()

    def save(self, notify=False):
        try:
            drafts = read_json(self.path, {})
            drafts[self.draft_key] = {"a": self.audio.marker_a, "b": self.audio.marker_b,
                                      "text": self.draft.toPlainText()[:80000]}
            write_json(self.path, drafts)
            if notify:
                self.status.setText("草稿已保存。")
        except (OSError, ValueError):
            self.status.setText("听写草稿暂时无法保存。")

    def toggle_reference(self):
        visible = self.comparison.isHidden()
        self.comparison.setVisible(visible)
        self.reveal.setText("收起原文" if visible else "展开原文")

    def save_selection(self):
        position = self.audio.marker_a if self.audio.marker_a is not None else self.audio.player.position()
        try:
            self.status.setText(self.add_context(self.transcript.textCursor(), position / 1000))
        except (OSError, ValueError) as error:
            self.status.setText(str(error))

    def done(self, result):
        self.saver.stop()
        self.save()
        self.audio.close_media()
        super().done(result)
