"""Native inputs, dialogs and feedback for the vocabulary page."""
from html import escape

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, QThreadPool, Qt, Slot
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView, QLineEdit,
                               QPushButton, QSpinBox, QVBoxLayout)

from ui import ChoiceBox, Job, box, button, label, menu_button, reader, set_rows, table, theme_colors, toolbar
from vocab_dicts import catalog, parse_mirror
from vocab_practice import cloze_parts, masked_letters, score
from vocab_study import error_word_order

PRACTICE_OPTIONS = (
    ("auto_read", "自动朗读下一词"), ("repeat_audio", "循环朗读"),
    ("key_sound", "打字按键音效"), ("error_sound", "错误提示音"),
    ("peek", "按住 Tab 或悬停偷看"), ("ignore_case", "忽略大小写"),
    ("shuffle", "章内乱序"), ("dictation_show_phonetics", "全隐藏默写时显示美英音标"),
    ("dictation_cloze", "默写时显示真题挖空例句"),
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

    def remember_mirror(self, *, opening=False):
        try:
            directory, single = parse_mirror(self.mirror.text())
            if single:
                if opening:
                    self.mirror.setText(self.study.mirror)
                else:
                    self.status.setText("单文件地址只用于下一次打开所选词书。")
                return single
            if directory != self.study.mirror:
                self.study.commit(self.study.data, mirror=directory)
            self.status.setText("目录镜像已保存。可重新下载已缓存的词书。")
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return None
        return directory

    def load_book(self, replace=False):
        index = self.list.currentRow()
        if self.job is not None or index < 0:
            return
        info = self.books[index]
        mirror = self.remember_mirror(opening=True) if info.get("url") else ""
        if mirror is not None:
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
        self._placeholder = "在这里输入英文"
        super().__init__(placeholderText=self._placeholder, accessibleName="拼写输入")
        self.page = page
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumWidth(240)
        self.setMaximumWidth(360)
        self.setMinimumHeight(38)
        font = QFont("Consolas", 12)
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
        self.setFont(font)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setAcceptDrops(False)
        self.setInputMethodHints(Qt.InputMethodHint.ImhNoPredictiveText | Qt.InputMethodHint.ImhNoAutoUppercase)

    def sync_text(self, value):
        if self.text() != value:
            with QSignalBlocker(self):
                self.setText(value)
        self.setCursorPosition(len(value))

    def event(self, event):
        if (event.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease)
                and event.key() == Qt.Key.Key_Tab and event.modifiers() == Qt.KeyboardModifier.NoModifier
                and self.page.peek_available()):
            if not event.isAutoRepeat():
                self.page.set_peek(event.type() == QEvent.Type.KeyPress)
            return True
        if event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_V and (
                event.modifiers() == Qt.KeyboardModifier.ControlModifier):
            event.accept()
            return True
        return super().event(event)

    def focusInEvent(self, event):
        self.setPlaceholderText("")
        super().focusInEvent(event)
        self.setCursorPosition(len(self.text()))

    def focusOutEvent(self, event):
        self.setPlaceholderText(self._placeholder)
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
        elif event.preeditString() and not event.preeditString().isascii():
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


