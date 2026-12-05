from collections import Counter, deque
from collections.abc import Iterable
import csv
from datetime import datetime
import math
import random
import re
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
                               QHBoxLayout, QHeaderView, QInputDialog, QLineEdit, QMessageBox, QPlainTextEdit, QSpinBox,
                               QStackedWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget)

from prompts import build_word_prompt
from runtime import ASSETS, read_json, write_json
from study_tools import word_export
from ui import ChoiceBox, box, button, choose, divider, label, menu_button, progress_bar, reader, set_rows, table, toolbar
from vocab_audio import KeySoundPlayer, Pronunciation
from vocab_dicts import (CHAPTER_SIZE, MAX_DICT_BYTES, WORD_FIELDS, DictionaryCache, catalog, chapter_count,
                         chapter_words, delimited_words, dictionary_words, normalize_tags, normalize_word, read_dictionary_bytes, similar_words, tag_rank, tags_from_input, tags_to_input, word_key)
from vocab_practice import CORRECT_DELAY, MASKS, SRS_INTERVALS, SRS_RESET_ERRORS, WRONG_DELAY, SpellingRound, meaning_choices, quick_schedule, score
from vocab_study import PERSONAL_BOOK, VocabStudy, card_mistakes, error_words, merge_card_mistakes, project_word
from vocab_widgets import ErrorBookDialog, QuickReviewPanel, SimilarityPanel, SpellingPanel, VocabularyDirectory, WordListDialog, open_settings, phonetics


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
    intervals = SRS_INTERVALS

    def __init__(self, profile):
        self.path = profile / "vocabulary.json"
        self.study = VocabStudy(profile)
        starter = delimited_words((ASSETS / "words.tsv").read_text(encoding="utf-8-sig"))
        raw = read_json(self.path, None)
        self.items = {}
        self.merge(starter if raw is None else raw, save=False)
        if raw is not None:
            for row in starter:
                card = self.items.get(row["term"].casefold())
                if card is not None:
                    for field in ("usphone", "ukphone"):
                        if not card.get(field) and row.get(field):
                            card[field] = row[field]

    def merge(self, rows, save=True, synchronize=False):
        fresh = dict(self.items)

        def rank(word):
            return (word.get("updated_at", 0), word["due"], word["stage"], bool(word["meaning"]), word["meaning"])

        def number(raw):
            try:
                value = float(raw)
            except (TypeError, OverflowError, ValueError):
                return 0
            return value if math.isfinite(value) else 0

        if isinstance(rows, dict):
            rows = rows.get("vocabulary", [])
        for row in rows if isinstance(rows, Iterable) else ():
            if (entry := normalize_word(row)) is None:
                continue
            key = entry["term"].casefold()
            prior = fresh.get(key, {})
            due = row.get("due", 0)
            if "DueUtc" in row:
                due = number(row["DueUtc"]) / 10000000 - 62135596800
            entry.setdefault("tags", [])
            entry.update(stage=min(4, max(0, int(number(row.get("stage", row.get("Stage", 0)))))),
                         due=min(4102444800, max(0, number(due))),
                         updated_at=min(4102444800, max(0, number(row.get("updated_at")))),
                         reviewed_at=min(4102444800, max(0, number(row.get("reviewed_at")))))
            entry.update(card_mistakes(row))
            new_wins = not prior or (synchronize and rank(entry) > rank(prior))
            winning, other = (entry, prior) if new_wins else (prior, entry)
            merged = dict(winning, **merge_card_mistakes(prior, entry))
            if synchronize and ("tags" in prior or "tags" in entry):
                tagged = max((prior, entry), key=lambda word: (word.get("updated_at", 0), tag_rank(word.get("tags"))))
                merged["tags"] = normalize_tags(tagged.get("tags"))
            for field in ("usphone", "ukphone", "book_id", *(() if synchronize else ("meaning",))):
                if not merged.get(field) and other.get(field):
                    merged[field] = other[field]
            contexts = (word_contexts(prior.get("contexts"), row.get("contexts")) if synchronize and not new_wins
                        else word_contexts(row.get("contexts"), prior.get("contexts")))
            if contexts:
                merged["contexts"] = contexts
            if synchronize:
                merged["reviewed_at"] = max(entry["reviewed_at"], prior.get("reviewed_at", 0))
            fresh[key] = merged
        added = len(fresh) - len(self.items)
        if save:
            self._commit(fresh)
        else:
            self.items = fresh
        return added

    def _commit(self, fresh):
        write_json(self.path, list(fresh.values()))
        self.items = fresh

    def edit(self, term, meaning, previous=None, *, tags=None):
        row = normalize_word({"term": term, "meaning": meaning})
        if row is None:
            raise ValueError("请输入英文单词或短语。")
        key = row["term"].casefold()
        fresh = dict(self.items)
        if previous and previous != key and key in fresh:
            raise ValueError("单词本已存在这个词，请先选择它再修改。")
        old = fresh.pop(previous, None) if previous else fresh.get(key)
        if tags is not None:
            row["tags"] = normalize_tags(tags, strict=True)
        fresh[key] = dict(old or {"stage": 0, "due": 0, "tags": []}, **row, updated_at=max(time.time(), (old or {}).get("updated_at", 0) + .001))
        self._commit(fresh)
        return key

    def rate(self, key, known):
        fresh = dict(self.items)
        old = fresh[key]
        step = old["stage"]
        now = time.time()
        due = now + (self.intervals[step] * 86400 if known else 600)
        fresh[key] = project_word(self.study.data, dict(old, stage=min(step + 1, 4) if known else 0,
                                                       due=due, updated_at=now, reviewed_at=now))
        self._commit(fresh)

    def rate_quick(self, key, grade):
        now = time.time()
        row = dict(self.items[key], **quick_schedule(self.items[key], grade, now), updated_at=now, reviewed_at=now)
        self._commit({**self.items, key: project_word(self.study.data, row)})

    def spelling_result(self, key, outcome, errors):
        if key not in self.items:
            return
        if (outcome == "correct" and errors < SRS_RESET_ERRORS) or (outcome == "wrong" and errors == SRS_RESET_ERRORS):
            self.rate(key, outcome == "correct")
        elif outcome == "wrong":
            self._commit(dict(self.items, **{key: project_word(self.study.data, self.items[key])}))

    def batch_tag(self, keys, tags):
        fresh = dict(self.items)
        for key in keys:
            row = fresh.get(key)
            if row is None:
                continue
            combined = normalize_tags([*row.get("tags", []), *tags], strict=True)
            if combined != row.get("tags", []):
                fresh[key] = {**row, "tags": combined, "updated_at": max(time.time(), row["updated_at"] + .001)}
        self._commit(fresh)

    def remove_many(self, keys):
        keys = set(keys)
        self._commit({key: row for key, row in self.items.items() if key not in keys})

    def remove(self, key):
        self.remove_many([key])


