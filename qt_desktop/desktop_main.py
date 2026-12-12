from pathlib import Path
from datetime import datetime
from functools import wraps
from random import choice
import csv
import os
import sys
import threading
import time

from PySide6.QtCore import QEvent, QLockFile, QSize, QThreadPool, QTimer, Qt, QUrl, Slot
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase, QIcon, QKeySequence, QRawFont, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication, QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QScrollArea, QSlider, QTextEdit,
    QSizePolicy, QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

from practice import Audio, Practice, QuestionDetail
from esq import ESQPackage, JsonPaperPackage
from cloud_sync import (build_sync_payload, cloud_profile, cloud_target, export_local_backup, import_local_backup,
                        is_encrypted_backup, loaded_web_records, review_mastery, set_review_mastery, sync_digest, web_records_path,
                        apply_remote_payload, pull_remote, push_remote, SyncGate, validate_cloud_config)
from onboarding import WelcomeGuide, guide_pending, mark_guide_seen
from sync_help import SyncHelp, WEB_SYNC_URL
from ambient_audio import AmbientAudio, PRESETS as AMBIENT_PRESETS
from command_palette import Command, CommandPalette
from focus_timer import FocusDialog
from assistant import AssistantMiniPopup, AssistantPanel, ChatStore, protect
from runtime import ASSETS, Content, EXAMS, StudyAPI, exam_of, paper_title, profile_path, read_json, section_title, write_json
from ui import (AppStyle, ChoiceBox, reading_scale_choice, FONT_OPTIONS, Job, THEME_PRESETS, box, button, choose, divider, highlight_column,
                label, menu_button, metric_strip, navigation_icon, opened_file, reader, resolved_fonts, scroll_body,
                set_rows, stylesheet, table, theme_colors, toolbar)
from tools_dialogs import CloudSyncDialog, LanDialog, UpdateDialog
from study_plans import MockSetup, StudyReport, TodayPage, coach_snapshot
from study_tools import mistake_export
from updater import VERSION
from vocabulary import VocabularyPage, WordBook