class WordListDialog(QDialog):
    def __init__(self, exercise, *, dictation=False, speak=None, parent=None):
        super().__init__(parent)
        self.exercise = exercise
        self.speak = speak
        self.chosen_index = None
        self.setWindowTitle(f"本轮词表（{len(exercise.cards)} 词）")
        self.resize(640, 500)
        body = QVBoxLayout(self)
        body.setContentsMargins(22, 20, 22, 20)
        body.addWidget(label(f"本轮词表（{len(exercise.cards)} 词）", "Heading"))
        if dictation:
            body.addWidget(label("未拼完的词条已隐藏英文。", "Muted"))
        self.list = table(["#", "单词", "中文释义", "状态"])
        self.list.setAccessibleName("本轮词表")
        self.list.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        rows = []
        for idx, (row, _) in enumerate(exercise.cards):
            done = idx in exercise.completed
            wrong = sum(exercise.mistakes.get(idx, {}).values())
            masked = dictation and not done
            status = []
            if idx == exercise.index:
                status.append("当前")
            elif done:
                status.append("已拼")
            if wrong:
                status.append(f"错 {wrong} 次")
            rows.append((
                str(idx + 1),
                "••••••" if masked else row["term"],
                row.get("meaning") or "暂无释义",
                " · ".join(status) or "待练",
            ))
        set_rows(self.list, rows)
        if exercise.cards and exercise.index < len(exercise.cards):
            self.list.selectRow(exercise.index)
        self.list.cellDoubleClicked.connect(lambda row, *_: self.choose(row))
        body.addWidget(self.list, 1)
        speak_btn = button("朗读选中", self.speak_selected, "AccentSoft")
        jump_btn = button("跳到此词", lambda: self.choose(self.list.currentRow()), "Primary")
        close_btn = button("关闭", self.reject, "Quiet")
        body.addLayout(toolbar(speak_btn, None, close_btn, jump_btn))

    def speak_selected(self):
        row = self.list.currentRow()
        if self.speak and 0 <= row < len(self.exercise.cards):
            self.speak(self.exercise.cards[row][0]["term"])

    def choose(self, row):
        if 0 <= row < len(self.exercise.cards):
            self.chosen_index = row
            self.accept()


class SimilarityPanel:
    def __init__(self, page):
        self.page = page
        self.widget, layout = box("Flat", 0, 4)
        self.words = ChoiceBox()
        self.words.setAccessibleName("形近易混")
        self.words.currentIndexChanged.connect(self.compare)
        self.ask = button("AI 辨析这组词", self.ask_group, "Quiet")
        layout.addLayout(toolbar(label("形近易混", "RowTitle"), self.words, None, self.ask))
        self.detail = label("", "Muted")
        layout.addWidget(self.detail)
        self.card, self.matches = None, []
        self.widget.hide()

    def update(self, card):
        if card is self.card:
            return
        self.card = card
        self.matches = self.page.similar_matches(card) if card else []
        with QSignalBlocker(self.words):
            self.words.clear()
            self.words.addItem("查看释义对比")
            for row in self.matches:
                self.words.addItem(row["term"] + (" · " + row["meaning"][:22] if row.get("meaning") else ""))
        self.detail.hide()
        self.ask.setVisible(bool(self.page.assistant))
        self.widget.setVisible(bool(self.matches))

    def compare(self, index):
        self.detail.setVisible(index > 0)
        if index > 0:
            self.detail.setText("\n".join(f"{row['term']} · {row.get('meaning') or '暂无释义'}"
                                          for row in (self.card, self.matches[index - 1])))

    def ask_group(self):
        if self.card and self.matches:
            self.page.ask_similar(self.card, self.matches, self.widget.window())