class VocabularyPage(QWidget):
    LIBRARY_PAGE_SIZE = 50
    def __init__(self, book, open_context=None, assistant=None):
        super().__init__()
        self.book = book
        self.study = book.study
        self.cache = DictionaryCache(book.path.parent)
        self.similar_cache = {}
        self.chapter_source = None
        self.dictionary = []
        self.chapter = 1
        self.practice_mode = "flash"
        self.quick_rows = []
        self.quick_index = 0
        self.quick_revealed = False
        self.quick_choices = []
        self.quick_wrong = []
        self.round = None
        self.full_round = []
        self.peeking = False
        self.feedback = ""
        self.active_window = None
        self.audio = Pronunciation(book.path.parent, self)
        self.audio.status.connect(self.audio_message)
        self.sfx = KeySoundPlayer(book.path.parent, self)
        self.round_timer = QTimer(self, singleShot=True)
        self.round_timer.timeout.connect(self.after_letter)
        self.speed_timer = QTimer(self)
        self.speed_timer.setInterval(1000)
        self.speed_timer.timeout.connect(self.update_speed_bar)
        self.current = None
        self.editing = None
        self.rows = []
        self.library_matches = []
        self.library_page = 0
        self.selected_words = set()
        self.practice_tag = ""
        self.queue = deque()
        self.total = 0
        self.finished = 0
        self.open_context = open_context
        self.assistant = assistant
        self.context_index = 0
        panel = QVBoxLayout(self)
        panel.setContentsMargins(30, 26, 30, 26)
        panel.setSpacing(12)
        self.zen_button = button("沉浸书斋", style="Quiet")
        self.zen_focus = button("番茄专注钟", style="Quiet")
        self.zen_ambient = button("专注白噪音", style="Quiet")
        self.zen_focus.hide()
        self.zen_ambient.hide()
        panel.addLayout(toolbar(label("拾词温故", "Title"), None, self.zen_focus, self.zen_ambient, self.zen_button))
        self.mode = ChoiceBox()
        for key, name in (("due", "到期复习"), ("all", "全部词卡"), ("new", "未掌握")):
            self.mode.addItem(name, key)
        self.mode.setAccessibleName("词卡复习范围")
        self.practice_paper = self.paper_choice()
        self.practice_paper.currentIndexChanged.connect(lambda _: self.start())
        self.restart = button("开始一轮", self.restart_round)
        self.book_toggle = button("单词本管理", lambda: self.tabs.setCurrentIndex(1 - self.tabs.currentIndex()))
        self.error_book_btn = button("错词集中营", self.open_error_book)
        transfer = menu_button("导入 / 导出", (("导入到生词本", self.import_words), ("导出词表", self.export_words),
                                             ("导出 Anki TSV", lambda: self.export_study_words("tsv")),
                                             ("导出 Markdown 速记单", lambda: self.export_study_words("md"))))
        panel.addLayout(toolbar(self.mode, self.restart, None, self.error_book_btn,
                                 button("精选词库", self.open_directory), self.book_toggle, transfer))
        self.tabs = QStackedWidget()
        panel.addWidget(self.tabs, 1)

        review, review_body = box("Flat", 0, 12)
        self.study_mode = ChoiceBox()
        self.study_mode.setAccessibleName("词汇练习模式")
        for key, title in (("flash", "闪卡回忆"), ("spelling", "拼写练习"), ("dictation", "默写模式"),
                           ("meaning", "选义速刷"), ("quick-flash", "闪卡速刷")):
            self.study_mode.addItem(title, key)
        self.mask = ChoiceBox()
        self.mask.setAccessibleName("默写档位")
        for key, title in MASKS.items():
            self.mask.addItem(title, key)
        self.loop_select = ChoiceBox()
        self.loop_select.setAccessibleName("单词循环次数")
        for times, title in ((1, "单次"), (3, "连拼 3 遍"), (5, "连拼 5 遍"), (0, "无限循环")):
            self.loop_select.addItem(title, times)
        self.accent = ChoiceBox()
        self.accent.setAccessibleName("发音口音")
        self.accent.addItem("美式发音", "us")
        self.accent.addItem("英式发音", "uk")
        review_body.addLayout(toolbar(self.study_mode, self.mask, self.loop_select, None, self.accent,
                                      button("练习设置", self.edit_settings)))
        self.practice_paper_button = button("专练本卷生词", lambda: self.practice_from_paper(self.practice_paper))
        review_body.addLayout(toolbar(self.practice_paper, self.practice_paper_button, None))
        self.chapter_bar, chapter_body = box("Flat", 0, 4)
        self.chapter_info = label("", "Muted")
        self.chapter_number = QSpinBox(minimum=1, keyboardTracking=False, accessibleName="章节号")
        self.chapter_number.setPrefix("第 ")
        self.chapter_number.setSuffix(" 章")
        self.chapter_number.setMinimumWidth(100)
        self.prev_chapter = button("上一章", self.chapter_number.stepDown)
        self.next_chapter = button("下一章", self.chapter_number.stepUp)
        self.chapter_errors = button("练本章错词", self.practice_chapter_errors)
        chapter_body.addWidget(self.chapter_info)
        chapter_body.addLayout(toolbar(self.prev_chapter, self.chapter_number, self.next_chapter, None,
                                       self.chapter_errors,
                                       button("整章收入生词本", self.collect_chapter),
                                       button("返回生词本", self.personal_book)))
        review_body.addWidget(self.chapter_bar)
        self.restore_notice = label("", "Muted")
        self.restore_notice.hide()
        review_body.addWidget(self.restore_notice)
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
        self.flash, flash_body = box("Flashcard", 22, 8)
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
        self.phones = label("", "Muted")
        self.phones.setAlignment(Qt.AlignmentFlag.AlignCenter)
        flash_body.addWidget(self.phones)
        self.listen = button("朗读", self.speak, "AccentSoft")
        self.collect_flash = button("收入生词本", self.collect_word)
        flash_body.addLayout(toolbar(None, self.listen, self.collect_flash, None))
        self.flash_status = label("", "Muted")
        self.flash_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        flash_body.addWidget(self.flash_status)
        flash_body.addWidget(self.meaning)
        self.reveal = button("显示释义", self.show_meaning, "Primary")
        self.reveal.setMinimumWidth(156)
        self.reveal.setMinimumHeight(40)
        self.flash_dictate = button("整章进入默写模式", self.dictate_chapter, "Primary")
        flash_body.addLayout(toolbar(None, self.reveal, self.flash_dictate, None))
        flash_body.addStretch(1)
        self.workout = SpellingPanel(self)
        self.quick_panel = QuickReviewPanel(self)
        drill_body.addWidget(self.quick_panel.widget, 1)
        drill_body.addWidget(self.flash, 1)
        drill_body.addWidget(self.workout.widget, 1)

        self.known = button("已掌握", lambda: self.rate(True), "Primary")
        self.unknown = button("还需复习", lambda: self.rate(False))
        self.skip = button("跳过", self.advance)
        for control in (self.unknown, self.skip, self.known):
            control.setMinimumHeight(40)
        self.rating_row = QWidget()
        ratings = toolbar(self.unknown, self.skip, self.known)
        ratings.setContentsMargins(0, 0, 0, 0)
        for index in range(3):
            ratings.setStretch(index, 1)
        self.rating_row.setLayout(ratings)
        drill_body.addWidget(self.rating_row)

        self.context = label("", "ContextQuote")
        self.context.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        drill_body.addWidget(self.context)
        self.source = button("查看真题来源", self.visit_context, "Quiet")
        self.next_context = button("换一条例句", self.cycle_context, "Quiet")
        self.ask = button("AI 辨析", self.ask_word, "AccentSoft")
        drill_body.addLayout(toolbar(self.source, self.next_context, None, self.ask))
        review_body.addLayout(center, 1)
        self.tabs.addWidget(review)

        library, library_body = box("Flat", 0, 12)
        library_body.setContentsMargins(0, 13, 0, 0)
        self.search = QLineEdit(placeholderText="搜索英文或中文释义")
        self.search.setAccessibleName("搜索单词本")
        self.search_timer = QTimer(self, singleShot=True, interval=170)
        self.search_timer.timeout.connect(self.reset_library_page)
        self.search.textChanged.connect(lambda _: self.search_timer.start())
        self.tag_filter = ChoiceBox()
        self.tag_filter.setAccessibleName("按标签筛选")
        self.tag_filter.currentIndexChanged.connect(self.reset_library_page)
        self.library_paper = self.paper_choice()
        self.library_paper.currentIndexChanged.connect(self.reset_library_page)
        self.library_paper_button = button("专练本卷生词", lambda: self.practice_from_paper(self.library_paper))
        library_body.addLayout(toolbar(self.search, self.tag_filter, self.library_paper, self.library_paper_button))
        self.select_filtered = QCheckBox("全选筛选结果")
        self.select_filtered.clicked.connect(self.select_all_filtered)
        self.batch_label = label("已选 0", "Muted")
        self.batch_tag_button = button("批量打标", self.batch_tag_words)
        self.batch_export_button = button("批量导出 Anki TSV", self.batch_export)
        self.batch_delete_button = button("批量删除", self.batch_delete, "Quiet")
        library_body.addLayout(toolbar(self.select_filtered, self.batch_label, None,
                                       self.batch_tag_button, self.batch_export_button, self.batch_delete_button))
        self.list = table(["单词或短语", "中文释义", "错次", "下次复习", "选中"])
        self.list.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.list.cellDoubleClicked.connect(self.load_for_edit)
        self.list.itemChanged.connect(self.selection_changed)
        library_body.addWidget(self.list, 1)
        self.library_count = label("", "Muted")
        self.library_prev = button("上一页", lambda: self.move_library(-1), "Quiet")
        self.library_next = button("下一页", lambda: self.move_library(1), "Quiet")
        self.tag_dictation = button("专练标签 · 听写", lambda: self.practice_filtered_tag("dictation"))
        self.tag_quick = button("专练标签 · 速刷", lambda: self.practice_filtered_tag("quick-flash"))
        library_body.addLayout(toolbar(self.library_count, self.library_prev, self.library_next, None,
                                       self.tag_dictation, self.tag_quick))
        library_body.addWidget(divider())
        self.edit_term = QLineEdit(placeholderText="英文单词或短语", accessibleName="英文单词或短语")
        self.edit_meaning = QLineEdit(placeholderText="中文释义", accessibleName="中文释义")
        library_body.addLayout(toolbar(self.edit_term, self.edit_meaning, button("保存", self.add_word, "Primary"),
                                       button("新建", self.clear_edit), button("删除选中", self.delete_word)))
        self.edit_tags = QLineEdit(placeholderText="标签用逗号分隔", accessibleName="词条标签")
        library_body.addLayout(toolbar(self.edit_tags, *(button(tag, lambda item=tag: self.toggle_editor_tag(item), "Quiet")
                                                       for tag in ("高频", "熟词僻义", "写作亮点", "易混"))))
        self.editor_similarity = SimilarityPanel(self)
        library_body.addWidget(self.editor_similarity.widget)
        self.clear_practice_tag = button("取消标签筛选", self.clear_tag_practice, "Quiet")
        self.clear_practice_tag.hide()
        panel.insertWidget(2, self.clear_practice_tag)
        self.tabs.addWidget(library)
        self.tabs.currentChanged.connect(self.switch_view)
        self.study_mode.currentIndexChanged.connect(self.change_mode)
        self.mask.currentIndexChanged.connect(self.change_mask)
        self.loop_select.currentIndexChanged.connect(self.change_loop)
        self.accent.currentIndexChanged.connect(self.change_accent)
        self.chapter_number.valueChanged.connect(self.select_chapter)
        speak_shortcut = QShortcut(QKeySequence("Ctrl+J"), review)
        speak_shortcut.setAutoRepeat(False)
        speak_shortcut.activated.connect(self.speak)
        self.dictation_shortcut = QShortcut(QKeySequence("Ctrl+V"), review)
        self.dictation_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.dictation_shortcut.setAutoRepeat(False)
        self.dictation_shortcut.activated.connect(self.toggle_dictation)
        self.report_keys = [QShortcut(QKeySequence(name), self) for name in ("Return", "Enter")]
        for shortcut in self.report_keys:
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(self.run_report_action)
            shortcut.setEnabled(False)
        QApplication.instance().focusChanged.connect(self.update_dictation_shortcut)
        if not self.reload_study():
            self.start()

    def update_dictation_shortcut(self, _, focus):
        editable = (QLineEdit, QAbstractSpinBox, QComboBox, QPlainTextEdit, QTextEdit)
        self.dictation_shortcut.setEnabled(focus is self.workout.input or not isinstance(focus, editable))
        self.update_report_keys()

    def set_zen(self, enabled):
        self.zen_button.setText("退出沉浸" if enabled else "沉浸书斋")
        self.zen_focus.setVisible(enabled)
        self.zen_ambient.setVisible(enabled)

    def report_action(self):
        if self.tabs.currentIndex() != 0:
            return None
        if self.is_quick() and self.quick_rows and not self.active_card():
            return self.quick_panel.primary
        if self.practice_mode in ("spelling", "dictation") and self.round and self.round.cards and not self.round.current:
            return self.workout.retry if self.round.wrong_words else self.workout.continue_round
        return None

    def update_report_keys(self):
        focus = QApplication.focusWidget()
        blocked = isinstance(focus, (QLineEdit, QAbstractSpinBox, QComboBox, QPlainTextEdit, QTextEdit))
        action = self.report_action()
        for shortcut in self.report_keys:
            shortcut.setEnabled(action is not None and not blocked)

    def run_report_action(self):
        action = self.report_action()
        if action and action.isVisible() and QApplication.activeModalWidget() is None:
            action.click()

    def switch_view(self, index):
        reviewing = index == 0
        self.mode.setVisible(reviewing and not self.chapter_source)
        self.restart.setVisible(reviewing)
        self.book_toggle.setText("单词本管理" if reviewing else "返回词卡")
        if not reviewing:
            self.pause_typing()
        else:
            self.resume_typing()
        self.refresh()

    def reset_library_page(self):
        self.library_page = 0
        self.refresh()

    def refresh(self):
        self.refresh_papers()
        tags = sorted({tag for word in self.book.items.values() for tag in word.get("tags", [])})
        tag = self.tag_filter.currentData()
        options = [("", "全部标签"), *((tag, tag) for tag in tags)]
        if options != [(self.tag_filter.itemData(i), self.tag_filter.itemText(i)) for i in range(self.tag_filter.count())]:
            with QSignalBlocker(self.tag_filter):
                self.tag_filter.clear()
                for value, name in options:
                    self.tag_filter.addItem(name, value)
                self.tag_filter.setCurrentIndex(max(0, self.tag_filter.findData(tag)))
        tag = self.tag_filter.currentData()
        text = self.search.text().strip().casefold()
        paper = self.library_paper.currentData()
        self.library_matches = sorted(key for key, word in self.book.items.items() if self.from_paper(word, paper)
                                      and (not tag or tag in word.get("tags", []))
                                      and (not text or text in key or text in word["meaning"].casefold()))
        self.selected_words.intersection_update(self.library_matches)
        self.paint_library()

    def paint_library(self):
        total = len(self.library_matches)
        pages = max(1, (total + self.LIBRARY_PAGE_SIZE - 1) // self.LIBRARY_PAGE_SIZE)
        self.library_page = min(self.library_page, pages - 1)
        offset = self.library_page * self.LIBRARY_PAGE_SIZE
        self.rows = self.library_matches[offset:offset + self.LIBRARY_PAGE_SIZE]
        now = time.time()
        rendered = []
        for key in self.rows:
            row = self.book.items[key]
            meaning = row["meaning"] or "待补释义"
            if row.get("tags"):
                meaning += "  ·  " + " / ".join(row["tags"])
            rendered.append((row["term"], meaning, project_word(self.study.data, row).get("wrong_count", 0),
                             datetime.fromtimestamp(row["due"]).strftime("%m/%d %H:%M") if row["due"] > now else "可以复习", ""))
        with QSignalBlocker(self.list):
            set_rows(self.list, rendered)
            for index, key in enumerate(self.rows):
                cell = QTableWidgetItem()
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                cell.setCheckState(Qt.CheckState.Checked if key in self.selected_words else Qt.CheckState.Unchecked)
                self.list.setItem(index, 4, cell)
        self.library_count.setText(f"共 {total} 词 · 第 {self.library_page + 1} / {pages} 页")
        self.library_prev.setEnabled(self.library_page > 0)
        self.library_next.setEnabled(self.library_page + 1 < pages)
        self.update_batch_controls()

    def locate_library_word(self, key):
        self.search_timer.stop()
        self.refresh()
        if key in self.library_matches:
            self.library_page = self.library_matches.index(key) // self.LIBRARY_PAGE_SIZE
            self.paint_library()

    def move_library(self, delta):
        self.library_page = max(0, self.library_page + delta)
        self.paint_library()

    def selection_changed(self, item):
        if item.column() == 4 and 0 <= item.row() < len(self.rows):
            key = self.rows[item.row()]
            if item.checkState() == Qt.CheckState.Checked:
                self.selected_words.add(key)
            else:
                self.selected_words.discard(key)
            self.update_batch_controls()

    def select_all_filtered(self, checked):
        self.selected_words = set(self.library_matches) if checked else set()
        self.paint_library()

    def update_batch_controls(self):
        count = len(self.selected_words)
        with QSignalBlocker(self.select_filtered):
            self.select_filtered.setChecked(bool(count and count == len(self.library_matches)))
        self.select_filtered.setEnabled(bool(self.library_matches))
        self.batch_label.setText(f"已选 {count}")
        for control in (self.batch_tag_button, self.batch_export_button, self.batch_delete_button):
            control.setEnabled(bool(count))
        for control in (self.tag_dictation, self.tag_quick):
            control.setEnabled(bool(self.library_matches and self.tag_filter.currentData()))

    def toggle_editor_tag(self, tag):
        def update():
            tags = tags_from_input(self.edit_tags.text())
            values = [value for value in tags if value != tag] if tag in tags else [*tags, tag]
            self.edit_tags.setText(tags_to_input(normalize_tags(values, strict=True)))
        self.attempt(update)

    def batch_tag_words(self):
        if not self.selected_words:
            return
        text, accepted = QInputDialog.getText(self, "批量打标", "标签用逗号分隔")
        if accepted and text.strip() and self.attempt(lambda: self.book.batch_tag(self.selected_words, tags_from_input(text))):
            self.refresh_wordbook()

    def batch_export(self):
        rows = [project_word(self.study.data, self.book.items[key]) for key in self.library_matches if key in self.selected_words]
        if not rows:
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出 Anki TSV", "verba-folio-words.tsv", "Anki TSV (*.tsv)")
        if path:
            self.attempt(lambda: Path(path).write_text(word_export(rows, "tsv", self.library_paper.currentData()), encoding="utf-8"))

    def batch_delete(self):
        count = len(self.selected_words)
        if count and choose(self, f"删除选中的 {count} 张词卡？", "批量删除"):
            if self.attempt(lambda: self.book.remove_many(self.selected_words)):
                self.selected_words.clear()
                self.clear_edit()
                self.refresh_wordbook()

    def practice_filtered_tag(self, mode):
        self.practice_tag = self.tag_filter.currentData() or ""
        if not self.practice_tag:
            return
        rows = [self.book.items[key] for key in self.library_matches[:CHAPTER_SIZE]]
        self.chapter_source, self.dictionary = None, []
        with QSignalBlocker(self.practice_paper):
            self.practice_paper.setCurrentIndex(self.practice_paper.findData(self.library_paper.currentData()))
        self.mode.setCurrentIndex(self.mode.findData("all"))
        self.tabs.setCurrentIndex(0)
        self.set_mode(mode)
        self.start(practice_rows=rows)

    def clear_tag_practice(self):
        self.practice_tag = ""
        self.start()

    @staticmethod
    def paper_choice():
        choice = ChoiceBox()
        choice.setAccessibleName("真题卷面")
        choice.setMaximumWidth(270)
        choice.hide()
        return choice

    @staticmethod
    def from_paper(word, paper):
        return not paper or any(context["paper_key"] == paper for context in word.get("contexts", []))

    def refresh_papers(self):
        papers = {}
        for word in self.book.items.values():
            for context in word.get("contexts", []):
                key = context["paper_key"]
                if key not in papers or papers[key] == key:
                    papers[key] = context["title"] or key
        title_counts = Counter(papers.values())
        papers = {key: f"{title} · {key}" if title_counts[title] > 1 else title for key, title in papers.items()}
        options = [("", "全部卷面"), *sorted(papers.items(), key=lambda item: (item[1], item[0]))]
        for choice, action in ((self.library_paper, self.library_paper_button),
                               (self.practice_paper, self.practice_paper_button)):
            selected = choice.currentData()
            prior = [(choice.itemData(index), choice.itemText(index)) for index in range(choice.count())]
            if prior != options:
                with QSignalBlocker(choice):
                    choice.clear()
                    for key, title in options:
                        choice.addItem(title, key)
                    choice.setCurrentIndex(max(0, choice.findData(selected)))
            visible = bool(papers) and (choice is self.library_paper or not self.chapter_source)
            choice.setVisible(visible)
            action.setVisible(visible and bool(choice.currentData()))

    def practice_from_paper(self, choice):
        paper = choice.currentData()
        if not paper:
            return
        with QSignalBlocker(self.practice_paper):
            self.practice_paper.setCurrentIndex(self.practice_paper.findData(paper))
        self.practice_tag = ""
        self.mode.setCurrentIndex(self.mode.findData("all"))
        if self.practice_mode == "flash":
            self.set_mode("spelling")
        self.tabs.setCurrentIndex(0)
        self.start()

    def refresh_wordbook(self):
        self.refresh()
        if not self.chapter_source:
            self.start()

    def start(self, limit=None, *, practice_rows=None, mastery=False):
        self.finish_pending()
        if limit is not None:
            self.chapter_source, self.dictionary = None, []
            self.practice_tag = ""
            self.restore_notice.hide()
            self.set_mode("flash")
            self.mode.setCurrentIndex(self.mode.findData("due"))
            with QSignalBlocker(self.practice_paper):
                self.practice_paper.setCurrentIndex(0)
            self.tabs.setCurrentIndex(0)
        is_flash = self.practice_mode == "flash"
        self.flash.setVisible(is_flash)
        self.rating_row.setVisible(is_flash)
        typing = self.practice_mode in ("spelling", "dictation")
        self.workout.widget.setVisible(typing)
        self.quick_panel.widget.setVisible(self.is_quick())
        self.mask.setVisible(self.practice_mode == "dictation")
        self.loop_select.setVisible(typing)
        for control in (self.context, self.source, self.next_context, self.ask):
            if self.is_quick():
                control.hide()
        self.mode.setVisible(self.tabs.currentIndex() == 0 and not self.chapter_source)
        self.refresh_chapter()
        self.clear_practice_tag.setVisible(bool(self.practice_tag and not self.chapter_source and self.tabs.currentIndex() == 0))
        self.refresh_papers()
        if self.chapter_source:
            rows = chapter_words(self.dictionary, self.chapter)
            available = rows[:]
        else:
            available = self.available_words()
            rows = [self.book.items[key] for key in available]
        if self.is_quick():
            if not rows and not self.chapter_source:
                rows = [row for row in self.book.items.values()
                        if self.from_paper(row, self.practice_paper.currentData())
                        and (not self.practice_tag or self.practice_tag in row.get("tags", []))]
            self.round = None
            self.begin_quick(rows if practice_rows is None else practice_rows)
            return
        if not is_flash:
            self.begin_typing(rows[:CHAPTER_SIZE] if practice_rows is None else practice_rows, mastery=mastery)
            return
        if self.study.setting("shuffle") and self.chapter_source:
            random.shuffle(available)
        self.queue = deque(available[:limit])
        self.total, self.finished, self.current = len(self.queue), 0, None
        self.advance()

    def available_words(self):
        mode = self.mode.currentData()
        paper = self.practice_paper.currentData()
        now = time.time()
        return [key for key, word in sorted(self.book.items.items(), key=lambda item: item[1]["due"])
                if self.from_paper(word, paper)
                and (not self.practice_tag or self.practice_tag in word.get("tags", []))
                and (mode == "all" or (mode == "due" and word["due"] <= now) or (mode == "new" and word["stage"] == 0))]

    def restart_round(self):
        if self.round and self.round.mastery and self.round.current:
            cleared = self.study.data.get("cleared", {})
            pending = [row for row, _ in self.round.cards if not cleared.get(word_key(row["term"]), {}).get("value")]
            self.start(practice_rows=pending, mastery=True)
        else:
            self.start()

    def active_book(self):
        return self.chapter_source["id"] if self.chapter_source else PERSONAL_BOOK

    def is_quick(self):
        return self.practice_mode in ("meaning", "quick-flash")

    def active_card(self):
        if self.is_quick():
            return self.quick_rows[self.quick_index] if self.quick_index < len(self.quick_rows) else None
        if self.practice_mode != "flash":
            return self.round.current if self.round else None
        return self.current if self.chapter_source else self.book.items.get(self.current)

    def begin_quick(self, rows):
        self.quick_rows = [row for row in rows if self.practice_mode != "meaning" or row.get("meaning", "").strip()][:CHAPTER_SIZE]
        self.quick_index = 0
        self.quick_wrong = []
        self.quick_panel.feedback.clear()
        self.quick_panel.similarity.update(None)
        self.show_quick()

    def continue_quick(self):
        if self.quick_wrong:
            self.begin_quick(self.quick_wrong)
        elif self.chapter_source and self.chapter == chapter_count(self.dictionary):
            self.start()
        else:
            self.continue_round()

    def show_quick(self):
        card = self.active_card()
        self.quick_revealed = False
        pool = self.dictionary if self.chapter_source else [row for row in self.book.items.values()
                                                           if self.from_paper(row, self.practice_paper.currentData())]
        self.quick_choices = meaning_choices(card, pool) if card and self.practice_mode == "meaning" else []
        self.progress.setText(f"本轮 {self.quick_index} / {len(self.quick_rows)}")
        self.review_progress.setRange(0, max(1, len(self.quick_rows)))
        self.review_progress.setValue(self.quick_index)
        self.quick_panel.refresh(focus=True)
        self.update_report_keys()
        self.maybe_speak()

    def grade_quick(self, index):
        card = self.active_card()
        if not card or not self.is_quick():
            return
        if self.practice_mode == "meaning":
            if not 0 <= index < len(self.quick_choices):
                return
            grade = "known" if self.quick_choices[index] == card["meaning"].strip() else "forgot"
        else:
            if not self.quick_revealed or not 0 <= index < 3:
                return
            grade = ("known", "fuzzy", "forgot")[index]

        def save():
            known = grade == "known"
            self.study.record(self.active_book(), card, learned=known, delta={"reviews": int(known)}, missed=grade == "forgot")
            key = word_key(card["term"])
            if key in self.book.items:
                self.book.rate_quick(key, grade)

        if self.attempt(save):
            if grade == "forgot":
                self.quick_wrong.append(card)
            self.quick_index += 1
            self.quick_panel.feedback.setText("已计入今日温故" if grade == "known" else "稍后再温故" if grade == "fuzzy"
                                               else "已记入错词 · " + (card.get("meaning") or card["term"]))
            self.refresh_chapter()
            self.show_quick()
            self.quick_panel.similarity.update(card if grade == "forgot" else None)

    def advance(self):
        if self.practice_mode != "flash":
            return
        if self.current:
            self.finished += 1
        self.current = None
        while self.queue and self.current is None:
            candidate = self.queue.popleft()
            if self.chapter_source or candidate in self.book.items:
                self.current = candidate
        card = self.active_card()
        source_size = len(self.dictionary) if self.chapter_source else len(self.book.items)
        self.progress.setText(f"本轮 {self.finished} / {self.total} · 共 {source_size} 词")
        self.review_progress.setRange(0, max(1, self.total))
        self.review_progress.setValue(self.finished)
        self.word.setText(card["term"] if card else "本章闪卡已完成" if self.chapter_source
                          else "本轮结束" if self.total else "当前没有待复习词卡")
        self.phones.setText(phonetics(card) if card else "")
        self.phones.setVisible(bool(card))
        self.flash_status.hide()
        self.meaning.setPlainText("先回忆中文意思，再揭晓词卡。" if card else "" if self.chapter_source
                                  else "可切换复习范围，也可以导入自己的单词表。")
        for control in (self.reveal, self.listen, self.skip):
            control.setEnabled(self.current is not None)
        self.known.setEnabled(False)
        self.unknown.setEnabled(False)
        self.reveal.setVisible(bool(card) or not self.chapter_source)
        self.flash_dictate.setVisible(bool(self.chapter_source and not card))
        self.collect_flash.setVisible(bool(card and self.chapter_source))
        self.context_index = 0
        self.refresh_context()
        self.maybe_speak()

    def card_contexts(self, card):
        contexts = (card or {}).get("contexts", [])
        paper = self.practice_paper.currentData()
        if paper and not self.chapter_source:
            return sorted(contexts, key=lambda context: context["paper_key"] != paper)
        return contexts

    def refresh_context(self):
        card = self.active_card()
        contexts = self.card_contexts(card)
        chosen = contexts[self.context_index % len(contexts)] if contexts else None
        self.context.setVisible(chosen is not None and self.practice_mode == "flash")
        self.source.setVisible(bool(chosen and self.open_context))
        self.next_context.setVisible(len(contexts) > 1)
        self.ask.setVisible(bool(card and self.assistant))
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
        card = self.active_card()
        if not card or not self.assistant:
            return
        self.ask_card(card, self.refresh_context())

    def ask_card(self, card, source=None, parent=None):
        if not self.assistant:
            return
        source = source or next(iter(self.card_contexts(card)), {})
        phones = " · ".join(f"{label} {card[key]}" for label, key in (("美", "usphone"), ("英", "ukphone")) if card.get(key))
        draft = build_word_prompt(
            card["term"], meaning=card.get("meaning") or "", phonetic=phones,
            sentence=source.get("sentence") or "", source_title=source.get("title") or source.get("paper_key") or "",
        )
        self.assistant(draft, parent=parent, task="vocabulary", thread_id=source.get("paper_key"),
                       thread_title=source.get("title") or "")

    def similar_matches(self, card):
        if not re.fullmatch(r"[a-z]{3,}", word_key(card["term"])):
            return []
        matches = similar_words(card["term"], (*self.book.items.values(), *self.dictionary))
        cached = {}
        for path in sorted(self.cache.root.glob("*.json")):
            try:
                stat = path.stat()
                stamp = stat.st_mtime_ns, stat.st_size
                previous = self.similar_cache.get(path.stem)
                rows = previous[1] if previous and previous[0] == stamp else self.cache.load(path.stem)
                cached[path.stem] = stamp, rows
            except (OSError, ValueError):
                continue
            matches.extend(similar_words(card["term"], rows))
        self.similar_cache = cached
        return similar_words(card["term"], matches)

    def ask_similar(self, card, rows, parent):
        source = next(iter(self.card_contexts(card)), {})
        words = "\n".join(f"{row['term']} · {row.get('meaning') or '暂无释义'}" for row in (card, *rows))
        self.assistant("请辨析这组形近易混词，说明词义、拼写和典型用法。\n" + words, parent=parent,
                       task="vocabulary", thread_id=source.get("paper_key"), thread_title=source.get("title") or "")

    def show_meaning(self):
        card = self.active_card()
        if card and self.practice_mode == "flash":
            focus_next = self.reveal.hasFocus()
            self.meaning.setPlainText(card["meaning"] or "待补释义。")
            self.known.setEnabled(True)
            self.unknown.setEnabled(True)
            self.reveal.hide()
            if focus_next:
                self.known.setFocus()

    def rate(self, known):
        card = self.active_card()
        if not card or self.practice_mode != "flash":
            return
        if self.chapter_source:
            if not self.attempt(lambda: self.study.record(self.active_book(), card, learned=known, delta={"reviews": 1})):
                return
            self.refresh_chapter()
            self.advance()
        elif self.attempt(lambda: self.book.rate(self.current, known)):
            self.attempt(lambda: self.study.record(PERSONAL_BOOK, delta={"reviews": 1}))
            self.advance()

    def speak(self):
        card = self.active_card()
        if card:
            self.flash_status.hide()
            self.audio.speak(card["term"], self.study.setting("accent"), not self.is_quick() and self.study.setting("repeat_audio"))

    def maybe_speak(self):
        self.audio.stop()
        listen = self.practice_mode == "meaning" and self.quick_panel.listen_only.isChecked()
        if self.isVisible() and self.isActiveWindow() and self.tabs.currentIndex() == 0 and (listen or self.study.setting("auto_read")):
            self.speak()

    def audio_message(self, message):
        if self.practice_mode == "flash":
            self.flash_status.setText(message)
            self.flash_status.show()
        elif self.is_quick():
            self.quick_panel.feedback.setText(message)
        elif self.round and self.round.current:
            self.workout.status.setText(message)

    def reload_study(self, *, vocabulary_changed=False):
        self.configure_sounds()
        for choice, key in ((self.mask, "mask"), (self.accent, "accent"), (self.loop_select, "loop_times")):
            with QSignalBlocker(choice):
                choice.setCurrentIndex(choice.findData(self.study.setting(key)))
        restored = self.restore_active_book()
        if vocabulary_changed:
            if restored:
                self.refresh()
            else:
                self.refresh_wordbook()
        if restored:
            return True
        self.refresh_chapter()
        if self.round and self.round.current:
            self.round.ignore_case = self.study.setting("ignore_case")
            self.round.set_loop_times(self.study.setting("loop_times"))
            self.render_typing()
        return False

    def restore_active_book(self):
        saved = self.study.setting("active_book")
        source, words = self.chapter_source, self.dictionary
        if not source or source["id"] != saved:
            source, words = None, []
            if saved:
                try:
                    words = self.cache.load(saved)
                except (OSError, ValueError):
                    pass
                else:
                    info = self.study.book(saved).get("local") or next((book for book in catalog() if book["id"] == saved), {})
                    source = {**info, "id": saved, "name": info.get("name", "本地词书" if saved.startswith("local-") else saved)}
        self.restore_notice.setText("上次使用的词书在本机尚未缓存，已打开生词本。")
        self.restore_notice.setVisible(bool(saved and not source))
        chapter = min(chapter_count(words), self.study.book(saved).get("chapter", 1)) if source else 1
        if source is not self.chapter_source or (source and chapter != self.chapter):
            self.finish_pending()
            self.chapter_source, self.dictionary, self.chapter = source, words, chapter
            self.start()
            return True
        return False

    def open_directory(self):
        dialog = VocabularyDirectory(self.study, self.cache, self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                info, words = dialog.selected
                if not info.get("url") and not self.attempt(lambda: self.study.register_local(info)):
                    return
                self.activate_book(info, words)
        finally:
            dialog.deleteLater()

    def activate_book(self, info, words):
        self.finish_pending()
        self.chapter_source, self.dictionary = info, words
        self.chapter = min(chapter_count(words), self.study.book(info["id"]).get("chapter", 1))
        self.attempt(lambda: self.study.set_setting("active_book", info["id"]))
        self.restore_notice.hide()
        self.tabs.setCurrentIndex(0)
        self.start()

    def personal_book(self):
        self.finish_pending()
        self.chapter_source, self.dictionary = None, []
        self.attempt(lambda: self.study.set_setting("active_book", ""))
        self.restore_notice.hide()
        self.start()

    def refresh_chapter(self):
        self.chapter_bar.setVisible(bool(self.chapter_source))
        if not self.chapter_source:
            return
        count = chapter_count(self.dictionary)
        with QSignalBlocker(self.chapter_number):
            self.chapter_number.setRange(1, count)
            self.chapter_number.setValue(self.chapter)
        self.prev_chapter.setEnabled(self.chapter > 1)
        self.next_chapter.setEnabled(self.chapter < count)
        chapter = chapter_words(self.dictionary, self.chapter)
        book = self.study.book(self.active_book())
        learned = set(book.get("learned", ()))
        known = sum(word_key(row["term"]) in learned for row in chapter)
        self.chapter_info.setText(f"{self.chapter_source['name']} · 共 {count} 章 · 本章已学 {known} / {len(chapter)} 词")
        self.chapter_errors.setEnabled(any(word_key(row["term"]) in book.get("wrong", {}) for row in chapter))

    def practice_chapter_errors(self):
        errors = self.study.book(self.active_book()).get("wrong", {})
        rows = [row for row in chapter_words(self.dictionary, self.chapter) if word_key(row["term"]) in errors]
        if rows:
            if self.practice_mode != "dictation":
                self.set_mode("spelling")
            self.start(practice_rows=rows)

    def select_chapter(self, chapter):
        if self.chapter_source and self.attempt(lambda: self.study.set_chapter(self.active_book(), chapter)):
            self.chapter = chapter
            self.start()
        else:
            self.refresh_chapter()

    def collect_word(self):
        row = self.active_card()
        if self.chapter_source and row and self.attempt(lambda: self.book.merge([row])):
            self.audio_message("已收入生词本。")

    def collect_chapter(self):
        if self.chapter_source:
            rows = chapter_words(self.dictionary, self.chapter)
            if self.attempt(lambda: self.book.merge(rows)):
                self.audio_message(f"已将本章 {len(rows)} 个词条收入生词本。")
                if self.round and not self.round.current:
                    QMessageBox.information(self, "生词本", "本章词条已收入生词本。")

    def set_mode(self, mode):
        self.practice_mode = mode
        with QSignalBlocker(self.study_mode):
            self.study_mode.setCurrentIndex(self.study_mode.findData(mode))

    def change_mode(self, _):
        self.switch_mode(self.study_mode.currentData())

    def switch_mode(self, mode):
        typing = ("spelling", "dictation")
        keep_round = (self.practice_mode in typing and mode in typing and self.round and self.round.current)
        self.set_mode(mode)
        if keep_round:
            self.set_peek(False)
            self.mask.setVisible(mode == "dictation")
            self.loop_select.setVisible(True)
            self.render_typing(focus=True)
        else:
            self.start()

    def toggle_dictation(self):
        self.switch_mode("spelling" if self.practice_mode == "dictation" else "dictation")

    def dictate_chapter(self):
        personal_rows = self.full_round if not self.chapter_source and self.round else []
        self.set_mode("dictation")
        self.start(practice_rows=personal_rows or None)

    def continue_round(self):
        if self.chapter_source:
            if self.chapter < chapter_count(self.dictionary):
                self.select_chapter(self.chapter + 1)
            else:
                self.start()
            return
        available = self.available_words()
        if not available and not self.practice_paper.currentData():
            available = list(self.book.items)
        previous = [word_key(row["term"]) for row in (self.quick_rows if self.is_quick() else self.full_round)]
        offset = available.index(previous[-1]) + 1 if previous and previous[-1] in available else 0
        remaining = available[offset:] + available[:offset]
        used = set(previous)
        remaining.sort(key=used.__contains__)
        self.start(practice_rows=[self.book.items[key] for key in remaining[:CHAPTER_SIZE]])

    def change_mask(self, _):
        self.attempt(lambda: self.study.set_setting("mask", self.mask.currentData()))
        self.reload_study()

    def change_loop(self, _):
        times = self.loop_select.currentData()
        self.attempt(lambda: self.study.set_setting("loop_times", times))
        if self.round:
            self.round.set_loop_times(times)
            self.render_typing(focus=True)

    def change_accent(self, _):
        self.attempt(lambda: self.study.set_setting("accent", self.accent.currentData()))
        self.audio.stop()

    def edit_settings(self):
        if self.attempt(lambda: open_settings(self, self.study)):
            self.reload_study()
            self.audio.stop()

    def configure_sounds(self):
        enabled = self.study.setting("key_sound") or self.study.setting("error_sound")
        self.sfx.configure(self.study.setting("key_sound_style"), self.study.setting("key_sound_volume") if enabled else 0)

    def begin_typing(self, rows, wrong_only=False, *, mastery=False):
        if not wrong_only:
            self.full_round = rows[:]
        rows = rows[:]
        if not mastery and self.study.setting("shuffle"):
            random.shuffle(rows)
        self.current = None
        self.round = SpellingRound(
            rows,
            ignore_case=self.study.setting("ignore_case"),
            loop_times=self.study.setting("loop_times"),
            mastery=mastery,
        )
        self.new_typing_word()
        QTimer.singleShot(0, self, self.configure_sounds)
        if self.round.current and self.isVisible() and self.tabs.currentIndex() == 0:
            self.speed_timer.start()

    def record_typing(self, outcome="", pair=""):
        if not self.round:
            return
        row, errors = self.round.current, self.round.word_errors
        delta = self.round.take_delta()

        def save():
            correct = outcome == "correct"
            if row and self.round.mastery:
                personal = self.book.items.get(row["term"].casefold(), {"term": row["term"]})
                self.study.record(PERSONAL_BOOK, personal, pair=pair, delta=delta,
                                  mastered=correct and self.round.clean_streak == 2)
            else:
                self.study.record(self.active_book(), row, correct, pair, delta)
            if outcome and row and not self.chapter_source and not self.round.mastery:
                self.book.spelling_result(row["term"].casefold(), outcome, errors)

        self.attempt(save)

    def finish_pending(self):
        self.round_timer.stop()
        self.speed_timer.stop()
        self.record_typing()
        self.round = None
        self.sfx.stop()
        self.set_peek(False)

    def update_speed_bar(self):
        if not self.round or not self.round.current:
            self.speed_timer.stop()
            return
        metrics = self.round.metrics()
        result = score(metrics)
        acc = "—" if result["accuracy"] is None else f"{result['accuracy']}%"
        sec = metrics["elapsed_ms"] // 1000
        self.workout.speed_bar.setText(f"用时 {sec // 60:02d}:{sec % 60:02d} · {result['wpm']} WPM · 正确率 {acc}")

    def jump_to_word(self, index):
        if not self.round or not self.round.jump(index):
            return
        self.round_timer.stop()
        self.set_peek(False)
        self.new_typing_word(interactive=True)
        if self.isVisible() and self.tabs.currentIndex() == 0:
            self.speed_timer.start()

    def jump_prev(self):
        if self.round and self.round.index > 0:
            self.jump_to_word(self.round.index - 1)

    def jump_next(self):
        if self.round and self.round.index + 1 < len(self.round.cards):
            self.jump_to_word(self.round.index + 1)

    def open_wordlist(self):
        if not self.round or not self.round.cards:
            return
        self.pause_typing()
        dialog = WordListDialog(
            self.round,
            dictation=(self.practice_mode == "dictation"),
            speak=lambda term: self.audio.speak(term, self.study.setting("accent"), False),
            parent=self,
        )
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.chosen_index is not None:
                self.jump_to_word(dialog.chosen_index)
            else:
                self.resume_typing()
        finally:
            dialog.deleteLater()

    def open_error_book(self):
        self.pause_typing()
        loaded = {self.active_book(): self.dictionary} if self.chapter_source else {}
        rows = error_words(self.study.data, list(self.book.items.values()), loaded)
        dialog = ErrorBookDialog(
            rows,
            set_cleared=lambda term, value: self.attempt(lambda: self.study.set_cleared(term, value)),
            speak=lambda term: self.audio.speak(term, self.study.setting("accent"), False),
            export=self.export_study_words,
            ask=(lambda row, parent: self.ask_card(row, parent=parent)) if self.assistant else None,
            similarity=SimilarityPanel(self),
            parent=self,
        )
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.practice_rows:
                self.tabs.setCurrentIndex(0)
                if self.practice_mode != "dictation":
                    self.set_mode("spelling")
                self.start(practice_rows=dialog.practice_rows[:CHAPTER_SIZE], mastery=True)
            else:
                self.resume_typing()
        finally:
            dialog.deleteLater()

    def new_typing_word(self, interactive=True):
        self.workout.similarity.update(None)
        self.feedback = ""
        self.peeking = False
        self.context_index = 0
        self.render_typing(focus=interactive)
        self.refresh_context()
        if interactive:
            self.maybe_speak()

    def render_typing(self, focus=False):
        exercise = self.round
        panel = self.workout
        size = len(exercise.cards)
        current = exercise.current
        self.loop_select.setVisible(not exercise.mastery or current is None)
        loop_suffix = (f" · 无限循环 第 {exercise.loop_count} 遍" if exercise.loop_times == 0
                       else f" · 第 {exercise.loop_count} / {exercise.loop_times} 遍" if exercise.loop_times > 1 else "")
        if exercise.mastery:
            loop_suffix = (" · 已攻克" if exercise.clean_streak >= 2 else f" · 连续无错 {exercise.clean_streak}/2") if current else ""
        self.progress.setText(f"本轮 {exercise.index} / {size} · {exercise.totals['errors']} 次错按{loop_suffix}")
        self.review_progress.setRange(0, max(1, size))
        self.review_progress.setValue(exercise.index)
        if not current:
            self.speed_timer.stop()
            panel.input.sync_text("")
            mistakes = []
            for row, count, pairs in exercise.wrong_details:
                keys = "，".join(f"{pair[0].replace(' ', '空格')} → {pair[2].replace(' ', '空格')} ×{hits}"
                                for pair, hits in pairs.items())
                mistakes.append(f"{row['term']} · {count} 次 · {keys}")
            panel.render_report(exercise, bool(self.chapter_source), mistakes, self.chapter < chapter_count(self.dictionary))
            action = self.report_action()
            if focus and action is not None:
                action.setFocus()
            self.update_report_keys()
            if not size:
                panel.metrics.setText("当前范围没有可拼写的单词，请切换复习范围或打开词库。")
            return
        panel.results.hide()
        panel.exercise.show()
        self.update_report_keys()
        panel.meaning.setPlainText(current["meaning"] or "暂无释义，可朗读单词。")
        panel.phones.setText(phonetics(current))
        mask = self.study.setting("mask") if self.practice_mode == "dictation" else ""
        panel.phones.setVisible(self.phones_visible())
        panel.render_slots(exercise, mask, peek=self.peeking and self.peek_available())
        panel.render_cloze(self.card_contexts(current) if mask and self.study.setting("dictation_cloze") else [],
                           current["term"], self.peeking or exercise.phase == "correct")
        panel.input.sync_text(exercise.typed)
        panel.peek.setVisible(self.peek_available())
        panel.collect.setVisible(bool(self.chapter_source))
        panel.status.setText(self.feedback)
        prev_card = exercise.prev_card
        panel.prev_btn.setVisible(bool(prev_card))
        if prev_card:
            panel.prev_btn.setText(f"← {prev_card['term']}")
        next_card = exercise.next_card
        panel.next_btn.setVisible(bool(next_card))
        if next_card:
            if self.practice_mode == "dictation":
                preview = re.split(r"[；;，,\n]", next_card.get("meaning") or "下一词")[0][:10] or "下一词"
                panel.next_btn.setText(f"{preview} →")
            else:
                panel.next_btn.setText(f"{next_card['term']} →")
        self.update_speed_bar()
        if focus and self.isVisible() and self.tabs.currentIndex() == 0:
            panel.input.setFocus(Qt.FocusReason.OtherFocusReason)

    def recolor(self):
        if self.round and self.round.current:
            mask = self.study.setting("mask") if self.practice_mode == "dictation" else ""
            self.workout.render_slots(self.round, mask, peek=self.peeking and self.peek_available())
            self.workout.reveal_cloze(self.peeking or self.round.phase == "correct")

    def peek_available(self):
        return (self.practice_mode == "dictation" and bool(self.round and self.round.current)
                and self.study.setting("peek"))

    def set_peek(self, enabled):
        visible = bool(enabled and self.peek_available())
        if visible == self.peeking:
            return
        self.peeking = visible
        if hasattr(self, "workout"):
            self.workout.phones.setVisible(self.phones_visible())
            if self.round and self.round.current:
                mask = self.study.setting("mask") if self.practice_mode == "dictation" else ""
                self.workout.render_slots(self.round, mask, peek=self.peeking)
                self.workout.reveal_cloze(self.peeking or self.round.phase == "correct")

    def phones_visible(self):
        return (self.practice_mode != "dictation" or self.study.setting("mask") != "hideAll"
                or self.peeking or self.study.setting("dictation_show_phonetics"))

    def show_ime_hint(self):
        if self.round and self.round.phase == "typing":
            self.feedback = "请切换至英文输入法"
            self.workout.status.setText(self.feedback)

    def type_letter(self, text):
        if not self.round:
            return
        outcome, pair = self.round.input(text)
        if outcome == "ime":
            self.show_ime_hint()
        elif outcome == "typing":
            if self.study.setting("key_sound"):
                self.sfx.click()
            self.feedback = ""
            self.render_typing()
        elif outcome in {"wrong", "correct"}:
            self.feedback = "拼写正确" if outcome == "correct" else "按键有误，稍后请重输整词"
            if pair:
                if self.study.setting("error_sound"):
                    self.sfx.wrong()
            elif self.study.setting("key_sound"):
                self.sfx.correct()
            self.render_typing()
            self.record_typing(outcome, pair)
            if pair:
                self.refresh_chapter()
                if self.practice_mode == "dictation":
                    self.workout.similarity.update(self.round.current)
            self.round_timer.start(WRONG_DELAY if pair else CORRECT_DELAY)

    def backspace(self):
        if self.round:
            self.resume_typing()
            self.round.backspace()
            self.render_typing()

    def after_letter(self):
        if self.round.phase == "wrong":
            self.round.retry()
            self.feedback = "请重新输入整词"
            self.render_typing()
        elif self.round.phase == "correct":
            self.advance_typing()

    def advance_typing(self, skip=False, *, interactive=True):
        if not self.round or not self.round.current:
            return
        self.round_timer.stop()
        self.round.advance(skip)
        self.record_typing()
        self.refresh_chapter()
        self.new_typing_word(interactive)

    def retry_wrong(self):
        if self.round and self.round.wrong_words:
            self.begin_typing(self.round.wrong_words, wrong_only=True)

    def showEvent(self, event):
        super().showEvent(event)
        window = self.window()
        if window is not self.active_window:
            if self.active_window is not None:
                self.active_window.removeEventFilter(self)
            self.active_window = window
            window.installEventFilter(self)
        restored = self.restore_active_book()
        if self.tabs.currentIndex() == 0:
            if self.isActiveWindow():
                self.resume_typing()
            if not restored:
                self.maybe_speak()

    def hideEvent(self, event):
        self.pause_typing()
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.active_window and self.isVisible() and self.tabs.currentIndex() == 0:
            if event.type() == QEvent.Type.WindowDeactivate:
                self.pause_typing()
            elif event.type() == QEvent.Type.WindowActivate:
                self.resume_typing()
        return super().eventFilter(watched, event)

    def resume_typing(self):
        if self.round:
            self.round.resume()
            if self.round.current and self.isVisible() and self.tabs.currentIndex() == 0:
                self.speed_timer.start()

    def pause_typing(self):
        self.round_timer.stop()
        self.speed_timer.stop()
        if self.round:
            self.round.pause()
            if self.round.phase == "wrong":
                self.round.retry()
                self.render_typing()
            elif self.round.phase == "correct":
                self.advance_typing(interactive=False)
            self.record_typing()
        self.audio.stop()
        self.sfx.stop()
        self.set_peek(False)

    def load_for_edit(self, row, _):
        if row < 0:
            return
        self.editing = self.rows[row]
        values = self.book.items[self.editing]
        self.edit_term.setText(values["term"])
        self.edit_meaning.setText(values["meaning"])
        self.edit_tags.setText(tags_to_input(values.get("tags", [])))
        self.editor_similarity.update(values)

    def clear_edit(self):
        self.editing = None
        self.edit_term.clear()
        self.edit_meaning.clear()
        self.edit_tags.clear()
        self.editor_similarity.update(None)

    def add_word(self):
        if self.attempt(lambda: self.book.edit(self.edit_term.text(), self.edit_meaning.text(), self.editing,
                                               tags=tags_from_input(self.edit_tags.text()))):
            self.refresh_wordbook()
            self.clear_edit()

    def add_selected_text(self, text):
        added = self.book.merge([{"term": text}])
        self.refresh_wordbook()
        return added

    def delete_word(self):
        index = self.list.currentRow()
        if index >= 0:
            key = self.rows[index]
            if choose(self, f"删除词卡「{self.book.items[key]['term']}」？", "我的单词本"):
                if self.attempt(lambda: self.book.remove(key)):
                    self.refresh_wordbook()
                    self.clear_edit()

    def import_words(self):
        filename, _ = QFileDialog.getOpenFileName(self, "导入 UTF-8 词表", "", "词表 (*.txt *.tsv *.csv *.json)")
        if not filename:
            return

        def load():
            path = Path(filename)
            if path.suffix.lower() == ".json":
                with path.open("rb") as file:
                    rows = read_dictionary_bytes(file.read(MAX_DICT_BYTES + 1))
                dictionary_words(rows)
                if isinstance(rows, dict):
                    rows = rows["vocabulary"]
            else:
                with path.open("rb") as file:
                    data = file.read(MAX_DICT_BYTES + 1)
                if len(data) > MAX_DICT_BYTES:
                    raise ValueError("词表文件超过 12 MiB。")
                delimiter = "," if path.suffix.lower() == ".csv" else "\t"
                rows = delimited_words(data.decode("utf-8-sig"), delimiter)
            count = self.book.merge(rows)
            self.refresh_wordbook()
            QMessageBox.information(self, "导入词表", f"新增 {count} 个词，已有词卡的复习进度保留。")

        self.attempt(load)

    def export_words(self):
        filename, _ = QFileDialog.getSaveFileName(self, "导出词表", "单词本.tsv", "TSV (*.tsv)")
        if not filename:
            return

        def export():
            with open(filename, "w", encoding="utf-8-sig", newline="") as file:
                csv.writer(file, delimiter="\t").writerows([row.get(key, "") for key in WORD_FIELDS] for row in self.book.items.values())

        self.attempt(export)

    def export_study_words(self, format_name, rows=None):
        paper = (self.library_paper if self.tabs.currentIndex() == 1 else self.practice_paper).currentData()
        if rows is None:
            if self.tabs.currentIndex() == 1:
                rows = [self.book.items[key] for key in self.rows]
            else:
                rows = [row for row in self.book.items.values() if self.from_paper(row, paper)]
        if not rows:
            QMessageBox.information(self, "导出词汇", "当前范围没有可导出的词。")
            return
        extension = "TSV (*.tsv)" if format_name == "tsv" else "Markdown (*.md)"
        filename, _ = QFileDialog.getSaveFileName(self, "导出词汇", f"verba-folio-words.{format_name}", extension)
        if filename:
            self.attempt(lambda: Path(filename).write_text(word_export(
                [project_word(self.study.data, row) for row in rows], format_name, paper or ""), encoding="utf-8"))

    def attempt(self, work):
        try:
            work()
            return True
        except Exception as error:
            QMessageBox.warning(self, "单词本", str(error))
            return False
