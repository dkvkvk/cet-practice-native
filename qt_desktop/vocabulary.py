from collections import deque
import csv
from datetime import datetime
import json
import math
import re
import time

from PySide6.QtCore import QLocale, Qt
from PySide6.QtTextToSpeech import QTextToSpeech
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QHeaderView, QLineEdit, QMessageBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from prompts import build_word_prompt
from runtime import ASSETS, read_json, write_json
from ui import ChoiceBox, box, button, choose, divider, label, menu_button, progress_bar, reader, set_rows, table, toolbar


def word_contexts(*groups):
    entries = {}
    for rows in groups:
        if not isinstance(rows, list):
            continue
        for row in rows[:24]:
            if not isinstance(row, dict):
                continue
            context = {}
            for field, limit in (("paper_key", 250), ("uid", 300), ("title", 200), ("sentence", 800), ("section", 32)):
                value = row.get(field, "")
                context[field] = value.strip()[:limit] if isinstance(value, str) else ""
            if not context["sentence"] or not context["paper_key"] or not context["uid"]:
                continue
            position = row.get("audio_pos")
            if type(position) in {int, float} and math.isfinite(position) and 0 <= position <= 36000:
                context["audio_pos"] = round(position, 2)
            key = tuple(context.get(field) for field in ("uid", "sentence", "audio_pos"))
            entries.setdefault(key, context)
    return list(entries.values())[:12]


def selected_sentence(cursor):
    selected = cursor.selectedText().replace("\u2029", "\n").strip()
    start = cursor.selectionStart()
    cursor.setPosition(start)
    text = cursor.block().text()
    offset = len(text.encode("utf-16-le")[: (start - cursor.block().position()) * 2].decode("utf-16-le", errors="ignore"))
    boundaries = [0, *(match.end() for match in re.finditer(r"[.!?。！？][\"”’']?\s+", text)), len(text)]
    for left, right in zip(boundaries, boundaries[1:]):
        if left <= offset < right:
            sentence = text[left:right].strip()
            return selected, (sentence if selected in sentence else selected)
    return selected, selected


class WordBook:
    intervals = (1, 3, 7, 14, 30)

    def __init__(self, profile):
        self.path = profile / "vocabulary.json"
        raw = read_json(self.path, None)
        if raw is None:
            raw = [{"term": term, "meaning": meaning}
                   for term, meaning in (line.split("\t", 1) for line in
                   (ASSETS / "words.tsv").read_text(encoding="utf-8-sig").splitlines() if "\t" in line)]
        self.items = {}
        self.merge(raw, save=False)

    def merge(self, rows, save=True, synchronize=False):
        fresh = dict(self.items)
        def rank(word):
            return (word.get("updated_at", 0), word["due"], word["stage"], bool(word["meaning"]), word["meaning"])

        for row in rows:
            if not isinstance(row, dict):
                continue
            term = str(row.get("term", row.get("Term", ""))).strip()
            if not 0 < len(term) <= 160 or not re.search(r"[A-Za-z]", term):
                continue
            key = term.casefold()
            prior = fresh.get(key)
            if key in fresh and not synchronize:
                contexts = word_contexts(row.get("contexts"), prior.get("contexts"))
                if contexts:
                    fresh[key] = dict(prior, contexts=contexts)
                continue
            due = row.get("due", 0)
            if "DueUtc" in row:
                due = max(0, float(row["DueUtc"]) / 10000000 - 62135596800)
            entry = {"term": term, "meaning": str(row.get("meaning", row.get("Meaning", ""))).strip()[:3000],
                     "stage": min(4, max(0, int(row.get("stage", row.get("Stage", 0))))),
                     "due": min(4102444800, max(0, float(due))),
                     "updated_at": min(4102444800, max(0, float(row.get("updated_at", 0)))),
                     "reviewed_at": min(4102444800, max(0, float(row.get("reviewed_at") or 0)))}
            if key not in fresh or rank(entry) > rank(fresh[key]):
                fresh[key] = entry
            contexts = word_contexts(row.get("contexts"), (prior or {}).get("contexts"))
            if contexts:
                fresh[key] = dict(fresh[key], contexts=contexts)
            if prior:
                reviewed = max(entry["reviewed_at"], prior.get("reviewed_at", 0))
                fresh[key] = dict(fresh[key], reviewed_at=reviewed)
        added = len(fresh) - len(self.items)
        if save:
            self._commit(fresh)
        else:
            self.items = fresh
        return added

    def _commit(self, fresh):
        write_json(self.path, list(fresh.values()))
        self.items = fresh

    def edit(self, term, meaning, previous=None):
        term = term.strip()
        if not 0 < len(term) <= 160 or not re.search(r"[A-Za-z]", term):
            raise ValueError("请输入英文单词或短语。")
        key = term.casefold()
        fresh = dict(self.items)
        if previous and previous != key and key in fresh:
            raise ValueError("单词本已存在这个词，请先选择它再修改。")
        old = fresh.pop(previous, None) if previous else fresh.get(key)
        fresh[key] = dict(old or {"stage": 0, "due": 0}, term=term, meaning=meaning.strip()[:3000], updated_at=time.time())
        self._commit(fresh)
        return key

    def rate(self, key, known):
        fresh = dict(self.items)
        old = fresh[key]
        step = old["stage"]
        now = time.time()
        due = now + (self.intervals[step] * 86400 if known else 600)
        fresh[key] = dict(old, stage=min(step + 1, 4) if known else 0, due=due, updated_at=now, reviewed_at=now)
        self._commit(fresh)

    def remove(self, key):
        fresh = dict(self.items)
        fresh.pop(key, None)
        self._commit(fresh)