class ErrorBookDialog(QDialog):
    def __init__(self, rows, *, set_cleared, speak=None, export=None, ask=None, similarity=None, parent=None):
        super().__init__(parent)
        self.similarity = similarity
        self.rows = rows
        self.speak = speak
        self.set_cleared = set_cleared
        self.ask = ask
        self.practice_rows = []
        self.setWindowTitle("错词集中营")
        self.resize(680, 520)
        body = QVBoxLayout(self)
        body.setContentsMargins(22, 20, 22, 20)
        self.heading = label("", "Heading")
        body.addWidget(self.heading)
        body.addWidget(label("专练中连续两遍无错按即可攻克。", "Muted"))
        self.list = table(["单词", "中文释义", "错次", "常见错按", "状态"])
        self.list.setAccessibleName("错词集中营列表")
        self.list.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        body.addWidget(self.list, 1)
        if similarity:
            body.addWidget(similarity.widget)
        self.speak_btn = button("朗读选中", self.speak_selected, "AccentSoft")
        self.ask_btn = button("AI 辨析", self.ask_selected, "Quiet") if ask else None
        self.clear_btn = button("移出", self.toggle_selected, "Quiet")
        self.practice_btn = button("开始专练错词", self.begin_practice, "Primary")
        export_control = menu_button("导出词汇", (("Anki TSV", lambda: export("tsv", self.rows)),
            ("Markdown 速记单", lambda: export("md", self.rows)))) if export else None
        body.addLayout(toolbar(self.speak_btn, self.clear_btn, *(item for item in (self.ask_btn, export_control) if item is not None),
                               None, button("关闭", self.reject, "Quiet"), self.practice_btn))
        self.list.currentCellChanged.connect(lambda *_: self.update_selection())
        self.render_rows()

    def render_rows(self, selected=None):
        self.rows.sort(key=error_word_order)
        active = sum(not row["cleared"] for row in self.rows)
        self.heading.setText(f"错词集中营（{active} 待攻克）")
        self.practice_btn.setEnabled(bool(active))
        table_rows = []
        for row in self.rows:
            pairs = "，".join(
                f"{p[0].replace(' ', '空格')}→{p[2].replace(' ', '空格')}×{hits}"
                for p, hits in list(row.get("letter_mistakes", {}).items())[:4]
            )
            table_rows.append((
                row["term"],
                row.get("meaning") or "暂无释义",
                str(row.get("wrong_count", 0)),
                pairs or "—",
                "已攻克" if row["cleared"] else "待攻克",
            ))
        set_rows(self.list, table_rows)
        if self.rows:
            index = next((idx for idx, row in enumerate(self.rows) if row["term"] == selected), 0)
            self.list.setCurrentCell(index, 0)
        self.update_selection()

    def update_selection(self):
        index = self.list.currentRow()
        row = self.rows[index] if 0 <= index < len(self.rows) else None
        if self.similarity:
            self.similarity.update(row)
        self.speak_btn.setEnabled(row is not None)
        if self.ask_btn:
            self.ask_btn.setEnabled(row is not None)
        self.clear_btn.setEnabled(row is not None)
        self.clear_btn.setText("恢复" if row and row["cleared"] else "移出")

    def toggle_selected(self):
        index = self.list.currentRow()
        if 0 <= index < len(self.rows):
            row = self.rows[index]
            value = not row["cleared"]
            if self.set_cleared(row["term"], value):
                row["cleared"] = value
                self.render_rows(row["term"])

    def speak_selected(self):
        row = self.list.currentRow()
        if self.speak and 0 <= row < len(self.rows):
            self.speak(self.rows[row]["term"])

    def ask_selected(self):
        row = self.list.currentRow()
        if self.ask and 0 <= row < len(self.rows):
            self.ask(self.rows[row], self)

    def begin_practice(self):
        self.practice_rows = [row for row in self.rows if not row["cleared"]]
        if self.practice_rows:
            self.accept()