def safe(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except Exception as error:
            QMessageBox.warning(self, "素笺研习", str(error))
    return wrapper


def accuracy(raw):
    return "—" if raw is None else f"{raw:.1%}"


class Papers(QWidget):
    PAGE_SIZE = 7

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.listening = False
        self.source = []
        self.rows = []
        self.page = 0
        self.visible_rows = []
        self.listening_states = {}
        self.row_actions = []
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        scroller, body = scroll_body()
        shell.addWidget(scroller)
        header, intro = box("Flat", 0, 5)
        self.heading = label("真题文库", "Title")
        intro.addWidget(self.heading)
        self.subtitle = label("打开一套真题练习，或按分区限时模考。", "Muted")
        intro.addWidget(self.subtitle)
        body.addWidget(header)

        self.gate, gate_body = box("FocusPanel", 22, 11)
        self.gate_title = label("下载真题资料", "FocusTitle")
        gate_body.addWidget(self.gate_title)
        download_mib = self.window.content.bank_download_bytes() / (1024 * 1024)
        self.gate_caption = label(f"首次做题从 GitHub 下载题库，约 {download_mib:.0f} MiB。", "Muted")
        gate_body.addWidget(self.gate_caption)
        self.progress = QProgressBar()
        self.progress.setAccessibleName("题库下载进度")
        self.progress.setVisible(False)
        gate_body.addWidget(self.progress)
        self.download = button("下载题库", self.window.prepare, "Primary")
        self.local_archive = button("选择本地素材包", self.window.choose_archive)
        gate_body.addLayout(toolbar(self.download, self.local_archive, button("导入 ESQ", self.window.choose_esq),
                                    button("导入试卷 JSON / TXT", self.window.choose_json_paper), None))
        body.addWidget(self.gate)

        self.library, sheet = box("Flat", 0, 12)
        self.library.setVisible(False)
        self.year = ChoiceBox()
        self.year.setAccessibleName("年份")
        self.variant = ChoiceBox()
        self.variant.setAccessibleName("考研卷别")
        self.variant.addItem("全部卷别", "")
        for name, key in (("英语一", "1"), ("英语二", "2"), ("早年统考", "historical")):
            self.variant.addItem(name, key)
        self.progress_filter = ChoiceBox()
        self.progress_filter.setAccessibleName("做题进度")
        for text, key in (("全部进度", ""), ("未开始", "not_started"), ("进行中", "in_progress"), ("已交卷", "done")):
            self.progress_filter.addItem(text, key)
        self.search = QLineEdit(placeholderText="搜索试卷名称")
        self.search.setAccessibleName("搜索试卷")
        self.hits = label("", "Muted")
        self.hits.setWordWrap(False)
        self.passage = button("随机篇目", self.open_passage, "Primary")
        self.import_menu = menu_button("导入试卷", (("导入 ESQ 题库", window.choose_esq), ("导入试卷 JSON / TXT", window.choose_json_paper),
                                                    ("选择本地素材包", window.choose_archive)))
        filters = toolbar(self.year, self.variant, self.progress_filter, self.search, self.passage, self.import_menu)
        filters.setStretch(3, 1)
        sheet.addLayout(filters)
        self.table = table(["试卷名称", "年份", "录音缓存", "练习进度", "操作", "更多"])
        self.table.setAccessibleName("试卷列表")
        header_view = self.table.horizontalHeader()
        header_view.setStretchLastSection(False)
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate((84, 90, 106, 100, 74), 1):
            self.table.setColumnWidth(column, width)
        self.table.setMinimumHeight(150)
        self.table.cellActivated.connect(lambda index, _: self.open_selected(False, self.visible_rows[index]))
        sheet.addWidget(self.table, 1)
        self.previous_page = button("← 上一页", lambda: self.show_page(self.page - 1))
        self.next_page = button("下一页 →", lambda: self.show_page(self.page + 1))
        sheet.addLayout(toolbar(self.hits, None, self.previous_page, self.next_page))
        sheet.addStretch(1)
        body.addWidget(self.library, 1)
        body.addStretch(0)
        self.year.currentIndexChanged.connect(lambda _: self.filter())
        self.variant.currentIndexChanged.connect(lambda _: self.filter())
        self.progress_filter.currentIndexChanged.connect(lambda _: self.filter())
        self.search.textChanged.connect(lambda _: self.filter())

    @safe
    def reload(self, listening=False, reset=True):
        reset_page = reset or listening != self.listening
        self.listening = listening
        self.heading.setText("听音辨微" if listening else "真题文库")
        self.subtitle.setText("选择一套录音，按篇目练习或复盘。" if listening else "打开一套真题练习，或按分区限时模考。")
        self.table.setColumnHidden(2, not listening)
        self.table.setColumnHidden(5, listening)
        self.passage.setText("随机选卷" if listening else "随机篇目")
        self.import_menu.setVisible(not listening)
        custom = self.window.exam == "esq"
        active = self.window.api.client is not None and (custom or self.window.api.public_ready)
        self.gate_title.setText("导入自定义题库" if custom else "下载真题资料")
        self.download.setVisible(not custom)
        self.local_archive.setVisible(not custom)
        if custom and not active:
            self.gate_caption.setText("选择 ESQ 1.0 或 1.1 题库后，可直接开始练习。")
        elif not active and not self.window.job:
            mib = self.window.content.bank_download_bytes() / (1024 * 1024)
            self.gate_caption.setText(f"首次做题从 GitHub 下载题库，约 {mib:.0f} MiB。")
        self.gate.setVisible(not active)
        self.library.setVisible(active)
        if not active:
            return
        chosen = self.year.currentData() if not reset else None
        exam = self.window.exam
        self.source = self.window.api.request("papers", params={"exam": exam})["papers"]
        self.listening_states = {}
        if listening:
            saved = self.window.prefs.get("listening_sessions") or {}
            for row in self.source:
                key = row["paper_key"]
                if key in saved and self.window.content.audio_available(row.get("audio_path")):
                    attempt = self.saved_listening(key, saved[key])
                    if attempt:
                        current = attempt["session"]
                        answered = sum(bool(value) for value in current.get("answers", {}).values())
                        self.listening_states[key] = ("done" if current.get("submitted_at") else "in_progress", answered)
        self.variant.setVisible(exam == "kaoyan")
        self.year.blockSignals(True)
        self.year.clear()
        self.year.addItem("全部年份", None)
        for year in sorted({row["year"] for row in self.source}, reverse=True):
            self.year.addItem(str(year) + " 年", year)
        self.year.setCurrentIndex(max(0, self.year.findData(chosen)))
        self.year.blockSignals(False)
        self.filter(reset_page)

    def state(self, row):
        if self.listening:
            return self.listening_states.get(row["paper_key"], ("not_started", 0))
        return row.get("status", "not_started"), row.get("active_answered", 0)

    def filter(self, reset_page=True):
        if self.window.api.client is None:
            return
        year = self.year.currentData()
        status = self.progress_filter.currentData()
        kind = self.variant.currentData() if self.window.exam == "kaoyan" else ""
        query = self.search.text().strip().casefold()
        found = []
        for item in self.source:
            if self.listening and not self.window.content.audio_available(item.get("audio_path")):
                continue
            key, title = item["paper_key"], paper_title(item)
            state, _ = self.state(item)
            if year and item["year"] != year:
                continue
            if status and state != status:
                continue
            if kind and not key.endswith("-" + kind):
                continue
            if query and query not in (key + title + (item.get("custom_bank") or "")).casefold():
                continue
            found.append(item)
        self.rows = found
        self.show_page(0 if reset_page else self.page)

    def show_page(self, index):
        pages = max(1, (len(self.rows) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.page = min(max(0, index), pages - 1)
        start = self.page * self.PAGE_SIZE
        self.visible_rows = self.rows[start:start + self.PAGE_SIZE]
        self.hits.setText(f"共 {len(self.rows)} 套试卷 · 第 {self.page + 1} / {pages} 页" if self.rows else "没有符合条件的试卷")
        self.previous_page.setEnabled(self.page > 0)
        self.next_page.setEnabled(self.page + 1 < pages)
        self.passage.setEnabled(bool(self.rows))
        records = []
        for row in self.visible_rows:
            state, answered = self.state(row)
            progress = f"进行中 · {answered} 题" if state == "in_progress" else "已交卷" if state == "done" else "未开始"
            month = int(row.get("month") or 0)
            date = f"{row['year']}.{month:02d}" if month else str(row["year"])
            cached = "已缓存" if self.window.content.audio_path(row.get("audio_path")) else "未缓存"
            records.append((paper_title(row), date, cached, progress, "", ""))
        self.table.setRowCount(0)
        set_rows(self.table, records)
        row_height = self.table.verticalHeader().defaultSectionSize()
        self.table.setFixedHeight(max(150, len(records) * row_height + self.table.horizontalHeader().sizeHint().height() + 17))
        self.row_actions = []
        for index, row in enumerate(self.visible_rows):
            state, _ = self.state(row)
            action = button("继续练习" if state == "in_progress" else "开始练习",
                            lambda selected=row: self.open_selected(False, selected), "Quiet")
            action.setAccessibleName(f"{action.text()} · {paper_title(row)}")
            self.row_actions.append(action)
            self.table.setCellWidget(index, 4, action)
            if not self.listening:
                can_listen = self.window.content.audio_available(row.get("audio_path"))
                restarting = (lambda selected=row: self.open_selected(True, selected)) if state != "not_started" else None
                more = menu_button("更多", (("限时模考", lambda selected=row: self.open_mock(selected)),
                                         ("听力专项", (lambda selected=row: self.open_audio(selected)) if can_listen else None),
                                         ("重新练习", restarting)), "Quiet")
                more.setAccessibleName(f"更多操作 · {paper_title(row)}")
                self.table.setCellWidget(index, 5, more)

    @safe
    def open_mock(self, row):
        payload = self.window.api.request(f"papers/{row['paper_key']}")
        setup = MockSetup(self, payload["paper"], payload["questions"])
        if not setup.exec():
            return
        data = {"paper_key": row["paper_key"], "limits": setup.limits()}
        session = self.window.api.request("sessions/mock", "POST", data=data)
        if session["resumed"]:
            prompt = QMessageBox(QMessageBox.Icon.Question, "续做模考", "这套卷还有一场未交卷的模考。", parent=self)
            resume = prompt.addButton("继续现有模考", QMessageBox.ButtonRole.AcceptRole)
            restart = prompt.addButton("按新时限开始", QMessageBox.ButtonRole.ActionRole)
            prompt.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            prompt.setDefaultButton(resume)
            prompt.exec()
            if prompt.clickedButton() == restart:
                session = self.window.api.request("sessions/mock", "POST", data={**data, "restart": True})
            elif prompt.clickedButton() != resume:
                return
        self.window.practice(session["session_id"])

    @safe
    def open_passage(self):
        if not self.rows:
            return
        if self.listening:
            self.open_audio(choice(self.rows))
            return
        names = {"阅读理解": "reading", "完形填空" if self.window.exam == "kaoyan" else "选词填空": "cloze",
                 "新题型" if self.window.exam == "kaoyan" else "段落匹配": "matching"}
        label_text, confirmed = QInputDialog.getItem(self, "随机篇目", f"从筛选出的 {len(self.rows)} 套试卷中抽一篇完整材料",
                                                     list(names), 0, False)
        if not confirmed:
            return
        payload = {"paper_keys": [row["paper_key"] for row in self.rows], "kind": names[label_text]}
        response = self.window.api.request("sessions/passage", "POST", data=payload)
        if response["resumed"]:
            prompt = QMessageBox(QMessageBox.Icon.Question, "继续篇目练习", "已有一篇还未交卷。", parent=self)
            resume = prompt.addButton("继续练习", QMessageBox.ButtonRole.AcceptRole)
            redraw = prompt.addButton("另抽一篇", QMessageBox.ButtonRole.ActionRole)
            prompt.addButton(QMessageBox.StandardButton.Cancel)
            prompt.setDefaultButton(resume)
            prompt.exec()
            if prompt.clickedButton() == redraw:
                response = self.window.api.request("sessions/passage", "POST", data={**payload, "redraw": True})
            elif prompt.clickedButton() != resume:
                return
        self.window.practice(response["session_id"])

    @safe
    def open_selected(self, restart, row):
        if self.listening:
            self.open_audio(row)
            return
        if restart and not choose(self, "开始一份新练习？已有成绩会保留。"):
            return
        response = self.window.api.request("sessions", "POST", params={"paper_key": row["paper_key"], "restart": str(restart).lower()})
        self.window.practice(response["session_id"])

    @safe
    def open_audio(self, row):
        if not self.window.content.audio_available(row.get("audio_path")):
            return
        key = row["paper_key"]
        runs = self.window.prefs.setdefault("listening_sessions", {})
        previous = runs.get(key)
        current = self.saved_listening(key, previous) if previous else None
        if current and (not current["session"].get("submitted_at")
                        or not choose(self, "上次听力已交卷。开始新练习？选择「否」回看上次结果。")):
            self.window.practice(previous)
            return
        paper = self.window.api.request(f"papers/{key}")
        ids = [question["uid"] for question in paper["questions"] if question["section"] == "listening"]
        if not ids:
            raise RuntimeError("该套暂无听力题。")
        session = self.window.api.request("sessions/redo", "POST", data={"uids": ids, "mode": "redo"})
        runs[key] = session["session_id"]
        self.window.save_prefs()
        self.window.practice(session["session_id"])

    def saved_listening(self, key, session_id):
        try:
            current = self.window.api.request(f"sessions/{session_id}")
        except RuntimeError as error:
            if "不存在" not in str(error):
                raise
            return None
        if (current["session"]["paper_key"] == key and current["questions"]
                and all(q["section"] == "listening" for q in current["questions"])):
            return current
        return None


class Review(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 26)
        layout.setSpacing(13)
        layout.addWidget(label("错题拾遗", "Title"))
        layout.addWidget(label("查看练习记录，按题型筛选重做。", "Muted"))
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.boards = []
        definitions = (
            ("错题本", ["题目", "题型", "来源", "错次数", "状态", "操作"]),
            ("收藏", ["题目", "题型", "来源", "收藏时间", "操作"]),
            ("我的标记", ["选中文字", "试卷", "题型", "标记时间"]),
            ("练习历史", ["试卷", "模式", "交卷时间", "正确", "错误", "正确率", "操作"]),
        )
        self.section = ChoiceBox()
        self.section.setAccessibleName("错题题型")
        self.kind = ChoiceBox()
        self.kind.setAccessibleName("记录类型")
        for text, key in (("全部", "all"), ("错题", "wrong"), ("收藏", "favorite")):
            self.kind.addItem(text, key)
        self.kind.setCurrentIndex(1)
        self.paper_filter = ChoiceBox()
        self.paper_filter.setAccessibleName("试卷筛选")
        self.paper_filter.setMaximumWidth(190)
        self.pending = QCheckBox("只看未掌握")
        self.pending.setChecked(True)
        self.wrong_order = ChoiceBox()
        self.wrong_order.setAccessibleName("错题排序")
        self.wrong_order.addItem("按最近出错", False)
        self.wrong_order.addItem("高频错题优先", True)
        self.summary = []
        for index, (title, columns) in enumerate(definitions):
            page, body = box("Flat", 0, 11)
            body.setContentsMargins(0, 14, 0, 0)
            data = table(columns)
            data.setAccessibleName(title)
            data.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            data.horizontalHeader().setStretchLastSection(False)
            data.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            for col, caption in enumerate(columns[1:], 1):
                data.setColumnWidth(col, {"来源": 135, "交卷时间": 155, "收藏时间": 155, "标记时间": 146,
                                          "错次数": 62, "状态": 75, "错": 54, "正确": 56, "错误": 56}.get(caption, 85))
            summary = label("", "Muted")
            self.summary.append(summary)
            search = QLineEdit(placeholderText="搜索题目、试卷或者文本")
            search.setAccessibleName(f"搜索{title}")
            actions = []
            if index == 0:
                filters = toolbar(self.kind, self.paper_filter, self.section, search, self.pending)
                filters.setStretch(3, 1)
                body.addLayout(filters)
                actions = [self.wrong_order, button("重做当前错题", lambda: self.redo(True), "Primary"),
                           button("重做选中", lambda: self.redo(False)), button("设为已掌握", lambda: self.mark_selected(True)),
                           button("恢复", lambda: self.mark_selected(False)), button("导出 Markdown", self.export_wrong)]
            else:
                body.addWidget(search)
            if index == 1:
                actions += [button("重做选中", lambda: self.redo(False), "Primary"), button("取消选中收藏", self.remove_favorite)]
            if index == 2:
                actions += [button("加入单词本", self.mark_words), button("导出标记", self.export_marks), button("删除选中", self.delete_marks)]
            body.addWidget(data, 1)
            body.addLayout(toolbar(summary, None, *actions))
            self.tabs.addTab(page, title)
            self.boards.append((data, search))
            search.textChanged.connect(lambda _: self.filter())
            if index == 2:
                data.cellActivated.connect(lambda *_: self.copy_mark())
            else:
                data.cellActivated.connect(lambda row, _: self.open_row(row))
                data.cellClicked.connect(lambda row, col, action=len(columns) - 1:
                                         self.open_row(row) if col == action else None)
        self.tabs.currentChanged.connect(lambda _: self.reload())
        self.section.currentIndexChanged.connect(lambda _: self.filter())
        self.pending.toggled.connect(lambda _: self.filter())
        self.wrong_order.currentIndexChanged.connect(lambda _: self.filter())
        self.kind.currentIndexChanged.connect(lambda _: self.filter())
        self.paper_filter.currentIndexChanged.connect(lambda _: self.filter())

    @safe
    def reload(self):
        if not self.window.require_bank(False):
            for board, _ in self.boards:
                board.setRowCount(0)
            self.summary[self.tabs.currentIndex()].setText("下载题库后即可打开复习记录。")
            self.rows = []
            return
        exam = self.window.exam
        selected = self.section.currentData()
        sections = {"cloze": "完形", "reading1": "阅读理解", "matching": "新题型"} if exam == "kaoyan" else {"listening": "听力", "reading": "阅读"}
        self.section.blockSignals(True)
        self.section.clear()
        self.section.addItem("全部题型", "")
        for key, value in sections.items():
            self.section.addItem(value, key)
        self.section.setCurrentIndex(max(0, self.section.findData(selected)))
        self.section.blockSignals(False)
        index = self.tabs.currentIndex()
        route, field = (("review/wrong", "wrong"), ("review/favorites", "favorites"),
                        ("marks/all", "marks"), ("history?limit=1000", "history"))[index]
        self.source = [row for row in self.window.api.request(route)[field] if exam_of(row) == exam]
        if index == 0:
            wrong = {row["uid"]: {**row, "wrong": True} for row in self.source}
            records = loaded_web_records(self.window)
            for attempt in records["attempts"]:
                uid = attempt["uid"]
                if exam != "esq" or not uid.startswith("custom-") or attempt["is_correct"] or uid in wrong:
                    continue
                try:
                    detail = self.window.api.request(f"questions/{uid}")
                except RuntimeError:
                    continue
                wrong[uid] = {**detail, "wrong": True, "wrong_count": 1, "resolved": False}
            mastered = review_mastery(self.window, wrong.values())
            for uid, row in wrong.items():
                row["resolved"] = mastered.get(uid, row.get("resolved", False))
            favorites = {row["uid"]: row for row in self.window.api.request("review/favorites")["favorites"] if exam_of(row) == exam}
            self.source = [{**row, "favorite": uid in favorites} for uid, row in wrong.items()]
            self.source.extend({**row, "favorite": True} for uid, row in favorites.items() if uid not in wrong)
            selected_paper = self.paper_filter.currentData()
            self.paper_filter.blockSignals(True)
            self.paper_filter.clear()
            self.paper_filter.addItem("全部试卷", "")
            papers = {row["paper_key"]: paper_title(row) for row in self.source}
            for key, name in sorted(papers.items(), key=lambda pair: (pair[1], pair[0])):
                self.paper_filter.addItem(name, key)
            self.paper_filter.setCurrentIndex(max(0, self.paper_filter.findData(selected_paper)))
            self.paper_filter.blockSignals(False)
        self.filter()

    def filter(self):
        if self.window.api.client is None or not hasattr(self, "source"):
            return
        index = self.tabs.currentIndex()
        board, search = self.boards[index]
        text = search.text().strip().casefold()
        section = self.section.currentData() if index == 0 else ""
        found = []
        output = []
        rows = sorted(self.source, key=lambda row: -row.get("wrong_count", 0)) if index == 0 and self.wrong_order.currentData() else self.source
        for row in rows:
            if index == 0:
                kind = self.kind.currentData()
                paper = self.paper_filter.currentData()
                if ((kind == "wrong" and not row.get("wrong")) or (kind == "favorite" and not row.get("favorite"))
                        or (paper and row.get("paper_key") != paper) or (self.pending.isChecked() and row.get("resolved")
                        and (kind == "wrong" or not row.get("favorite")))):
                    continue
            if section:
                category = row.get("section")
                match = category == section or (section == "reading" and category in {"cloze", "matching", "reading1", "reading2"})
                if not match:
                    continue
            caption = (row.get("preview") or row.get("stem") or f"第 {row.get('q_no', '—')} 题").replace("\n", " ")
            name = paper_title(row)
            if text and text not in " ".join((name, caption, row.get("text") or "", section_title(row))).casefold():
                continue
            found.append(row)
            if index == 0:
                output.append((caption, section_title(row), name, row.get("wrong_count", "—"),
                               "已掌握" if row.get("resolved") else "待重做" if row.get("wrong") else "收藏", "查看详情"))
            elif index == 1:
                output.append((caption, section_title(row), name, row.get("created_at", "—"), "查看详情"))
            elif index == 2:
                output.append((row.get("text"), name, section_title(row), row.get("created_at", "")[:16].replace("T", " ")))
            else:
                mode = {"full": "整卷", "redo": "专项练习", "wrong_redo": "错题重做", "passage": "篇目练习",
                        "mock": "限时模考"}.get(row.get("mode"), "练习")
                output.append((name, mode, row.get("submitted_at"), row.get("correct"), row.get("wrong"),
                               accuracy(row.get("accuracy")), "查看结果"))
        self.rows = found
        set_rows(board, output)
        if index != 2:
            highlight_column(board, board.columnCount() - 1)
        self.summary[index].setText(f"显示 {len(found)} 条 · 共 {len(self.source)} 条")

    def selected(self):
        board = self.boards[self.tabs.currentIndex()][0]
        indices = sorted({item.row() for item in board.selectedItems()})
        return [self.rows[i] for i in indices if 0 <= i < len(self.rows)]

    @safe
    def open_row(self, index):
        if not 0 <= index < len(self.rows):
            return
        row = self.rows[index]
        if self.tabs.currentIndex() == 3:
            self.window.practice(row["id"])
        else:
            params = {"session": row["session_id"]} if row.get("session_id") else None
            item = {**row, **self.window.api.request(f"questions/{row['uid']}", params=params)}
            QuestionDetail(self, self.window.api, item, assistant=self.window.show_assistant).exec()
            self.reload()

    @safe
    def redo(self, all_rows):
        rows = self.rows if all_rows else self.selected()
        if all_rows and self.tabs.currentIndex() == 0:
            rows = [row for row in rows if row.get("wrong") and row.get("has_answer")]
        if not rows:
            QMessageBox.information(self, "复习空间", "先选择题目再开始练习。")
            return
        mode = "wrong_redo" if self.tabs.currentIndex() == 0 else "redo"
        result = self.window.api.request("sessions/redo", "POST", data={"uids": [row["uid"] for row in rows], "mode": mode})
        self.window.practice(result["session_id"])

    @safe
    def mark_selected(self, resolved):
        for row in self.selected():
            if row.get("wrong"):
                set_review_mastery(self.window, row["uid"], resolved)
        self.reload()

    @safe
    def export_wrong(self):
        if not self.rows:
            return
        filename, _ = QFileDialog.getSaveFileName(self, "导出错题整理稿", "错题整理稿.md", "Markdown (*.md)")
        if filename:
            rows = [{**self.window.api.request(f"questions/{row['uid']}"), "paper_title": paper_title(row)} for row in self.rows]
            Path(filename).write_text(mistake_export(rows), encoding="utf-8")

    @safe
    def remove_favorite(self):
        for row in self.selected():
            self.window.api.request(f"favorites/{row['uid']}", "DELETE")
        self.reload()

    @safe
    def delete_marks(self):
        selected = self.selected()
        if selected and choose(self, f"删除选中的 {len(selected)} 条标记？"):
            for row in selected:
                self.window.api.request(f"marks/{row['id']}", "DELETE")
            self.reload()

    @safe
    def export_marks(self):
        filename, _ = QFileDialog.getSaveFileName(self, "导出标记", "标记记录.csv", "CSV (*.csv);;生词文本 (*.txt)")
        if not filename:
            return
        if filename.lower().endswith(".txt"):
            values = dict.fromkeys(row["text"] for row in self.rows if row.get("text"))
            Path(filename).write_text("\n".join(values), encoding="utf-8")
        else:
            with open(filename, "w", encoding="utf-8-sig", newline="") as file:
                out = csv.writer(file)
                out.writerow(["标记", "试卷", "题型", "时间"])
                out.writerows((row.get("text"), paper_title(row), section_title(row), row.get("created_at")) for row in self.rows)

    def copy_mark(self):
        rows = self.selected()
        if rows:
            QApplication.clipboard().setText(rows[0]["text"])
            self.summary[2].setText("已复制选中文本。")

    @safe
    def mark_words(self):
        count = self.window.book.merge([{"term": row["text"]} for row in self.selected()])
        self.summary[2].setText(f"已向单词本添加 {count} 个词语。")


class Report(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 26)
        layout.setSpacing(12)
        layout.addWidget(label("题库总览", "Title"))
        layout.addWidget(label("查看收录情况与客观题参考答案覆盖率。", "Muted"))
        metrics, self.metrics = metric_strip(("收录试卷", "收录题目", "客观题答案覆盖率"))
        layout.addLayout(metrics)
        self.evidence = label("", "Muted")
        layout.addWidget(self.evidence)
        self.status_filter = ChoiceBox()
        self.status_filter.setAccessibleName("核查状态")
        for caption in ("全部状态", "待核查", "有核查记录", "已收录"):
            self.status_filter.addItem(caption, caption if caption != "全部状态" else "")
        self.status_filter.currentIndexChanged.connect(self.render_coverage)
        layout.addLayout(toolbar(label("逐套收录与核查明细", "Heading"), None, self.status_filter,
                                 button("刷新统计", self.reload)))
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        self.coverage_rows = []
        self.filtered_coverage = []
        self.coverage = table(["试卷", "题目数量", "答案覆盖率", "核查状态", "操作"])
        self.coverage.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.coverage.horizontalHeader().setStretchLastSection(False)
        tabs.addTab(self.coverage, "逐套收录")
        self.coverage.cellActivated.connect(lambda row, _: self.open_detail(row))
        self.coverage.cellClicked.connect(lambda row, col: self.open_detail(row) if col == 4 else None)
        self.issues = table(["试卷", "题型", "级别", "核查说明"])
        self.issues.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tabs.addTab(self.issues, "导入与核查")

    @safe
    def reload(self):
        if not self.window.require_bank(False):
            self.evidence.setText("下载题库后可查看导入报告。")
            self.evidence.show()
            for metric in self.metrics:
                metric.setText("—")
            self.coverage_rows = []
            self.render_coverage()
            self.issues.setRowCount(0)
            return
        report = self.window.api.request("report", params={"exam": self.window.exam})
        summary = report.get("summary") or {}
        obj = summary.get("objective") or {}
        count = obj.get("questions") or 0
        covered = (obj.get("with_answers") or 0) / count if count else None
        for control, value in zip(self.metrics, (f"{summary.get('papers', 0):,} 套",
                                                 f"{summary.get('questions', 0):,} 道", accuracy(covered))):
            control.setText(value)
        status_names = {"external_agree": "外部资料一致", "disputed_resolved": "有分歧·已复核",
                        "disputed_unresolved": "有分歧·待裁定", "source_only": "仅来源答案", "manual": "已人工校正"}
        checks = report.get("answer_checks") or {}
        self.evidence.setText("  ·  ".join(f"{name} {checks[key]}" for key, name in status_names.items() if checks.get(key)))
        self.evidence.setVisible(bool(checks))
        issues = report.get("issues") or []
        set_rows(self.issues, [(paper_title(row), section_title(row), row.get("level") or row.get("status"),
                                row.get("message") or row.get("summary")) for row in issues])
        by_paper = {}
        for issue in issues:
            by_paper.setdefault(issue["paper_key"], []).append(issue)
        self.coverage_rows = []
        for paper in report.get("papers", []):
            sections = paper.get("sections", {})
            question_count = sum(info.get("questions", 0) for info in sections.values())
            scorable = [info for key, info in sections.items() if key not in {"writing", "translation"}]
            total = sum(info.get("questions", 0) for info in scorable)
            answers = sum(info.get("answers", 0) for info in scorable)
            related = by_paper.get(paper["paper_key"], [])
            review = paper.get("answer_check_counts") or {}
            pending = review.get("disputed_unresolved") or any(entry.get("level") in {"warn", "error"} for entry in related)
            verified = any(review.get(key) for key in ("external_agree", "disputed_resolved", "manual"))
            state = "待核查" if pending else "有核查记录" if verified else "已收录"
            fields = (paper_title(paper), question_count, accuracy(answers / total if total else None), state, "查看详情")
            self.coverage_rows.append((fields, paper, related))
        self.render_coverage()

    def render_coverage(self, _=0):
        state = self.status_filter.currentData()
        self.filtered_coverage = [row for row in self.coverage_rows if not state or row[0][3] == state]
        set_rows(self.coverage, [row[0] for row in self.filtered_coverage])
        highlight_column(self.coverage, 4)

    def open_detail(self, index):
        if not 0 <= index < len(self.filtered_coverage):
            return
        fields, paper, issues = self.filtered_coverage[index]
        dialog = QDialog(self)
        dialog.setWindowTitle("收录与核查详情")
        dialog.resize(580, 400)
        body = QVBoxLayout(dialog)
        body.addWidget(label(fields[0], "Heading"))
        details = reader()
        lines = [f"{section_title({'section': key, 'exam_type': self.window.exam})} · "
                 f"{info.get('questions', 0)} 道题" for key, info in paper.get("sections", {}).items()]
        if paper.get("coverage_note"):
            lines.append(paper["coverage_note"])
        lines.extend(issue.get("message") or issue.get("summary") or "" for issue in issues)
        details.setPlainText("\n".join(filter(None, lines)))
        body.addWidget(details, 1)
        body.addLayout(toolbar(None, button("关闭", dialog.accept)))
        dialog.exec()


class Preferences(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        wrapper = QVBoxLayout(self)
        wrapper.setContentsMargins(30, 26, 30, 26)
        wrapper.setSpacing(12)
        wrapper.addWidget(label("书斋设置", "Title"))
        wrapper.addWidget(label("定制排版字体、主题配色、本地资源与学习记录。", "Muted"))
        self.tabs = QTabWidget()
        wrapper.addWidget(self.tabs, 1)

        general = QScrollArea()
        general.setWidgetResizable(True)
        general.setFrameShape(QFrame.Shape.NoFrame)
        general_inner = QWidget()
        body = QVBoxLayout(general_inner)
        body.setContentsMargins(0, 14, 6, 8)
        body.setSpacing(14)
        general.setWidget(general_inner)

        settings, content = box("Card", 18, 12)
        content.addWidget(label("外观与配色方案", "Heading"))
        self.preset_choice = ChoiceBox()
        self.preset_choice.setAccessibleName("视觉预设")
        for key, spec in THEME_PRESETS.items():
            self.preset_choice.addItem(spec["label"], key)
        self.theme_choice = ChoiceBox()
        self.theme_choice.setAccessibleName("外观主题")
        self.theme_choice.addItem("浅色", "light")
        self.theme_choice.addItem("墨砚暗色", "dark")
        self.theme_choice.addItem("跟随系统", "system")
        self.reading_scale = reading_scale_choice(window.book.study.setting("reading_scale"))
        self.reading_scale.activated.connect(
            lambda _: window.study_action(lambda: window.book.study.set_setting("reading_scale", self.reading_scale.currentData())))
        self.exam_choice = ChoiceBox()
        self.exam_choice.setAccessibleName("考试范围")
        for key, name in EXAMS.items():
            self.exam_choice.addItem(name, key)
        self.pdf_folder = ""
        self.pdf = label("", "Muted")
        pdf_button = button("选择目录…", self.choose_pdf)
        general_rows = (
            ("视觉预设", self.preset_choice),
            ("明暗模式", self.theme_choice),
            ("阅读字号", self.reading_scale),
            ("考试范围", self.exam_choice),
            ("原卷 PDF 目录", pdf_button),
        )
        for idx, (title, control) in enumerate(general_rows):
            control.setFixedWidth(252)
            row_label = label(title)
            row_label.setWordWrap(False)
            content.addLayout(toolbar(row_label, None, control))
            if idx < len(general_rows) - 1:
                content.addWidget(divider())
        content.addWidget(self.pdf)
        body.addWidget(settings)

        font_card, font_body = box("Card", 18, 12)
        font_body.addLayout(toolbar(label("自定义字体搭配", "Heading"), None, button("恢复预设默认", self.reset_fonts, "Quiet")))
        font_roles = (
            ("ui", "界面与选项字体"),
            ("display", "页面标题与大字头"),
            ("reading", "真题阅读与译文"),
            ("mono", "计时数字与代码"),
        )
        self.font_choices = {}
        for idx, (role, caption) in enumerate(font_roles):
            picker = ChoiceBox()
            picker.setAccessibleName(caption)
            picker.setFixedWidth(252)
            picker.addItem("跟随当前预设", "")
            for opt_key, (opt_label, _, _) in FONT_OPTIONS[role].items():
                picker.addItem(opt_label, opt_key)
            picker.currentIndexChanged.connect(lambda _: self._update_preview())
            self.font_choices[role] = picker
            font_body.addLayout(toolbar(label(caption), None, picker))
            if idx < len(font_roles) - 1:
                font_body.addWidget(divider())

        preview_box, preview_layout = box("AudioShelf", 14, 6)
        self.preview_title = label("今日日课 · Oxford Reading Studio", "RowTitle")
        self.preview_reading = label("The pursuit of clarity begins with attentive reading. 拾词温故，慎思笃行。", "")
        self.preview_mono = label("00:45 / 25:00  ·  正确率 92.5%  ·  第 47 题", "MonoLabel")
        preview_layout.addWidget(self.preview_title)
        preview_layout.addWidget(self.preview_reading)
        preview_layout.addWidget(self.preview_mono)
        font_body.addWidget(preview_box)
        body.addWidget(font_card)

        self.preset_choice.currentIndexChanged.connect(lambda _: self._update_preview())
        self.theme_choice.currentIndexChanged.connect(lambda _: self._update_preview())

        self.saved = label("", "Muted")
        body.addLayout(toolbar(self.saved, None, button("保存设置", self.save_general, "Primary")))
        body.addStretch(1)
        self.tabs.addTab(general, "通用")

        local, content = box("Flat", 0, 12)
        content.setContentsMargins(0, 16, 0, 0)
        content.addWidget(label("听力缓存", "Heading"))
        self.cache = label("", "Muted")
        content.addWidget(self.cache)
        content.addLayout(toolbar(button("打开数据目录", lambda: opened_file(window.content.profile)),
                                  button("清除已缓存听力", self.clear_audio), None))
        content.addWidget(divider())
        content.addWidget(label("题库素材", "Heading"))
        content.addLayout(toolbar(button("选择本地素材包", window.choose_archive), button("导入 ESQ 题库", window.choose_esq),
                                  button("打开素材下载页", lambda: QDesktopServices.openUrl(QUrl(
                                      "https://github.com/dkvkvk/verba-folio/releases/tag/cet-content-v1.5.0"))), None))
        self.sources = label("", "Muted")
        content.addWidget(self.sources)
        content.addStretch(1)
        self.tabs.addTab(local, "本地资源")
        backups, content = box("Flat", 0, 11)
        content.setContentsMargins(0, 16, 0, 0)
        content.addWidget(label("学习记录", "Heading"))
        content.addWidget(label("导出练习进度、错题、收藏、笔记、标记和词卡，或通过 GitHub 私密仓库/Gist 与网页版互通。", "Muted"))
        content.addLayout(toolbar(button("导出本地备份 JSON", self.export_backup, "Primary"),
                                  button("加密导出备份 JSON", self.export_encrypted_backup),
                                  button("导入并合并本地备份 JSON", self.import_backup),
                                  button("局域网同步", window.show_lan), None))
        content.addLayout(toolbar(button("云端同步（网页互通）", window.show_cloud_sync, "Primary"),
                                  button("打开网页版「云端互通」↗", lambda: QDesktopServices.openUrl(QUrl(WEB_SYNC_URL))),
                                  button("数据互传帮助", lambda: window.show_sync_help("overview"), "Quiet"), None))
        content.addStretch(1)
        self.tabs.addTab(backups, "备份与同步")
        tools, content = box("Flat", 0, 11)
        content.setContentsMargins(0, 16, 0, 0)
        content.addWidget(label(f"素笺研习 · Verba Folio {VERSION}", "Heading"))
        content.addLayout(toolbar(button("检查更新", window.show_updates, "Primary"),
                                  button("使用指引", window.show_guide), None))
        content.addStretch(1)
        self.tabs.addTab(tools, "关于与更新")

    def _selected_fonts(self):
        return {role: box.currentData() or "" for role, box in self.font_choices.items()}

    def _update_preview(self):
        preset = self.preset_choice.currentData() or "oxford"
        dark = self.window.dark_for_mode(self.theme_choice.currentData())
        fonts = resolved_fonts(preset, self._selected_fonts())
        palette = theme_colors(dark, preset)

        title_font = QFont(fonts["display_families"][0], 12)
        title_font.setFamilies(fonts["display_families"])
        title_font.setPixelSize(17)
        title_font.setWeight(QFont.Weight.Bold)
        self.preview_title.setFont(title_font)

        reading_font = QFont(fonts["reading_families"][0], 11)
        reading_font.setFamilies(fonts["reading_families"])
        reading_font.setPixelSize(15)
        self.preview_reading.setFont(reading_font)

        mono_font = QFont(fonts["mono_families"][0], 10)
        mono_font.setFamilies(fonts["mono_families"])
        mono_font.setPixelSize(12)
        self.preview_mono.setFont(mono_font)

        accent = palette["accent"]
        self.preview_title.setStyleSheet(f"color:{accent};")

    def reset_fonts(self):
        for box_widget in self.font_choices.values():
            box_widget.setCurrentIndex(0)
        self._update_preview()
        self.saved.setText("已恢复跟随预设默认字体，点击「保存设置」生效。")

    def refresh(self):
        preset = self.window.prefs.get("preset", "oxford")
        p_idx = self.preset_choice.findData(preset)
        self.preset_choice.setCurrentIndex(p_idx if p_idx >= 0 else 0)
        self.theme_choice.setCurrentIndex(self.theme_choice.findData(self.window.book.study.setting("theme_mode")))
        self.reading_scale.setCurrentIndex(self.reading_scale.findData(self.window.book.study.setting("reading_scale")))
        self.exam_choice.setCurrentIndex(self.exam_choice.findData(self.window.exam))
        stored_fonts = self.window.prefs.get("fonts") or {}
        for role, box_widget in self.font_choices.items():
            f_idx = box_widget.findData(stored_fonts.get(role) or "")
            box_widget.setCurrentIndex(f_idx if f_idx >= 0 else 0)
        self.pdf_folder = self.window.prefs.get("pdf_folder", "")
        self.pdf.setText(self.pdf_folder or "尚未设置原卷目录")
        self.saved.clear()
        self._update_preview()
        files = self.cached_audio()
        total = sum(file.stat().st_size for file in files)
        self.cache.setText(f"已缓存 {len(files)} 套听力 · {total / 1048576:.1f} MiB")
        configured = read_json(self.window.content.archive_paths, {})
        status = "、".join(dict.fromkeys(Path(path).name for path in configured.values()))
        self.sources.setText(f"已选本地素材包 · {status}" if status else "可选择已下载的 ZIP，程序会按需读取其中的资料。")

    @safe
    def choose_pdf(self):
        path = QFileDialog.getExistingDirectory(self, "选择原卷 PDF 目录", self.pdf_folder)
        if path:
            self.pdf_folder = path
            self.pdf.setText(path)
            self.saved.clear()

    @safe
    def save_general(self):
        mode = self.theme_choice.currentData()
        dark = self.window.dark_for_mode(mode)
        preset = self.preset_choice.currentData() or "oxford"
        fonts = {role: val for role, val in self._selected_fonts().items() if val}
        exam = self.exam_choice.currentData()
        self.window.prefs.update(dark=mode == "dark", preset=preset, fonts=fonts, pdf_folder=self.pdf_folder)
        self.window.book.study.set_setting("theme_mode", mode)
        self.window.apply_appearance(dark=dark, preset=preset, fonts=fonts, save=False)
        if exam != self.window.exam:
            self.window.selector.setCurrentIndex(self.window.selector.findData(exam))
        else:
            self.window.save_prefs()
        self.saved.setText("设置已保存并立即生效。")

    @safe
    def clear_audio(self):
        files = self.cached_audio()
        if files and choose(self, f"清除已缓存的 {len(files)} 套听力？以后可重新下载。"):
            for file in files:
                file.unlink()
            self.refresh()

    def cached_audio(self):
        folder = self.window.content.cache / "audio"
        return [path for path in folder.rglob("*.m4a") if path.relative_to(folder).parts[0] != "esq-assets"]

    @safe
    def export_backup(self):
        filename, _ = QFileDialog.getSaveFileName(self, "导出学习备份", f"verba-folio-backup-{datetime.now():%Y-%m-%d}.json", "备份 (*.json)")
        if not filename:
            return
        export_local_backup(self.window, Path(filename))
        QMessageBox.information(self, "学习记录", "备份已保存。")

    @safe
    def export_encrypted_backup(self):
        phrase, ok = QInputDialog.getText(self, "加密导出备份", "请输入备份加密口令（导入时需同一口令解密）：", QLineEdit.EchoMode.Password)
        if not ok or not phrase:
            return
        filename, _ = QFileDialog.getSaveFileName(self, "加密导出学习备份", f"verba-folio-backup-{datetime.now():%Y-%m-%d}.encrypted.json", "备份 (*.json)")
        if not filename:
            return
        export_local_backup(self.window, Path(filename), passphrase=phrase)
        QMessageBox.information(self, "学习记录", "加密备份已保存（AES-256-GCM）。")

    @safe
    def import_backup(self):
        filename, _ = QFileDialog.getOpenFileName(self, "导入学习备份", "", "备份 (*.json)")
        if not filename:
            return
        path = Path(filename)
        phrase = ""
        if is_encrypted_backup(path):
            phrase, ok = QInputDialog.getText(self, "解密学习备份", "该备份已加密，请输入备份口令：", QLineEdit.EchoMode.Password)
            if not ok or not phrase:
                return
        result = import_local_backup(self.window, path, passphrase=phrase)
        QMessageBox.information(self, "学习记录", f"已合并学习档案 · 新增或更新 {result['vocab_changed']} 张词卡\n"
                                f"桌面练习 {result['sessions']} 次 · 网页作答 {result['web_attempts']} 次 · 掌握状态 {result['mastery']} 条")


class Window(QMainWindow):
    def __init__(self, profile):
        super().__init__()
        self.content = Content(profile)
        self.api = StudyAPI(self.content)
        self.book = WordBook(profile)
        self.chat_store = ChatStore(profile)
        self.settings = profile / "settings.json"
        self.first_run = not self.settings.is_file()
        self.prefs = read_json(self.settings, {})
        self.exam = self.prefs.get("exam", "cet6")
        if self.exam not in EXAMS:
            self.exam = "cet6"
        self.job = None
        self.esq_job = None
        self.current = "today"
        self.setWindowTitle(f"素笺研习 · Verba Folio {VERSION}")
        self.setMinimumSize(1000, 650)
        self.resize(1290, 820)
        main = QWidget()
        shell = QHBoxLayout(main)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        sidebar, sidebar_body = box("Sidebar", 16, 4)
        self.sidebar = sidebar
        self.zen = bool(self.prefs.get("zen"))
        self.practice_dialog = None
        sidebar.setFixedWidth(226)
        brand_box, brand_layout = box("Flat", 4, 2)
        brand_layout.addWidget(label("素笺研习", "Brand"))
        brand_layout.addWidget(label("Verba Folio", "BrandSub"))
        sidebar_body.addWidget(brand_box)
        sidebar_body.addSpacing(10)
        sidebar_body.addWidget(label("考试范围", "NavGroup"))
        self.selector = ChoiceBox()
        self.selector.setAccessibleName("考试类别")
        for key, text in EXAMS.items():
            self.selector.addItem(text, key)
        self.selector.setCurrentIndex(self.selector.findData(self.exam))
        self.selector.currentIndexChanged.connect(self.change_exam)
        sidebar_body.addWidget(self.selector)
        sidebar_body.addSpacing(8)
        self.navigation = {}
        for group, entries in (
            ("研习", (("today", "今日日课"), ("words", "拾词温故"), ("listening", "听音辨微"), ("papers", "真题文库"), ("studio", "写译专项"))),
            ("省思", (("review", "错题拾遗"), ("study", "学情析微"), ("report", "题库总览"))),
            ("器用", (("assistant", "AI 研习助教"), ("settings", "书斋设置"))),
        ):
            sidebar_body.addWidget(label(group, "NavGroup"))
            for key, title in entries:
                nav = button(title, lambda name=key: self.go(name), "Nav")
                nav.setIconSize(QSize(18, 18))
                self.navigation[key] = nav
                sidebar_body.addWidget(nav)
            sidebar_body.addSpacing(7)
        sidebar_body.addStretch(1)
        side_tools = toolbar(button("命令面板", self.open_commands, "Quiet"), button("快捷键", self.show_shortcuts, "Quiet"))
        sidebar_body.addLayout(side_tools)
        self.ambient = AmbientAudio(self)
        self.ambient.changed.connect(self.refresh_ambient)
        self.ambient_button = button("专注白噪音", self.open_ambient, "Quiet")
        self.focus_dialog = None
        self.focus_button = button("番茄专注钟", self.open_focus, "Quiet")
        sidebar_body.addLayout(toolbar(self.ambient_button, self.focus_button))
        sidebar_body.addWidget(divider())
        sidebar_body.addSpacing(5)
        self.status = label("词卡可离线使用", "Muted")
        sidebar_body.addWidget(self.status)
        self.cloud_badge = label("", "Muted")
        self.cloud_quick = button("立即同步", lambda: self.show_cloud_sync(quick=True), "Quiet")
        sidebar_body.addWidget(self.cloud_badge)
        sidebar_body.addWidget(self.cloud_quick)
        self._cloud_fingerprint = None
        self._cloud_digest = ""
        self.cloud_gate = SyncGate()
        self.cloud_job = None
        self.cloud_closing = False
        self.cloud_auto_error = ""
        self.auto_sync_requested = True
        self.auto_sync_after = time.monotonic() + .75
        sync_timer = QTimer(self)
        sync_timer.setInterval(1800)
        sync_timer.timeout.connect(self.poll_cloud_sync)
        sync_timer.start()
        sidebar_body.addWidget(label(f"本地学习 · v{VERSION}", "Muted"))
        shell.addWidget(sidebar)
        self.stack = QStackedWidget()
        self.papers = Papers(self)
        self.words = VocabularyPage(self.book, self.open_context, self.show_assistant)
        self.words.zen_button.clicked.connect(self.toggle_zen)
        self.words.zen_focus.clicked.connect(self.open_focus)
        self.words.zen_ambient.clicked.connect(self.open_ambient)
        self.review = Review(self)
        self.report = Report(self)
        self.preferences = Preferences(self)
        self.today = TodayPage(self)
        self.study = StudyReport(self)
        self.assistant = None
        self.assistant_page, _ = box("Flat", 0, 0)
        for page in [self.today, self.papers, self.words, self.review, self.study, self.report, self.assistant_page,
                     self.preferences]:
            self.stack.addWidget(page)
        shell.addWidget(self.stack, 1)
        self.setCentralWidget(main)
        for sequence, action in (("Ctrl+K", self.open_commands), ("Ctrl+Shift+Z", self.toggle_zen), ("?", self.show_shortcuts)):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(action)
            if sequence == "?":
                self.shortcut_help = shortcut
            elif sequence == "Ctrl+Shift+Z":
                self.shortcut_zen = shortcut
        QApplication.instance().focusChanged.connect(self.update_shortcut_focus)
        if self.prefs.get("dark") and "theme_mode" not in self.book.study.data["settings"]:
            self.book.study.set_setting("theme_mode", "dark")
        QApplication.instance().styleHints().colorSchemeChanged.connect(self.refresh_synced_theme)
        self.apply_appearance(
            preset=self.prefs.get("preset", "oxford"),
            fonts=self.prefs.get("fonts"),
            save=False,
        )
        self.go("today")
        self.refresh_cloud_badge()
        QTimer.singleShot(0, self.setFocus)
        if self.content.bank_ready():
            QTimer.singleShot(50, self.prepare)
        elif self.content.database.is_file():
            QTimer.singleShot(50, self.open_custom_database)

    @safe
    def open_custom_database(self):
        self.api.start(allow_empty=True)
        self.go(self.current)

    def save_prefs(self):
        write_json(self.settings, self.prefs)

    def assistant_panel(self):
        if self.assistant is None:
            self.assistant = AssistantPanel(
                self.content.profile,
                lambda: coach_snapshot(self),
                self.commit_agent_words,
                lambda: EXAMS.get(self.exam, ""),
                store=self.chat_store,
            )
            self.assistant_page.layout().addWidget(self.assistant)
        return self.assistant

    def _sync_assistant_panel(self):
        if self.assistant is not None:
            self.assistant.reload_current_thread()

    def commit_agent_words(self, entries):
        added = self.book.merge(entries)
        self.words.refresh()
        self.study_action(self.today.refresh)
        return added

    def show_assistant(
        self,
        draft="",
        parent=None,
        task="general",
        *,
        read_records=False,
        allow_write=False,
        thread_id=None,
        thread_title="",
        exam_name=None,
        on_reply=None,
        auto_send=False,
    ):
        if isinstance(parent, QDialog):
            popup = getattr(parent, "_ai_popup", None)
            if popup is None:
                popup = AssistantMiniPopup(
                    self.chat_store,
                    parent,
                    lambda: coach_snapshot(self),
                    self.commit_agent_words,
                    lambda: EXAMS.get(self.exam, ""),
                    on_updated=self._sync_assistant_panel,
                )
                parent._ai_popup = popup
            prepared = popup.prepare(
                draft,
                task,
                read_records=read_records,
                allow_write=allow_write,
                thread_id=thread_id,
                thread_title=thread_title,
                exam_name=exam_name,
                on_reply=on_reply,
            )
            popup.show_near_parent()
            if auto_send and prepared:
                popup.send()
            return popup
        panel = self.assistant_panel()
        self.go("assistant")
        panel.prepare(
            draft,
            task,
            read_records=read_records,
            allow_write=allow_write,
            thread_id=thread_id,
            thread_title=thread_title,
        )
        return panel

    def show_lan(self):
        LanDialog(self).exec()
        self.go(self.current)

    def show_cloud_sync(self, *, quick=False):
        if not self.cloud_gate.begin():
            self.status.setText("正在同步，请稍候。")
            return
        try:
            dialog = CloudSyncDialog(self, quick=quick)
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()
        finally:
            self.cloud_gate.finish()
        self.go(self.current)
        self.refresh_cloud_badge()

    def refresh_cloud_badge(self):
        target = cloud_target(cloud_profile(self.prefs))
        checkpoint = self.prefs.get("cloud_checkpoints", {}).get(target)
        pending = False
        if target:
            database = self.content.database
            paths = [self.book.path, self.book.study.path, web_records_path(self),
                     database, database.with_name(database.name + "-wal")]
            signature = []
            for path in paths:
                try:
                    stat = path.stat()
                    signature.append((stat.st_mtime_ns, stat.st_size))
                except OSError:
                    signature.append(None)
            fingerprint = (signature, bool(self.api.client))
            if fingerprint != self._cloud_fingerprint:
                try:
                    self._cloud_digest = sync_digest(build_sync_payload(self))
                    self._cloud_fingerprint = fingerprint
                except (OSError, RuntimeError, ValueError):
                    pass
            pending = bool(self._cloud_digest and self._cloud_digest != (checkpoint or {}).get("digest"))
        failed = bool(target and self.cloud_auto_error == target and self.prefs.get("auto_sync"))
        self.cloud_badge.setText("● 自动同步未完成" if failed else "● 有未同步变更" if pending else "云端同步完成" if checkpoint else "")
        self.cloud_badge.setStyleSheet("color: #b2625f;" if failed else "")
        self.cloud_quick.setVisible(pending or failed)

    def mark_cloud_synced(self, cfg, digest):
        self.cloud_auto_error = ""
        target = cloud_target(cfg)
        if target:
            self.prefs.setdefault("cloud_checkpoints", {})[target] = {"digest": digest, "at": int(time.time())}
            self.save_prefs()
        self._cloud_fingerprint = None
        self.refresh_cloud_badge()

    def poll_cloud_sync(self):
        old_digest = self._cloud_digest
        self.refresh_cloud_badge()
        if old_digest != self._cloud_digest:
            self.auto_sync_requested = True
            self.auto_sync_after = time.monotonic() + .75
        if (self.auto_sync_requested and time.monotonic() >= self.auto_sync_after and self.prefs.get("auto_sync")
                and self.isVisible() and not self.isMinimized() and QApplication.activeModalWidget() is None):
            self.start_auto_sync()

    def start_auto_sync(self):
        cfg = cloud_profile(self.prefs)
        target = cloud_target(cfg)
        if not target or not self.cloud_gate.begin(automatic=True):
            return
        self.auto_sync_requested = False
        try:
            token = protect(cfg.get("token_enc", ""), decrypt=True)
            cfg["passphrase"] = protect(cfg.get("passphrase_enc", ""), decrypt=True)
            validate_cloud_config(cfg, token)
        except (ValueError, OSError):
            self.end_auto_sync(target, failed=True)
            return
        self.run_cloud_job(lambda progress, stop: pull_remote(cfg, token),
                           lambda remote: self.upload_auto_sync(cfg, token, target, remote), target)

    def run_cloud_job(self, work, completed, target):
        job = self.cloud_job = Job(work)
        def done(value):
            self.cloud_job = None
            if not job.stop.is_set() and not self.cloud_closing:
                completed(value)
        def failed(_message):
            self.cloud_job = None
            if not job.stop.is_set() and not self.cloud_closing:
                self.end_auto_sync(target, failed=True)
        job.signals.succeeded.connect(done, Qt.ConnectionType.QueuedConnection)
        job.signals.failed.connect(failed, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def upload_auto_sync(self, cfg, token, target, remote):
        current = cloud_profile(self.prefs)
        if (not self.prefs.get("auto_sync") or target != cloud_target(current)
                or current.get("passphrase_enc") != cfg.get("passphrase_enc")):
            self.end_auto_sync(target)
            return
        try:
            original = remote.get("payload")
            apply_remote_payload(self, original)
            merged = build_sync_payload(self, user_login=cfg.get("user", ""), existing_remote=original)
            digest = sync_digest(build_sync_payload(self))
        except (ValueError, OSError, RuntimeError):
            self.end_auto_sync(target, failed=True)
            return
        if remote.get("gist_id"):
            cfg = {**cfg, "gist_id": remote["gist_id"]}
        self.run_cloud_job(lambda progress, stop: push_remote(cfg, token, merged, sha=remote.get("sha"), remote=remote),
                           lambda saved: self.finish_auto_sync(cfg, target, saved, digest), target)

    def finish_auto_sync(self, cfg, target, saved, digest):
        gid = saved.get("gist_id") or cfg.get("gist_id")
        if gid and cfg["mode"] == "gist" and target == cloud_target(cloud_profile(self.prefs)):
            self.prefs["cloud_sync"]["gist_id"] = gid
            cfg = {**cfg, "gist_id": gid}
        try:
            self.mark_cloud_synced(cfg, digest)
        except (OSError, ValueError, RuntimeError):
            self.end_auto_sync(target, failed=True)
        else:
            self.end_auto_sync(target)

    def end_auto_sync(self, target, *, failed=False):
        self.cloud_gate.finish()
        self.cloud_auto_error = target if failed else ""
        self.refresh_cloud_badge()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.ActivationChange, QEvent.Type.WindowStateChange) and self.isActiveWindow():
            if hasattr(self, "cloud_gate"):
                self.auto_sync_requested = True
                self.auto_sync_after = time.monotonic() + .75

    def apply_zen(self):
        active = self.zen and self.current == "words"
        self.sidebar.setVisible(not active)
        self.words.set_zen(active)

    def toggle_zen(self):
        current = QApplication.activeWindow()
        if isinstance(current, Practice):
            current.toggle_zen()
        elif current is self or current is None:
            if self.current != "words":
                self.go("words")
            self.set_zen_preference(not self.zen)
            self.apply_zen()

    def set_zen_preference(self, enabled):
        self.zen = self.prefs["zen"] = enabled
        self.save_prefs()

    def refresh_focus_status(self, text):
        self.focus_button.setText(text)
        self.words.zen_focus.setText(text)
        if self.practice_dialog is not None:
            self.practice_dialog.zen_focus.setText(text)

    def show_sync_help(self, topic="overview"):
        SyncHelp(self, topic=topic).exec()

    def show_updates(self):
        UpdateDialog(self).exec()

    def show_guide(self):
        guide = WelcomeGuide(self)
        try:
            finished = guide.exec()
            action = guide.next_action
        finally:
            guide.deleteLater()
        if action is not None:
            action()
        else:
            self.go("today" if finished else self.current)

    def maybe_show_guide(self):
        if not guide_pending(self.prefs):
            return
        if self.first_run:
            self.show_guide()
        else:
            mark_guide_seen(self)

    def study_action(self, work):
        try:
            return work()
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "素笺研习", str(error))

    def open_context(self, context):
        if not self.require_bank():
            return
        from ui import material_for
        item = self.api.request(f"questions/{context['uid']}")
        if item["paper_key"] != context["paper_key"]:
            raise ValueError("这条词卡来源与本机题库不符。")
        dialog = QuestionDetail(self, self.api, item, assistant=self.show_assistant)
        player = None
        if item.get("section") == "listening" and "audio_pos" in context:
            paper = self.api.request(f"papers/{context['paper_key']}")
            material = material_for(paper, item).get("content") or {}
            tracks = material.get("audio_tracks") or []
            asset = tracks[0] if tracks else paper["paper"].get("audio_path")
            if self.content.audio_available(asset):
                player = Audio(self.content)
                player.select(context["paper_key"], asset)
                player.initial_seek = round(context["audio_pos"] * 1000)
                dialog.layout().insertWidget(dialog.layout().count() - 1, player)
        try:
            dialog.exec()
        finally:
            if player is not None:
                player.close_media()

    def apply_appearance(self, dark=None, preset=None, fonts=None, save=True):
        application = QApplication.instance()
        dark_val = self.dark_for_mode(self.book.study.setting("theme_mode")) if dark is None else bool(dark)
        preset_val = preset or self.prefs.get("preset", "oxford")
        if preset_val not in THEME_PRESETS:
            preset_val = "oxford"
        font_cfg = dict(self.prefs.get("fonts") or {}) if fonts is None else dict(fonts or {})
        application.setProperty("cetDarkTheme", dark_val)
        application.setProperty("cetThemePreset", preset_val)
        application.setProperty("cetFontConfig", font_cfg)
        application.setStyleSheet(stylesheet(dark_val, preset_val, font_cfg))
        for key, control in self.navigation.items():
            control.setIcon(navigation_icon(key, key == self.current, dark_val))
        if self.assistant is not None:
            self.assistant.recolor()
        if getattr(self, "words", None) is not None:
            self.words.recolor()
        if getattr(self, "study", None) is not None:
            self.study.refresh_spelling()
        if getattr(self, "preferences", None) is not None and self.current == "settings":
            self.preferences._update_preview()
        if save:
            self.prefs["dark"] = dark_val
            self.prefs["preset"] = preset_val
            self.prefs["fonts"] = {k: v for k, v in font_cfg.items() if v}
            self.save_prefs()

    def set_theme(self, dark, save=True):
        self.apply_appearance(dark=dark, save=save)

    @staticmethod
    def dark_for_mode(mode):
        return mode == "dark" or (mode == "system" and QApplication.instance().styleHints().colorScheme() == Qt.ColorScheme.Dark)

    def refresh_synced_theme(self, *_):
        self.refresh_ambient()
        if self.current == "today":
            self.study_action(self.today.refresh)
        if self.current == "settings":
            choice = self.preferences.theme_choice
            choice.setCurrentIndex(choice.findData(self.book.study.setting("theme_mode")))
            scale = self.preferences.reading_scale
            scale.setCurrentIndex(scale.findData(self.book.study.setting("reading_scale")))
        self.apply_appearance(save=False)

    def cycle_theme(self):
        modes = ("system", "light", "dark")
        current = self.book.study.setting("theme_mode")
        self.book.study.set_setting("theme_mode", modes[(modes.index(current) + 1) % len(modes)])
        self.refresh_synced_theme()

    def refresh_ambient(self):
        sound = self.book.study.setting("ambient_sound")
        if self.ambient.requested != "off" and self.ambient.requested != sound:
            self.ambient.stop()
        self.ambient.set_volume(self.book.study.setting("ambient_volume"))
        text = AMBIENT_PRESETS[self.ambient.playing] if self.ambient.playing != "off" else "专注白噪音"
        self.ambient_button.setText(text)
        self.words.zen_ambient.setText(text)
        if self.practice_dialog is not None:
            self.practice_dialog.zen_ambient.setText(text)

    def play_ambient(self, sound):
        self.book.study.set_setting("ambient_sound", sound)
        played = self.ambient.play(sound, self.book.study.setting("ambient_volume"))
        self.refresh_ambient()
        if sound != "off" and not played:
            self.status.setText("当前音频设备不可用。")
        return played

    def toggle_ambient(self):
        if self.ambient.requested != "off":
            self.ambient.stop()
        else:
            sound = self.book.study.setting("ambient_sound")
            self.play_ambient("rain" if sound == "off" else sound)

    def open_focus(self):
        if self.focus_dialog is None:
            self.focus_dialog = FocusDialog(self)
        if not self.focus_dialog.isVisible():
            self.focus_dialog.open_panel(QApplication.activeWindow() or self)

    def open_ambient(self):
        dialog = QDialog(QApplication.activeWindow() or self)
        dialog.setWindowTitle("专注白噪音")
        dialog.setMinimumWidth(360)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.addWidget(label("专注白噪音", "Heading"))
        preset = ChoiceBox()
        preset.setAccessibleName("环境音预设")
        for name, title in AMBIENT_PRESETS.items():
            preset.addItem(title, name)
        preset.setCurrentIndex(preset.findData(self.book.study.setting("ambient_sound")))
        layout.addLayout(toolbar(label("预设"), preset))
        volume = QSlider(Qt.Orientation.Horizontal)
        volume.setAccessibleName("环境音音量")
        volume.setRange(0, 100)
        volume.setValue(self.book.study.setting("ambient_volume"))
        level = label(f"{volume.value()}%")
        layout.addLayout(toolbar(label("音量"), volume, level))
        status = label("", "Muted")
        toggle = button("", style="Primary")
        layout.addLayout(toolbar(toggle, status, None, button("关闭", dialog.accept, "Quiet")))

        def refresh():
            toggle.setText("停止播放" if self.ambient.requested != "off" else "开始播放")

        def apply(sound):
            available = self.play_ambient(sound)
            status.setText("当前音频设备不可用。" if sound != "off" and not available else "")
            refresh()

        def switch():
            if self.ambient.requested != "off":
                self.ambient.stop()
                refresh()
            elif preset.currentData() == "off":
                preset.setCurrentIndex(preset.findData("rain"))
            else:
                apply(preset.currentData())

        def change_volume(value):
            level.setText(f"{value}%")
            self.book.study.set_setting("ambient_volume", value)
            self.ambient.set_volume(value)

        preset.currentIndexChanged.connect(lambda _: apply(preset.currentData()))
        volume.valueChanged.connect(change_volume)
        toggle.clicked.connect(switch)
        self.ambient.changed.connect(refresh)
        refresh()
        try:
            preset.setFocus()
            dialog.exec()
        finally:
            self.ambient.changed.disconnect(refresh)
            dialog.deleteLater()

    def open_target_exam(self, target):
        exam = "kaoyan" if target.startswith("kaoyan") else target
        self.selector.blockSignals(True)
        self.selector.setCurrentIndex(self.selector.findData(exam))
        self.selector.blockSignals(False)
        self.exam = exam
        self.prefs["exam"] = exam
        self.save_prefs()
        self.go("papers")
        if exam == "kaoyan":
            variant = target[-1] if target in ("kaoyan1", "kaoyan2") else ""
            self.papers.variant.setCurrentIndex(self.papers.variant.findData(variant))

    def open_command_paper(self, paper, exam):
        self.open_target_exam(exam)
        self.papers.open_selected(False, paper)

    def open_command_word(self, key):
        self.go("words")
        self.words.tabs.setCurrentIndex(1)
        self.words.library_paper.setCurrentIndex(0)
        self.words.search.setText(self.book.items[key]["term"])
        self.words.tag_filter.setCurrentIndex(0)
        self.words.locate_library_word(key)
        index = self.words.rows.index(key)
        self.words.list.setCurrentCell(index, 0)
        self.words.load_for_edit(index, 0)
        self.words.search.setFocus()

    def redo_command(self):
        self.today.refresh()
        self.today.start_errors()

    def command_entries(self):
        pages = [Command(nav.text(), "栏目", lambda name=key: self.go(name),
                         f"{key} {'研习案台' if key == 'papers' else ''}")
                 for key, nav in self.navigation.items()]
        pages.append(Command("云端互通", "栏目", self.show_cloud_sync, "sync"))
        actions = [
            Command("番茄专注钟", "动作", self.open_focus, "focus pomodoro 计时"),
            Command("切换沉浸书斋", "动作", self.toggle_zen, "zen 沉浸 专注"),
            Command("切换主题", "动作", self.cycle_theme, "theme 暗色 浅色"),
            Command("开始错题重练", "动作", self.redo_command, "redo"),
            Command("开关专注白噪音", "动作", self.toggle_ambient, "ambient white noise"),
            Command("专注白噪音音量", "动作", self.open_ambient, "ambient volume 调节"),
            Command("导出本地 JSON 备份", "动作", self.preferences.export_backup, "backup export"),
        ]
        actions.extend(Command("关闭专注白噪音" if sound == "off" else title, "动作",
                               lambda name=sound: self.play_ambient(name), f"白噪音 {sound}")
                       for sound, title in AMBIENT_PRESETS.items())
        papers = []
        if self.api.client:
            for exam, title in EXAMS.items():
                if exam != "esq" and not self.api.public_ready:
                    continue
                for row in self.api.request("papers", params={"exam": exam})["papers"]:
                    papers.append(Command(paper_title(row), "试卷", lambda paper=row, group=exam: self.open_command_paper(paper, group),
                                          f"{row['paper_key']} {title} 试卷"))
        words = [Command(row["term"], "词条", lambda term=key: self.open_command_word(term),
                         f"{row['meaning']} 生词") for key, row in self.book.items.items()]
        return pages + actions + papers + words

    @safe
    def open_commands(self):
        parent = QApplication.activeWindow() or self
        if isinstance(parent, CommandPalette):
            return
        focus = QApplication.focusWidget()
        dialog = CommandPalette(parent, self.command_entries())
        try:
            chosen = dialog.chosen if dialog.exec() else None
        finally:
            dialog.deleteLater()
        if focus and focus.isVisible():
            parent.activateWindow()
            QApplication.setActiveWindow(parent)
            focus.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if chosen:
            if isinstance(parent, Practice) and chosen.kind != "动作" and not parent.close():
                return
            chosen.run()

    @Slot(QWidget, QWidget)
    def update_shortcut_focus(self, _, current):
        editable = isinstance(current, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox, ChoiceBox))
        self.shortcut_help.setEnabled(not editable)
        self.shortcut_zen.setEnabled(not editable)

    def show_shortcuts(self):
        parent = QApplication.activeWindow() or self
        dialog = QDialog(parent)
        dialog.setWindowTitle("快捷键")
        body = QVBoxLayout(dialog)
        body.setContentsMargins(18, 16, 18, 16)
        body.addWidget(label("快捷键", "Heading"))
        for key, name in (("Ctrl / ⌘ + K", "打开命令面板"), ("Ctrl / ⌘ + Shift + Z", "切换沉浸书斋"),
                          ("Enter", "结算后续练"), ("Ctrl+J", "朗读"), ("Ctrl+V", "切换默写"),
                          ("Tab", "按住偷看"), ("Esc", "关闭面板"), ("?", "打开快捷键速查")):
            body.addWidget(label(f"{key}  ·  {name}"))
        body.addLayout(toolbar(None, button("关闭", dialog.accept)))
        dialog.exec()
        dialog.deleteLater()

    def change_exam(self, _):
        self.exam = self.selector.currentData()
        self.prefs["exam"] = self.exam
        self.save_prefs()
        if getattr(self, "stack", None):
            self.go(self.current)

    def go(self, section):
        if section == "studio":
            from writing_studio import Studio
            studio = Studio(self)
            studio.exec()
            studio.deleteLater()
            if self.current == "study":
                self.study.refresh()
            return
        if section == "listening" and self.exam == "kaoyan":
            self.selector.blockSignals(True)
            self.selector.setCurrentIndex(self.selector.findData("cet6"))
            self.selector.blockSignals(False)
            self.exam = "cet6"
            self.prefs["exam"] = self.exam
            self.save_prefs()
        self.current = section
        dark = bool(QApplication.instance().property("cetDarkTheme"))
        for key, control in self.navigation.items():
            control.setProperty("active", section == key)
            control.setIcon(navigation_icon(key, section == key, dark))
            control.style().unpolish(control)
            control.style().polish(control)
        page = {"today": self.today, "papers": self.papers, "listening": self.papers, "words": self.words,
                "review": self.review, "study": self.study, "report": self.report, "settings": self.preferences,
                "assistant": self.assistant_page}[section]
        if section == "assistant":
            self.assistant_panel()
        self.stack.setCurrentWidget(page)
        self.apply_zen()
        if section in {"papers", "listening"}:
            self.papers.reload(section == "listening", reset=False)
        elif section in {"review", "report"}:
            page.reload()
        elif section in {"today", "study"}:
            self.study_action(page.refresh)
        elif section != "assistant":
            page.refresh()

    @safe
    def choose_archive(self):
        if self.job:
            QMessageBox.information(self, "本地素材包", "请等待当前题库任务结束，或先取消下载。")
            return
        filename, _ = QFileDialog.getOpenFileName(self, "选择本地题库或听力素材包", "", "ZIP 素材包 (*.zip)")
        if not filename:
            return
        selected = self.content.use_local_archive(Path(filename))
        self.preferences.refresh()
        if "bank" in selected and not self.api.public_ready:
            self.go("papers")
            self.prepare()
        else:
            QMessageBox.information(self, "本地素材包", "已设置，使用时会优先读取这个 ZIP。请将文件留在原位置。")

    @safe
    def choose_esq(self):
        if self.job or self.esq_job:
            QMessageBox.information(self, "导入 ESQ", "请等待当前题库任务结束。")
            return
        filename, _ = QFileDialog.getOpenFileName(self, "选择 ESQ 题库", "", "ESQ 题库 (*.esq)")
        if not filename:
            return
        self.status.setText("正在校验 ESQ…")
        self.run_esq_job(lambda progress, stop: ESQPackage.read(filename), self.preview_esq)

    @safe
    def choose_json_paper(self):
        if self.job or self.esq_job:
            raise ValueError("请等待当前题库任务结束。")
        filename, _ = QFileDialog.getOpenFileName(self, "导入自定义试卷", "", "试卷文件 (*.json *.txt)")
        if not filename:
            return
        package = JsonPaperPackage.read(filename, level=self.exam if self.exam != "esq" else "cet6")
        self.run_esq_job(lambda progress, stop: self.api.import_esq(package, stop), self.finish_esq)

    def run_esq_job(self, work, done):
        self.esq_job = Job(work)
        def completed(result):
            self.esq_job = None
            done(result)
        def failed(message):
            self.esq_job = None
            self.status.setText("ESQ 导入未完成")
            QMessageBox.warning(self, "导入 ESQ", message)
        self.esq_job.signals.succeeded.connect(completed, Qt.ConnectionType.QueuedConnection)
        self.esq_job.signals.failed.connect(failed, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(self.esq_job)

    def preview_esq(self, package):
        prompt = QMessageBox(QMessageBox.Icon.Question, "预览 ESQ 题库", "", parent=self)
        prompt.setTextFormat(Qt.TextFormat.PlainText)
        prompt.setText(f"{package.title} · {package.version}\n{len(package.papers)} 套试卷，{package.question_count} 道题\n"
                       "相同试卷会保留已有版本和学习记录。")
        confirm = prompt.addButton("导入题库", QMessageBox.ButtonRole.AcceptRole)
        prompt.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        prompt.exec()
        if prompt.clickedButton() != confirm:
            self.status.setText("已取消 ESQ 导入")
            return
        self.status.setText("正在保存 ESQ 题库…")
        self.run_esq_job(lambda progress, stop: self.api.import_esq(package, stop), self.finish_esq)

    def finish_esq(self, result):
        added, skipped = result
        self.selector.setCurrentIndex(self.selector.findData("esq"))
        self.go("papers")
        self.status.setText(f"已导入 {added} 套 · 保留 {skipped} 套已有试卷")

    def prepare(self):
        if self.esq_job:
            QMessageBox.information(self, "下载题库", "请等待 ESQ 导入结束。")
            return
        if self.job:
            self.job.stop.set()
            self.papers.gate_caption.setText("正在取消…")
            return
        if self.api.public_ready:
            return
        ready = self.content.bank_ready()
        self.papers.progress.setVisible(True)
        self.papers.progress.setRange(0, 0 if ready else 100)
        self.papers.gate_caption.setText("正在准备本地题库…")
        self.papers.download.setText("打开题库…" if ready else "取消下载")
        self.papers.download.setEnabled(not ready)
        self.papers.local_archive.setEnabled(False)
        def perform(progress, stop):
            if not self.content.bank_ready():
                self.content.prepare_bank(progress, stop)
            if not stop.is_set():
                self.api.start()
        job = self.job = Job(perform)
        job.signals.progress.connect(self.papers.progress.setValue, Qt.ConnectionType.QueuedConnection)
        job.signals.succeeded.connect(self.finish_bank, Qt.ConnectionType.QueuedConnection)
        job.signals.failed.connect(self.bank_error, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def finish_bank(self, _):
        self.job = None
        self.papers.progress.setVisible(False)
        self.papers.download.setEnabled(True)
        self.papers.local_archive.setEnabled(True)
        self.papers.download.setText("下载题库")
        self.status.setText("题库已就绪" if self.api.client else "词卡可离线使用")
        self.go(self.current)

    def bank_error(self, message):
        self.finish_bank(None)
        self.papers.gate_caption.setText(message + " 可再点一次下载。")
        self.status.setText("词卡可离线使用")

    def require_bank(self, message=True):
        if not self.api.client and message:
            QMessageBox.information(self, "题库尚未就绪", "请在试卷库下载题库后再试。")
        return self.api.client is not None

    def practice(self, sid):
        dialog = self.practice_dialog = Practice(self, sid)
        try:
            dialog.exec()
        finally:
            self.practice_dialog = None
            dialog.deleteLater()
        self.go(self.current)

    def closeEvent(self, event):
        self.cloud_closing = True
        if self.cloud_job:
            self.cloud_job.stop.set()
        self.ambient.close()
        if self.job:
            self.job.stop.set()
        if self.esq_job:
            self.esq_job.stop.set()
        if self.assistant is not None:
            self.assistant._shutting_down = True
            self.assistant.cancel_reply()
        self.api.close()
        event.accept()


def create_application():
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Verba Folio · 素笺研习")
    app.setApplicationVersion(VERSION)
    app.setStyle(AppStyle())
    for font_file in sorted(ASSETS.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(font_file))
    families = set(QFontDatabase.families())
    if sys.platform == "win32":
        ui_families = ["IBM Plex Sans", "Microsoft YaHei UI", "CET Study Sans", "Sans Serif"]
        family = "Microsoft YaHei UI"
    else:
        ui_families = ["IBM Plex Sans", "CET Study Sans", "Sans Serif"]
        family = "CET Study Sans" if "CET Study Sans" in families else "Sans Serif"
    app_font = QFont(family, 10)
    app_font.setFamilies(ui_families)
    probe = QRawFont.fromFont(app_font)
    if not (probe.isValid() and probe.supportsCharacter(ord("研"))):
        fallback = "Microsoft YaHei UI" if sys.platform == "win32" else "Sans Serif"
        app_font = QFont(fallback, 10)
    app_font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    app_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(app_font)
    icon = ASSETS / "app.ico"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    return app


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-install":
        import traceback
        output = Path(sys.argv[2])
        output.mkdir(parents=True, exist_ok=True)
        try:
            from verify_package import verify
            return verify(create_application(), output)
        except Exception:
            (output / "install-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            return 1
    gui = create_application()
    profile = profile_path()
    profile.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(profile / ".app.lock"))
    if not lock.tryLock(100):
        QMessageBox.information(None, "素笺研习", "该学习资料已在另一个窗口中打开。")
        return 0
    try:
        window = Window(profile)
        window.show()
        QTimer.singleShot(250, window.maybe_show_guide)
        return gui.exec()
    finally:
        lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