class VocabularyPage(QWidget):
    def __init__(self, book, open_context=None, assistant=None):
        super().__init__()
        self.book = book
        self.engine = None
        self.current = None
        self.editing = None
        self.rows = []
        self.queue = deque()
        self.total = 0
        self.finished = 0
        self.open_context = open_context
        self.assistant = assistant
        self.context_index = 0
        panel = QVBoxLayout(self)
        panel.setContentsMargins(30, 26, 30, 26)
        panel.setSpacing(12)
        panel.addWidget(label("拾词温故", "Title"))
        panel.addWidget(label("先回忆单词含义，再揭晓释义。", "Muted"))
        self.mode = ChoiceBox()
        for key, name in (("due", "到期复习"), ("all", "全部词卡"), ("new", "未掌握")):
            self.mode.addItem(name, key)
        self.mode.setAccessibleName("词卡复习范围")
        self.restart = button("开始一轮", self.start)
        self.book_toggle = button("单词本管理", lambda: self.tabs.setCurrentIndex(1 - self.tabs.currentIndex()))
        transfer = menu_button("导入 / 导出", (("导入词表", self.import_words), ("导出词表", self.export_words)))
        panel.addLayout(toolbar(self.mode, self.restart, None, self.book_toggle, transfer))
        self.tabs = QStackedWidget()
        panel.addWidget(self.tabs, 1)

        review, review_body = box("Flat", 0, 12)
        self.progress = label("", "Muted")
        self.progress.setWordWrap(False)
        self.review_progress = progress_bar()
        self.review_progress.setAccessibleName("本轮词卡进度")
        progress = toolbar(self.progress, self.review_progress)
        progress.setStretch(1, 1)
        review_body.addLayout(progress)

        center = QHBoxLayout()
        center.setSpacing(0)
        center.addStretch(1)
        drill, drill_body = box("Flat", 0, 12)
        drill.setMinimumWidth(386)
        drill.setMaximumWidth(940)
        center.addWidget(drill, 10)
        center.addStretch(1)
        flash, flash_body = box("Flashcard", 32, 10)
        flash_body.addStretch(1)
        self.word = label("", "VocabularyWord")
        self.word.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.meaning = reader()
        self.meaning.setObjectName("CardMeaning")
        self.meaning.setAccessibleName("词卡释义")
        self.meaning.setFixedHeight(88)
        options = self.meaning.document().defaultTextOption()
        options.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.meaning.document().setDefaultTextOption(options)
        flash_body.addWidget(self.word)
        self.listen = button("朗读", self.speak, "AccentSoft")
        flash_body.addLayout(toolbar(None, self.listen, None))
        flash_body.addWidget(self.meaning)
        self.reveal = button("显示释义", self.show_meaning, "Primary")
        self.reveal.setMinimumWidth(156)
        self.reveal.setMinimumHeight(40)
        flash_body.addLayout(toolbar(None, self.reveal, None))
        flash_body.addStretch(1)
        drill_body.addWidget(flash, 1)

        self.known = button("已掌握", lambda: self.rate(True), "Primary")
        self.unknown = button("还需复习", lambda: self.rate(False))
        self.skip = button("跳过", self.advance)
        for control in (self.unknown, self.skip, self.known):
            control.setMinimumHeight(40)
        ratings = toolbar(self.unknown, self.skip, self.known)
        for index in range(3):
            ratings.setStretch(index, 1)
        drill_body.addLayout(ratings)

        self.context = label("", "ContextQuote")
        self.context.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        drill_body.addWidget(self.context)
        self.source = button("查看真题来源", self.visit_context, "Quiet")
        self.next_context = button("换一条例句", self.cycle_context, "Quiet")
        self.ask = button("让 AI 讲解", self.ask_word, "AccentSoft")
        drill_body.addLayout(toolbar(self.source, self.next_context, None, self.ask))
        review_body.addLayout(center, 1)
        self.tabs.addWidget(review)

        library, library_body = box("Flat", 0, 12)
        library_body.setContentsMargins(0, 13, 0, 0)
        self.search = QLineEdit(placeholderText="搜索英文或中文释义")
        self.search.setAccessibleName("搜索单词本")
        self.search.textChanged.connect(lambda _: self.refresh())
        library_body.addWidget(self.search)
        self.list = table(["单词或短语", "中文释义", "下次复习"])
        self.list.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.list.cellDoubleClicked.connect(self.load_for_edit)
        library_body.addWidget(self.list, 1)
        library_body.addWidget(divider())
        self.edit_term = QLineEdit(placeholderText="英文单词或短语", accessibleName="英文单词或短语")
        self.edit_meaning = QLineEdit(placeholderText="中文释义", accessibleName="中文释义")
        library_body.addLayout(toolbar(self.edit_term, self.edit_meaning, button("保存", self.add_word, "Primary"),
                                       button("新建", self.clear_edit), button("删除选中", self.delete_word)))
        self.tabs.addWidget(library)
        self.tabs.currentChanged.connect(self.switch_view)
        self.start()

    def switch_view(self, index):
        reviewing = index == 0
        self.mode.setVisible(reviewing)
        self.restart.setVisible(reviewing)
        self.book_toggle.setText("单词本管理" if reviewing else "返回词卡")
        self.refresh()

    def refresh(self):
        text = self.search.text().strip().casefold()
        self.rows = sorted((key for key, word in self.book.items.items() if not text
                            or text in key or text in word["meaning"].casefold()))
        set_rows(self.list, [(self.book.items[key]["term"], self.book.items[key]["meaning"] or "待补释义",
                              datetime.fromtimestamp(self.book.items[key]["due"]).strftime("%m/%d %H:%M")
                              if self.book.items[key]["due"] > time.time() else "可以复习")
                             for key in self.rows])

    def start(self, limit=None):
        if limit is not None:
            self.mode.setCurrentIndex(self.mode.findData("due"))
            self.tabs.setCurrentIndex(0)
        mode = self.mode.currentData()
        now = time.time()
        available = [key for key, word in sorted(self.book.items.items(), key=lambda item: item[1]["due"])
                     if mode == "all" or (mode == "due" and word["due"] <= now) or (mode == "new" and word["stage"] == 0)]
        self.queue = deque(available[:limit])
        self.total, self.finished, self.current = len(self.queue), 0, None
        self.advance()

    def advance(self):
        if self.current:
            self.finished += 1
        self.current = None
        while self.queue and self.current is None:
            candidate = self.queue.popleft()
            if candidate in self.book.items:
                self.current = candidate
        self.progress.setText(f"本轮 {self.finished} / {self.total} · 共 {len(self.book.items)} 词")
        self.review_progress.setRange(0, max(1, self.total))
        self.review_progress.setValue(self.finished)
        self.word.setText(self.book.items[self.current]["term"] if self.current else "本轮结束" if self.total else "当前没有待复习词卡")
        self.meaning.setPlainText("先回忆中文意思，再揭晓词卡。" if self.current else "可切换复习范围，也可以导入自己的单词表。")
        for control in (self.reveal, self.listen, self.skip):
            control.setEnabled(self.current is not None)
        self.known.setEnabled(False)
        self.unknown.setEnabled(False)
        self.reveal.show()
        self.context_index = 0
        self.refresh_context()

    def refresh_context(self):
        contexts = self.book.items.get(self.current, {}).get("contexts", [])
        chosen = contexts[self.context_index % len(contexts)] if contexts else None
        self.context.setVisible(chosen is not None)
        self.source.setVisible(bool(chosen and self.open_context))
        self.next_context.setVisible(len(contexts) > 1)
        self.ask.setVisible(bool(self.current and self.assistant))
        if chosen:
            self.context.setText(f"{chosen['sentence']}\n{chosen['title']}")
        return chosen

    def visit_context(self):
        chosen = self.refresh_context()
        if chosen and self.open_context:
            self.attempt(lambda: self.open_context(chosen))

    def cycle_context(self):
        self.context_index += 1
        self.refresh_context()

    def ask_word(self):
        if not self.current or not self.assistant:
            return
        card = self.book.items[self.current]
        source = self.refresh_context()
        draft = build_word_prompt(
            card["term"],
            meaning=card.get("meaning") or "",
            sentence=(source or {}).get("sentence") or "",
            source_title=(source or {}).get("title") or "",
        )
        self.assistant(draft, task="vocabulary")

    def show_meaning(self):
        if self.current in self.book.items:
            focus_next = self.reveal.hasFocus()
            self.meaning.setPlainText(self.book.items[self.current]["meaning"] or "待补释义。")
            self.known.setEnabled(True)
            self.unknown.setEnabled(True)
            self.reveal.hide()
            if focus_next:
                self.known.setFocus()

    def rate(self, known):
        if self.current in self.book.items and self.attempt(lambda: self.book.rate(self.current, known)):
            self.advance()

    def speak(self):
        if self.current not in self.book.items:
            return
        if not self.engine:
            self.engine = QTextToSpeech(self)
            locales = [lang for lang in self.engine.availableLocales() if lang.language() == QLocale.Language.English]
            if not locales:
                QMessageBox.information(self, "朗读", "请在 Windows 语言设置中安装英文语音。")
                return
            self.engine.setLocale(locales[0])
        self.engine.stop()
        self.engine.say(self.book.items[self.current]["term"])

    def load_for_edit(self, row, _):
        if row < 0:
            return
        self.editing = self.rows[row]
        values = self.book.items[self.editing]
        self.edit_term.setText(values["term"])
        self.edit_meaning.setText(values["meaning"])

    def clear_edit(self):
        self.editing = None
        self.edit_term.clear()
        self.edit_meaning.clear()

    def add_word(self):
        if self.attempt(lambda: self.book.edit(self.edit_term.text(), self.edit_meaning.text(), self.editing)):
            self.refresh()
            self.clear_edit()

    def add_selected_text(self, text):
        return self.book.merge([{"term": text}])

    def delete_word(self):
        index = self.list.currentRow()
        if index >= 0:
            key = self.rows[index]
            if choose(self, f"删除词卡「{self.book.items[key]['term']}」？", "我的单词本"):
                if self.attempt(lambda: self.book.remove(key)):
                    if self.current == key:
                        self.advance()
                    self.refresh()
                    self.clear_edit()

    def import_words(self):
        from pathlib import Path
        filename, _ = QFileDialog.getOpenFileName(self, "导入 UTF-8 词表", "", "词表 (*.txt *.tsv *.csv *.json)")
        if not filename:
            return

        def load():
            path = Path(filename)
            text = path.read_text(encoding="utf-8-sig")
            if path.suffix.lower() == ".json":
                rows = json.loads(text)
                if isinstance(rows, dict):
                    rows = rows.get("vocabulary", [])
            else:
                delimiter = "," if path.suffix.lower() == ".csv" else "\t"
                rows = [{"term": r[0], "meaning": r[1] if len(r) > 1 else ""}
                        for r in csv.reader(text.splitlines(), delimiter=delimiter) if r]
            count = self.book.merge(rows)
            self.refresh()
            QMessageBox.information(self, "导入词表", f"新增 {count} 个词，已有词卡的复习进度保留。")

        self.attempt(load)

    def export_words(self):
        filename, _ = QFileDialog.getSaveFileName(self, "导出词表", "单词本.tsv", "TSV (*.tsv)")
        if not filename:
            return

        def export():
            with open(filename, "w", encoding="utf-8-sig", newline="") as file:
                csv.writer(file, delimiter="\t").writerows((row["term"], row["meaning"]) for row in self.book.items.values())

        self.attempt(export)

    def attempt(self, work):
        try:
            work()
            return True
        except Exception as error:
            QMessageBox.warning(self, "单词本", str(error))
            return False