class SpellingPanel:
    def __init__(self, page):
        self.widget, body = box("Flashcard", 22, 10)
        self.exercise, content = box("Flat", 0, 10)
        body.addWidget(self.exercise, 1)
        self.prev_btn = button("", page.jump_prev, "Quiet")
        self.next_btn = button("", page.jump_next, "Quiet")
        self.prev_btn.hide()
        self.next_btn.hide()
        content.addLayout(toolbar(self.prev_btn, None, self.next_btn))
        content.addStretch(1)
        self.meaning = reader()
        self.meaning.setObjectName("CardMeaning")
        self.meaning.setAccessibleName("拼写释义")
        self.meaning.setMaximumHeight(76)
        options = self.meaning.document().defaultTextOption()
        options.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.meaning.document().setDefaultTextOption(options)
        content.addWidget(self.meaning)
        self.phones = label("", "Muted")
        self.phones.setAlignment(Qt.AlignmentFlag.AlignCenter)
        phone_size = self.phones.sizePolicy()
        phone_size.setRetainSizeWhenHidden(True)
        self.phones.setSizePolicy(phone_size)
        content.addWidget(self.phones)
        self.slots = label("")
        self.slots.setTextFormat(Qt.TextFormat.RichText)
        self.slots.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.slots.setMinimumHeight(48)
        self.slots.setAccessibleName("字母槽位")
        content.addWidget(self.slots)
        self.peek = PeekButton(page)
        self.input = TypingInput(page)
        input_row = QHBoxLayout()
        input_row.setContentsMargins(0, 4, 0, 2)
        input_row.addStretch(1)
        input_row.addWidget(self.input, 4)
        input_row.addStretch(1)
        content.addLayout(input_row)
        self.cloze = label("", "ContextQuote")
        self.cloze.setTextFormat(Qt.TextFormat.RichText)
        self.cloze.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.cloze.setFixedHeight(75)
        self.cloze.setAccessibleName("真题挖空例句")
        self.cloze_key = None
        self.cloze_spans = []
        self.cloze_appearance = None
        content.addWidget(self.cloze)
        self.status = label("", "Muted")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setMinimumHeight(22)
        content.addWidget(self.status)
        content.addStretch(1)
        self.audio = button("朗读 · Ctrl+J", page.speak, "AccentSoft")
        self.wordlist = button("本轮词表", page.open_wordlist, "Quiet")
        self.collect = button("收入生词本", page.collect_word)
        self.skip = button("跳过", lambda: page.advance_typing(skip=True), "Quiet")
        content.addLayout(toolbar(self.audio, self.peek, self.wordlist, None, self.collect, self.skip))
        self.speed_bar = label("", "Muted")
        self.speed_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        speed_font = QFont("Consolas", 9)
        speed_font.setStyleHint(QFont.StyleHint.Monospace)
        self.speed_bar.setFont(speed_font)
        content.addWidget(self.speed_bar)
        self.similarity = SimilarityPanel(page)
        content.addWidget(self.similarity.widget)
        self.results, summary = box("Flat", 0, 8)
        self.metrics = label("", "Heading")
        self.wrong = reader()
        self.wrong.setAccessibleName("本轮错词清单")
        self.retry = button("仅用本章错词重练", page.retry_wrong, "Primary")
        self.dictate = button("整章进入默写模式", page.dictate_chapter)
        self.continue_round = button("继续下一轮", page.continue_round, "Quiet")
        summary.addWidget(self.metrics)
        summary.addWidget(self.wrong, 1)
        summary.addLayout(toolbar(self.retry, self.dictate, self.continue_round))
        body.addWidget(self.results, 1)

    def render_cloze(self, contexts, term, revealed):
        key = (tuple(context["sentence"] for context in contexts), term)
        if key != self.cloze_key:
            self.cloze_key = key
            self.cloze_appearance = None
            candidates = [cloze_parts(" ".join(sentence.split()), term) for sentence in key[0]]
            self.cloze_spans = next((parts for parts in candidates if len(parts) > 1), candidates[0] if candidates else [])
            if len(self.cloze_spans) > 1 and len(self.cloze_spans[0]) > 42:
                tail = self.cloze_spans[0][-42:]
                self.cloze_spans[0] = "… " + tail[tail.find(" ") + 1:]
        self.cloze.setVisible(bool(self.cloze_spans))
        self.reveal_cloze(revealed)

    def reveal_cloze(self, revealed):
        if not self.cloze_spans:
            return
        accent = theme_colors()["accent"]
        appearance = (revealed, accent)
        if appearance == self.cloze_appearance:
            return
        self.cloze_appearance = appearance
        parts = []
        for index, text in enumerate(self.cloze_spans):
            if index % 2:
                if revealed:
                    text = f'<span style="color:{accent}; font-weight:700">{escape(text)}</span>'
                else:
                    text = "________"
            else:
                text = escape(text)
            parts.append(text)
        self.cloze.setText("".join(parts))

    def render_slots(self, exercise, mask, *, peek=False):
        colors = theme_colors()
        hidden = masked_letters(exercise.answer, mask)
        pieces = []
        for index, char in enumerate(exercise.answer):
            style = f"color:{colors['mute']}; font-weight:600"
            if index < len(exercise.typed):
                char = exercise.typed[index]
                style = f"color:{colors['success']}; font-weight:700"
            elif index == len(exercise.typed) and exercise.bad_key:
                char = exercise.bad_key
                style = f"color:{colors['danger']}; background-color:{colors['danger_bg']}; font-weight:700"
            elif index in hidden:
                if peek:
                    style = f"color:{colors['accent']}; font-weight:600"
                else:
                    char = "_"
            pieces.append(f'<span style="{style}">{escape(char) if char != " " else "·"}</span>')
        self.slots.setText(
            '<div style="font-family:\'IBM Plex Mono\', Consolas, monospace; font-size:28px; letter-spacing:2px">'
            + " ".join(pieces) + "</div>"
        )

    def render_report(self, exercise, chapter, mistakes, has_next_chapter):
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
        self.retry.setText("重练本轮错词")
        self.retry.setVisible(bool(exercise.wrong_words))
        self.dictate.setText("整章进入默写模式" if chapter else "本组进入默写模式")
        self.dictate.setEnabled(bool(exercise.cards))
        self.continue_round.setText("继续下一章" if chapter and has_next_chapter else "继续下一轮")
        self.continue_round.setVisible(bool(exercise.cards))
        self.continue_round.setObjectName("Quiet" if exercise.wrong_words else "Primary")
        self.continue_round.style().unpolish(self.continue_round)
        self.continue_round.style().polish(self.continue_round)


