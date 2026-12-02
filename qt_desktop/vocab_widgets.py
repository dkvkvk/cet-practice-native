"""Native inputs, dialogs and feedback for the vocabulary page."""
from html import escape

from PySide6.QtCore import QEvent, QThreadPool, Qt, Slot
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHeaderView, QLineEdit, QPushButton, QVBoxLayout

from ui import Job, box, button, label, reader, set_rows, table, theme_colors, toolbar
from vocab_dicts import catalog, source_urls
from vocab_practice import masked_letters, score

PRACTICE_OPTIONS = (
    ("auto_read", "自动朗读下一词"), ("repeat_audio", "循环朗读"),
    ("error_sound", "错误提示音"), ("peek", "按住 Tab 或悬停偷看"),
    ("ignore_case", "忽略大小写"), ("shuffle", "章内乱序"),
)


def phonetics(row):
    return "    ".join(f"{title} {('/' + value.strip('/') + '/') if value else '—'}"
                       for title, value in (("美", row.get("usphone")), ("英", row.get("ukphone"))))


class VocabularyDirectory(QDialog):
    def __init__(self, study, cache, parent=None):
        super().__init__(parent)
        self.study, self.cache = study, cache
        self.selected = self.job = None
        self.setWindowTitle("精选词库")
        self.resize(650, 575)
        body = QVBoxLayout(self)
        body.setContentsMargins(22, 22, 22, 22)
        body.addWidget(label("精选词库", "Title"))
        body.addWidget(label("每章 20 词。打开词书时下载，缓存完成后可离线练习。", "Muted"))
        self.books = list(catalog())
        self.books.extend(dict(value["local"], id=key, category="本地词书")
                          for key, value in study.data["book_progress"].items() if "local" in value)
        self.list = table(["词书", "分类", "词数", "缓存"])
        self.list.setAccessibleName("精选与本地词书目录")
        self.list.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        set_rows(self.list, [(row["name"], row["category"], row["length"],
                              "本机可用" if cache.available(row["id"]) else "尚未缓存")
                             for row in self.books])
        self.list.currentCellChanged.connect(self.update_selection)
        self.list.cellDoubleClicked.connect(lambda *_: self.load_book())
        body.addWidget(self.list, 1)
        self.detail = label("", "Muted")
        body.addWidget(self.detail)
        self.mirror = QLineEdit(study.mirror)
        self.mirror.setAccessibleName("自定义词库镜像 URL")
        self.mirror.setPlaceholderText("默认镜像 · 可填写目录 URL 或当前词书 JSON 地址")
        self.save_mirror = button("保存镜像", lambda: self.remember_mirror())
        body.addLayout(toolbar(self.mirror, self.save_mirror))
        self.status = label("", "Muted")
        self.status.setOpenExternalLinks(False)
        body.addWidget(self.status)
        self.load = button("打开词书", self.load_book, "Primary")
        self.redownload = button("重新下载", lambda: self.load_book(replace=True))
        self.import_local = button("导入本地 JSON", self.import_book)
        body.addLayout(toolbar(self.import_local, None, self.redownload, self.load))
        active = study.setting("active_book")
        if self.books:
            self.list.selectRow(next((i for i, row in enumerate(self.books) if row["id"] == active), 0))
        self.update_selection()

    def update_selection(self, *_):
        index = self.list.currentRow()
        row = self.books[index] if index >= 0 else {}
        self.detail.setText(row.get("description", "请在本机导入相同的 JSON 以继续学习。" if row else ""))
        self.load.setEnabled(bool(row) and self.job is None)
        self.redownload.setEnabled(bool(row.get("url")) and self.job is None)

    def remember_mirror(self):
        value = self.mirror.text().strip()
        try:
            if value:
                if len(value) > 2048:
                    raise ValueError("镜像地址过长。")
                source_urls(catalog()[0], value)
            if value != self.study.mirror:
                self.study.commit(self.study.data, mirror=value)
                self.status.setText("镜像已保存。可重新下载已缓存的词书。")
        except (IndexError, OSError, ValueError) as error:
            self.status.setText(str(error))
            return False
        return True

    def load_book(self, replace=False):
        index = self.list.currentRow()
        if self.job is not None or index < 0 or not self.remember_mirror():
            return
        info, mirror = self.books[index], self.study.mirror
        self.run_job(lambda *_: (info, self.cache.open(info, mirror, replace)))

    def import_book(self):
        filename, _ = QFileDialog.getOpenFileName(self, "导入本地词书", "", "JSON 词书 (*.json)")
        if filename:
            self.run_job(lambda *_: self.cache.import_file(filename))

    def run_job(self, action):
        if self.job is not None:
            return
        self.status.setText("正在读取和校验词书…")
        self.job = Job(action)
        self.job.signals.succeeded.connect(self.finish)
        self.job.signals.failed.connect(self.failed)
        self.update_selection()
        for control in (self.import_local, self.mirror, self.save_mirror):
            control.setEnabled(False)
        QThreadPool.globalInstance().start(self.job)

    @Slot(object)
    def finish(self, result):
        self.job = None
        self.selected = result
        self.accept()

    @Slot(str)
    def failed(self, error):
        self.job = None
        self.status.setText(error)
        for control in (self.import_local, self.mirror, self.save_mirror):
            control.setEnabled(True)
        self.update_selection()