def open_settings(parent, study):
    dialog = QDialog(parent)
    dialog.setWindowTitle("练习设置")
    body = QVBoxLayout(dialog)
    body.setContentsMargins(22, 20, 22, 20)
    body.addWidget(label("练习设置", "Heading"))
    settings = {}
    for key, title in PRACTICE_OPTIONS:
        control = QCheckBox(title)
        control.setChecked(study.setting(key))
        body.addWidget(control)
        settings[key] = control
    style = ChoiceBox()
    style.addItem("清脆机械", "mechanical")
    style.addItem("柔和木质", "soft")
    style.setAccessibleName("按键音色")
    style.setCurrentIndex(style.findData(study.setting("key_sound_style")))
    volume = QSpinBox()
    volume.setAccessibleName("按键音量")
    volume.setRange(0, 100)
    volume.setSuffix("%")
    volume.setValue(study.setting("key_sound_volume"))
    body.addLayout(toolbar(label("按键音色"), style, label("按键音量"), volume))
    goal = QSpinBox()
    goal.setAccessibleName("每日词汇目标")
    goal.setRange(5, 200)
    goal.setValue(study.setting("daily_goal"))
    goal.setSuffix(" 词")
    body.addLayout(toolbar(label("每日词汇目标"), goal, None))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存")
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    body.addWidget(buttons)
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted:
            study.set_settings({**{key: control.isChecked() for key, control in settings.items()},
                                "key_sound_style": style.currentData(), "key_sound_volume": volume.value(),
                                "daily_goal": goal.value()})
            return True
    finally:
        dialog.deleteLater()


class QuickReviewPanel(QObject):
    """A button-based card with number-key grading and an optional audio-only front."""
    def __init__(self, page):
        from PySide6.QtGui import QKeySequence, QShortcut
        super().__init__(page)
        self.page = page
        self.widget, layout = box("Flashcard", 22, 10)
        self.listen_only = QCheckBox("纯听音选义")
        self.listen_only.toggled.connect(lambda _: self.refresh_audio())
        layout.addWidget(self.listen_only)
        self.term = label("", "VocabularyWord")
        layout.addWidget(self.term)
        self.phones = label("", "Muted")
        layout.addWidget(self.phones)
        for control in (self.widget, self.term, self.phones):
            control.installEventFilter(self)
        self.flip = button("翻看释义", self.flip_card, "Primary")
        self.speak = button("朗读", self.page.speak)
        layout.addLayout(toolbar(self.flip, self.speak, None))
        self.meaning = label("")
        layout.addWidget(self.meaning)
        self.context = label("", "ContextQuote")
        layout.addWidget(self.context)
        self.options = []
        for index in range(4):
            option = button("", lambda idx=index: page.grade_quick(idx))
            option.setMinimumHeight(42)
            layout.addWidget(option)
            self.options.append(option)
        self.feedback = label("", "Muted")
        layout.addWidget(self.feedback)
        self.similarity = SimilarityPanel(page)
        layout.addWidget(self.similarity.widget)
        self.primary = button("继续下一轮", page.continue_quick, "Primary")
        layout.addWidget(self.primary)
        for key, callback in [("Space", self.flip_card), *((str(i + 1), lambda idx=i: page.grade_quick(idx)) for i in range(4))]:
            shortcut = QShortcut(QKeySequence(key), self.widget)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(callback)
            if key == "Space":
                self.flip_key = shortcut

    def eventFilter(self, watched, event):
        if (self.page.practice_mode == "quick-flash" and event.type() == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton and self.page.active_card()):
            self.flip_card()
            return True
        return super().eventFilter(watched, event)

    def flip_card(self):
        if self.page.practice_mode == "quick-flash" and self.page.active_card():
            self.page.quick_revealed = not self.page.quick_revealed
            self.refresh()

    def refresh_audio(self):
        self.refresh()
        if self.listen_only.isChecked() and self.page.active_card():
            self.page.speak()

    def refresh(self, focus=False):
        page = self.page
        card = page.active_card()
        choosing = page.practice_mode == "meaning"
        hidden = choosing and self.listen_only.isChecked()
        self.listen_only.setVisible(choosing)
        self.flip_key.setEnabled(not choosing)
        self.term.setText(("听发音，选择词义" if hidden else card["term"]) if card else
                          "本轮速刷已完成" if page.quick_rows else "当前没有可用的词卡")
        self.phones.setText(phonetics(card) if card and not hidden else "")
        self.phones.setVisible(bool(card and not hidden))
        self.flip.setVisible(bool(card and not choosing))
        self.flip.setText("收起释义" if page.quick_revealed else "翻看释义")
        self.speak.setVisible(bool(card))
        show_back = bool(card and not choosing and page.quick_revealed)
        self.meaning.setVisible(show_back)
        self.meaning.setText((card.get("meaning") or "暂无释义") if show_back else "")
        context = next(iter(page.card_contexts(card)), {}) if show_back else {}
        self.context.setText(context.get("sentence", ""))
        self.context.setVisible(bool(context.get("sentence")))
        choices = page.quick_choices if choosing else ("认识", "模糊", "忘记") if show_back else ()
        for index, control in enumerate(self.options):
            shown = bool(card and index < len(choices))
            control.setVisible(shown)
            if shown:
                control.setText(f"{index + 1}  {choices[index]}")
        completed = bool(not card and page.quick_rows)
        self.primary.setVisible(completed)
        next_chapter = page.chapter_source and page.next_chapter.isEnabled()
        self.primary.setText("重练本轮错词" if page.quick_wrong else "继续下一章" if next_chapter else "继续下一轮")
        if focus and completed:
            self.primary.setFocus()
        if focus and card:
            target = self.options[0] if choosing and choices else self.flip
            target.setFocus()