class TypingInput(QLineEdit):
    def __init__(self, page):
        super().__init__(placeholderText="在这里输入英文", accessibleName="拼写输入")
        self.page = page
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setAcceptDrops(False)
        self.setInputMethodHints(Qt.InputMethodHint.ImhNoPredictiveText | Qt.InputMethodHint.ImhNoAutoUppercase)

    def event(self, event):
        if (event.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease)
                and event.key() == Qt.Key.Key_Tab and event.modifiers() == Qt.KeyboardModifier.NoModifier
                and self.page.peek_available()):
            self.page.set_peek(event.type() == QEvent.Type.KeyPress)
            return True
        if event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_V and (
                event.modifiers() == Qt.KeyboardModifier.ControlModifier):
            event.accept()
            return True
        return super().event(event)

    def focusOutEvent(self, event):
        self.page.set_peek(False)
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        modifiers = event.modifiers()
        if modifiers == Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_V:
            self.page.toggle_dictation()
        elif event.key() == Qt.Key.Key_Backspace:
            self.page.backspace()
        elif not modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier |
                              Qt.KeyboardModifier.AltModifier) and event.text().isprintable():
            self.page.type_letter(event.text())
        elif event.key() == Qt.Key.Key_Escape:
            self.clearFocus()
        else:
            event.ignore()

    def inputMethodEvent(self, event):
        if event.commitString():
            self.page.type_letter(event.commitString())
        elif event.preeditString():
            self.page.show_ime_hint()
        event.accept()


class PeekButton(QPushButton):
    def __init__(self, page):
        super().__init__("按住 Tab / 悬停偷看")
        self.page = page
        self.pressed.connect(lambda: page.set_peek(True))
        self.released.connect(lambda: page.set_peek(False))

    def enterEvent(self, event):
        self.page.set_peek(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.page.set_peek(False)
        super().leaveEvent(event)


class SpellingPanel:
    def __init__(self, page):
        self.widget, body = box("Flashcard", 18, 7)
        self.exercise, content = box("Flat", 0, 7)
        body.addWidget(self.exercise, 1)
        self.meaning = reader()
        self.meaning.setObjectName("CardMeaning")
        self.meaning.setAccessibleName("拼写释义")
        self.meaning.setMaximumHeight(72)
        content.addWidget(self.meaning)
        self.phones = label("", "Muted")
        self.phones.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addWidget(self.phones)
        self.slots = label("")
        self.slots.setTextFormat(Qt.TextFormat.RichText)
        self.slots.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.slots.setAccessibleName("字母槽位")
        content.addWidget(self.slots)
        self.peek = PeekButton(page)
        self.peek_word = label("", "Muted")
        self.peek_word.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.peek_word.hide()
        content.addWidget(self.peek_word)
        self.input = TypingInput(page)
        content.addWidget(self.input)
        self.status = label("")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addWidget(self.status)
        self.audio = button("朗读 · Ctrl+J", page.speak, "AccentSoft")
        self.collect = button("收入生词本", page.collect_word)
        self.skip = button("跳过", lambda: page.advance_typing(skip=True), "Quiet")
        content.addLayout(toolbar(self.audio, self.peek, None, self.collect, self.skip))
        self.results, summary = box("Flat", 0, 8)
        self.metrics = label("", "Heading")
        self.wrong = reader()
        self.wrong.setAccessibleName("本轮错词清单")
        self.retry = button("仅用本章错词重练", page.retry_wrong, "Primary")
        self.dictate = button("整章进入默写模式", page.dictate_chapter)
        summary.addWidget(self.metrics)
        summary.addWidget(self.wrong, 1)
        summary.addLayout(toolbar(self.retry, self.dictate))
        body.addWidget(self.results, 1)

    def render_slots(self, exercise, mask):
        colors = theme_colors()
        hidden = masked_letters(exercise.answer, mask)
        pieces = []
        for index, char in enumerate(exercise.answer):
            color = colors["mute"]
            if index < len(exercise.typed):
                char, color = exercise.typed[index], colors["success"]
            elif index == len(exercise.typed) and exercise.bad_key:
                char, color = exercise.bad_key, colors["danger"]
            elif index in hidden:
                char = "_"
            pieces.append(f'<span style="color:{color}; font-weight:600">{escape(char) if char != " " else "·"}</span>')
        self.slots.setText('<div style="font-family:Consolas; font-size:22px">' + " ".join(pieces) + "</div>")

    def render_report(self, exercise, chapter, mistakes):
        self.exercise.hide()
        self.results.show()
        metrics = exercise.metrics()
        result = score(metrics)
        accuracy = "—" if result["accuracy"] is None else f"{result['accuracy']}%"
        seconds = metrics["elapsed_ms"] // 1000
        self.metrics.setText(
            f"{'本章' if chapter else '本轮'}结算 · 拼对 {metrics['words']} 词 · 跳过 {exercise.skipped} 词\n"
            f"正确率 {accuracy} · 耗时 {seconds // 60} 分 {seconds % 60:02d} 秒 · {result['wpm']} WPM")
        self.wrong.setPlainText(("本章错词\n" if chapter else "本轮错词\n") +
                                ("\n".join(mistakes) if mistakes else "本轮没有错词。"))
        self.retry.setText("仅用本章错词重练" if chapter else "仅用本轮错词重练")
        self.retry.setEnabled(bool(mistakes))
        self.dictate.setText("整章进入默写模式" if chapter else "本组进入默写模式")
        self.dictate.setEnabled(bool(exercise.cards))


def open_settings(parent, study):
    dialog = QDialog(parent)
    dialog.setWindowTitle("拼写与发音设置")
    body = QVBoxLayout(dialog)
    body.setContentsMargins(22, 20, 22, 20)
    body.addWidget(label("拼写与发音设置", "Heading"))
    settings = {}
    for key, title in PRACTICE_OPTIONS:
        control = QCheckBox(title)
        control.setChecked(study.setting(key))
        body.addWidget(control)
        settings[key] = control
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存")
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    body.addWidget(buttons)
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted:
            study.set_settings({key: control.isChecked() for key, control in settings.items()})
            return True
    finally:
        dialog.deleteLater()
