from pathlib import Path
from datetime import datetime
from functools import wraps
import csv
import os
import sys
import threading

from PySide6.QtCore import QLockFile, QSize, QThreadPool, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QDialog, QFileDialog, QGridLayout,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar, QSizePolicy,
    QSplitter, QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

from practice import Audio, Practice, QuestionDetail
from esq import ESQPackage
from assistant import AssistantPanel
from runtime import ASSETS, Content, EXAMS, StudyAPI, exam_of, paper_title, profile_path, read_json, section_title, write_json
from ui import (ChoiceBox, Job, box, button, choose, divider, label, opened_file, scroll_body, set_rows,
                stylesheet, table, toolbar)
from tools_dialogs import LanDialog, UpdateDialog
from study_plans import MockSetup, StudyReport, TodayPage, coach_snapshot
from updater import VERSION
from vocabulary import VocabularyPage, WordBook


def safe(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except Exception as error:
            QMessageBox.warning(self, "英语研习室", str(error))
    return wrapper


def accuracy(raw):
    return "—" if raw is None else f"{raw:.1%}"


class Papers(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.listening = False
        self.source = []
        self.rows = []
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        scroller, body = scroll_body()
        shell.addWidget(scroller)
        header, intro = box("Flat", 0, 5)
        self.heading = label("试卷库", "Title")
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
        gate_body.addLayout(toolbar(self.download, self.local_archive, button("导入 ESQ", self.window.choose_esq), None))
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
        self.search = QLineEdit(placeholderText="搜索年份、套数或试卷名称")
        self.search.setAccessibleName("搜索试卷")
        self.hits = label("", "Muted")
        sheet.addLayout(toolbar(self.year, self.variant, self.progress_filter, self.search))
        self.passage = button("随机篇目", self.open_passage, "Quiet")
        sheet.addLayout(toolbar(self.hits, None, self.passage))
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(9)
        self.table = table(["试卷", "试题", "听力", "练习进度"])
        self.table.setAccessibleName("试卷列表")
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.setMinimumSize(285, 330)
        self.table.cellDoubleClicked.connect(lambda *_: self.open_selected(False))
        self.table.itemSelectionChanged.connect(self.selection_changed)
        split.addWidget(self.table)
        detail, actions = box("SidePanel", 18, 10)
        detail.setMinimumWidth(204)
        detail.setMaximumWidth(320)
        self.selected_title = label("", "FocusTitle")
        self.selected_meta = label("", "Muted")
        actions.addWidget(self.selected_title)
        actions.addWidget(self.selected_meta)
        actions.addSpacing(5)
        self.start = button("开始练习", lambda: self.open_selected(False), "Primary")
        self.restart = button("重新练习", lambda: self.open_selected(True), "Quiet")
        self.audio = button("听力专项", self.open_audio)
        self.mock = button("限时模考", self.open_mock)
        for control in (self.start, self.mock, self.audio, self.restart):
            actions.addWidget(control)
        actions.addStretch(1)
        split.addWidget(detail)
        split.setSizes([610, 250])
        split.setStretchFactor(0, 1)
        sheet.addWidget(split, 1)
        body.addWidget(self.library, 1)
        body.addStretch(0)
        self.year.currentIndexChanged.connect(lambda _: self.filter())
        self.variant.currentIndexChanged.connect(lambda _: self.filter())
        self.progress_filter.currentIndexChanged.connect(lambda _: self.filter())
        self.search.textChanged.connect(lambda _: self.filter())
        self.selection_changed()

    @safe
    def reload(self, listening=False, reset=True):
        self.listening = listening
        self.heading.setText("听力专项" if listening else "试卷库")
        self.subtitle.setText("选择一套录音，按篇目练习或复盘。" if listening else "打开一套真题练习，或按分区限时模考。")
        self.table.setColumnHidden(1, listening)
        self.table.horizontalHeaderItem(3).setText("整卷进度" if listening else "练习进度")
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
        self.variant.setVisible(exam == "kaoyan")
        self.year.blockSignals(True)
        self.year.clear()
        self.year.addItem("全部年份", None)
        for year in sorted({row["year"] for row in self.source}, reverse=True):
            self.year.addItem(str(year) + " 年", year)
        self.year.setCurrentIndex(max(0, self.year.findData(chosen)))
        self.year.blockSignals(False)
        self.filter()

    def filter(self):
        if self.window.api.client is None:
            return
        previous = self.item()
        year = self.year.currentData()
        status = self.progress_filter.currentData()
        kind = self.variant.currentData() if self.window.exam == "kaoyan" else ""
        query = self.search.text().strip().casefold()
        found = []
        for item in self.source:
            if self.listening and not self.window.content.audio_available(item.get("audio_path")):
                continue
            key, title = item["paper_key"], paper_title(item)
            state = item.get("status")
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
        self.hits.setText(f"{len(found)} 套" if found else "没有符合条件的试卷")
        set_rows(self.table, [(paper_title(row), row.get("objective_total", "—"),
                              "已缓存" if self.window.content.audio_path(row.get("audio_path")) else
                              "可下载" if self.window.content.audio_available(row.get("audio_path")) else "—",
                              {"in_progress": f"进行中 · 已答 {row.get('active_answered', 0)}",
                               "done": "已交卷"}.get(row.get("status"), "未开始")) for row in found])
        if self.rows:
            selected = next((index for index, row in enumerate(self.rows)
                             if previous and row["paper_key"] == previous["paper_key"]), 0)
            self.table.selectRow(selected)
        self.selection_changed()

    def item(self):
        index = self.table.currentRow()
        return self.rows[index] if 0 <= index < len(self.rows) else None

    def selection_changed(self):
        row = self.item()
        title = paper_title(row) if row else "选择一套试卷"
        self.selected_title.setText(title.replace(" · ", "\n", 1) if row and self.listening else title)
        if row and self.listening:
            asset = row.get("audio_path")
            description = "录音已缓存，可离线练习。" if self.window.content.audio_path(asset) else "开始练习后可单独下载这套录音。"
        elif row:
            state = {"in_progress": f"进行中，已答 {row.get('active_answered', 0)} 题",
                     "done": "已交卷"}.get(row.get("status"), "未开始")
            description = f"{row.get('objective_total') or '—'} 道可判分题 · {state}"
        else:
            description = "从列表里选择试卷，或调整上方筛选条件。"
        self.selected_meta.setText(description)
        self.start.setEnabled(row is not None)
        self.restart.setEnabled(bool(row and (row.get("active_session_id") or row.get("last_submitted_session_id"))))
        self.audio.setEnabled(bool(row and self.window.content.audio_available(row.get("audio_path"))))
        self.start.setText("开始听力" if self.listening else
                           "继续练习" if row and row.get("status") == "in_progress" else "开始练习")
        self.audio.setVisible(not self.listening)
        self.restart.setVisible(not self.listening)
        self.passage.setVisible(not self.listening)
        self.passage.setEnabled(bool(self.rows))
        self.mock.setVisible(not self.listening)
        self.mock.setEnabled(row is not None)

    @safe
    def open_mock(self):
        row = self.item()
        if not row:
            return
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
    def open_selected(self, restart):
        if self.listening:
            self.open_audio()
            return
        row = self.item()
        if not row or (restart and not choose(self, "开始一份新练习？已有成绩会保留。")):
            return
        response = self.window.api.request("sessions", "POST", params={"paper_key": row["paper_key"], "restart": str(restart).lower()})
        self.window.practice(response["session_id"])

    @safe
    def open_audio(self):
        row = self.item()
        if not row or not self.window.content.audio_available(row.get("audio_path")):
            return
        key = row["paper_key"]
        runs = self.window.prefs.setdefault("listening_sessions", {})
        previous = runs.get(key)
        if previous:
            try:
                current = self.window.api.request(f"sessions/{previous}")
            except RuntimeError as error:
                if "不存在" not in str(error):
                    raise
            else:
                session = current["session"]
                if (session["paper_key"] == key and current["questions"]
                        and all(q["section"] == "listening" for q in current["questions"])):
                    if not session.get("submitted_at") or not choose(self, "上次听力已交卷。开始新练习？选择「否」回看上次结果。"):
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


class Review(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 26)
        layout.setSpacing(13)
        layout.addWidget(label("错题与收藏", "Title"))
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.boards = []
        definitions = (
            ("错题本", ["试卷", "题型", "题目", "错误次数", "状态"]),
            ("收藏", ["试卷", "题型", "题目", "收藏时间"]),
            ("我的标记", ["选中文字", "试卷", "题型", "标记时间"]),
            ("练习历史", ["试卷", "模式", "交卷时间", "正确", "错误", "正确率"]),
        )
        self.section = ChoiceBox()
        self.section.setAccessibleName("错题题型")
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
            data.horizontalHeader().setSectionResizeMode(2 if index < 2 else 0, QHeaderView.ResizeMode.Stretch)
            summary = label("", "Muted")
            self.summary.append(summary)
            search = QLineEdit(placeholderText="搜索题目、试卷或者文本")
            search.setAccessibleName(f"搜索{title}")
            actions = []
            if index == 0:
                body.addLayout(toolbar(search, self.section, self.wrong_order, self.pending))
                actions = [button("重做当前筛选", lambda: self.redo(True), "Primary"),
                           button("重做选中", lambda: self.redo(False))]
            else:
                body.addWidget(search)
            if index == 1:
                actions += [button("重做选中", lambda: self.redo(False), "Primary"), button("取消选中收藏", self.remove_favorite)]
            if index == 2:
                actions += [button("加入单词本", self.mark_words), button("导出标记", self.export_marks), button("删除选中", self.delete_marks)]
            if index in {0, 1, 3}:
                actions.append(button("打开详情", self.open_row))
            body.addWidget(data, 1)
            body.addLayout(toolbar(summary, None, *actions))
            self.tabs.addTab(page, title)
            self.boards.append((data, search))
            search.textChanged.connect(lambda _: self.filter())
            when_open = self.open_row if index != 2 else self.copy_mark
            data.cellDoubleClicked.connect(lambda *_, f=when_open: f())
        self.tabs.currentChanged.connect(lambda _: self.reload())
        self.section.currentIndexChanged.connect(lambda _: self.filter())
        self.pending.toggled.connect(lambda _: self.filter())
        self.wrong_order.currentIndexChanged.connect(lambda _: self.filter())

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
        rows = sorted(self.source, key=lambda row: -row["wrong_count"]) if index == 0 and self.wrong_order.currentData() else self.source
        for row in rows:
            if index == 0 and self.pending.isChecked() and row.get("resolved"):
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
                output.append((name, section_title(row), caption, row.get("wrong_count"), "已掌握" if row.get("resolved") else "待重做"))
            elif index == 1:
                output.append((name, section_title(row), caption, row.get("created_at", "—")))
            elif index == 2:
                output.append((row.get("text"), name, section_title(row), row.get("created_at", "")[:16].replace("T", " ")))
            else:
                mode = {"full": "整卷", "redo": "专项练习", "wrong_redo": "错题重做", "passage": "篇目练习",
                        "mock": "限时模考"}.get(row.get("mode"), "练习")
                output.append((name, mode, row.get("submitted_at"), row.get("correct"), row.get("wrong"), accuracy(row.get("accuracy"))))
        self.rows = found
        set_rows(board, output)
        self.summary[index].setText(f"显示 {len(found)} 条 · 共 {len(self.source)} 条")

    def selected(self):
        board = self.boards[self.tabs.currentIndex()][0]
        indices = sorted({item.row() for item in board.selectedItems()})
        return [self.rows[i] for i in indices if 0 <= i < len(self.rows)]

    @safe
    def open_row(self):
        rows = self.selected()
        if not rows:
            return
        row = rows[0]
        if self.tabs.currentIndex() == 3:
            self.window.practice(row["id"])
        else:
            item = self.window.api.request(f"questions/{row['uid']}")
            QuestionDetail(self, self.window.api, item, assistant=self.window.show_assistant).exec()
            self.reload()

    @safe
    def redo(self, all_rows):
        rows = self.rows if all_rows else self.selected()
        if not rows:
            QMessageBox.information(self, "复习空间", "先选择题目再开始练习。")
            return
        mode = "wrong_redo" if self.tabs.currentIndex() == 0 else "redo"
        result = self.window.api.request("sessions/redo", "POST", data={"uids": [row["uid"] for row in rows], "mode": mode})
        self.window.practice(result["session_id"])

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
        layout.addWidget(label("题库报告", "Title"))
        self.summary = label("", "Kicker")
        self.evidence = label("", "Muted")
        layout.addWidget(self.summary)
        layout.addWidget(self.evidence)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        self.issues = table(["试卷", "题型", "级别", "核查说明"])
        self.issues.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tabs.addTab(self.issues, "导入与核查")
        self.coverage = table(["试卷", "收录信息"])
        self.coverage.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        tabs.addTab(self.coverage, "逐套收录")

    @safe
    def reload(self):
        if not self.window.require_bank(False):
            self.summary.setText("下载题库后可查看导入报告。")
            return
        report = self.window.api.request("report", params={"exam": self.window.exam})
        summary = report.get("summary") or {}
        obj = summary.get("objective") or {}
        self.summary.setText(f"{summary.get('papers', 0)} 套试卷   ·   {summary.get('questions', 0)} 道题   ·   "
                             f"{obj.get('with_answers', 0) or 0} 道客观题有参考答案")
        status_names = {"external_agree": "外部资料一致", "disputed_resolved": "有分歧·已复核",
                        "disputed_unresolved": "有分歧·待裁定", "source_only": "仅来源答案", "manual": "已人工校正"}
        checks = report.get("answer_checks") or {}
        self.evidence.setText("  ·  ".join(f"{name} {checks[key]}" for key, name in status_names.items() if checks.get(key)))
        self.evidence.setVisible(bool(checks))
        set_rows(self.issues, [(paper_title(row), section_title(row), row.get("level") or row.get("status"),
                                row.get("message") or row.get("summary")) for row in report.get("issues", [])])
        set_rows(self.coverage, [(paper_title(row), " / ".join(f"{key} {value}" for key, value in row.items()
                                   if key not in {"paper_key", "year", "month", "set_no", "exam_type"}
                                   and isinstance(value, (str, int, float)) and value != ""))
                                  for row in report.get("papers", [])])


class Preferences(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        scroll, body = scroll_body()
        wrapper = QVBoxLayout(self)
        wrapper.setContentsMargins(0, 0, 0, 0)
        wrapper.addWidget(scroll)
        body.addWidget(label("设置与备份", "Title"))
        settings, content = box("Flat", 0, 11)
        content.addWidget(label("桌面与资料", "Heading"))
        theme = ChoiceBox()
        theme.setAccessibleName("界面外观")
        theme.addItem("浅色", False)
        theme.addItem("深色", True)
        theme.setCurrentIndex(int(bool(window.prefs.get("dark"))))
        theme.currentIndexChanged.connect(lambda _: window.set_theme(theme.currentData()))
        self.pdf = label(window.prefs.get("pdf_folder") or "尚未设置原卷目录", "Muted")
        self.cache = label("", "Muted")
        content.addLayout(toolbar(label("外观"), theme, None))
        content.addLayout(toolbar(button("设置 PDF 目录", self.choose_pdf), self.pdf))
        content.addWidget(self.cache)
        content.addLayout(toolbar(button("打开数据目录", lambda: opened_file(window.content.profile)),
                                  button("清除已缓存听力", self.clear_audio), None))
        content.addLayout(toolbar(button("选择本地素材包", window.choose_archive),
                                  button("打开素材下载页", lambda: QDesktopServices.openUrl(QUrl(
                                      "https://github.com/dkvkvk/cet-practice-native/releases/tag/cet-content-v1.5.0"))), None))
        self.sources = label("", "Muted")
        content.addWidget(self.sources)
        body.addWidget(settings)
        body.addWidget(divider())
        backups, content = box("Flat", 0, 11)
        content.addWidget(label("学习记录", "Heading"))
        content.addWidget(label("导出练习进度、错题、收藏、笔记、标记和词卡。可导入原版备份。", "Muted"))
        content.addLayout(toolbar(button("导出备份", self.export_backup, "Primary"), button("导入并合并", self.import_backup), None))
        body.addWidget(backups)
        body.addWidget(divider())
        tools, content = box("Flat", 0, 11)
        content.addWidget(label("导入、同步与更新", "Heading"))
        content.addLayout(toolbar(button("导入 ESQ 题库", window.choose_esq),
                                  button("局域网同步", window.show_lan), button("检查更新", window.show_updates), None))
        body.addWidget(tools)
        body.addStretch(1)

    def refresh(self):
        files = self.cached_audio()
        total = sum(file.stat().st_size for file in files)
        self.cache.setText(f"已缓存 {len(files)} 套听力 · {total / 1048576:.1f} MiB")
        configured = read_json(self.window.content.archive_paths, {})
        status = "、".join(dict.fromkeys(Path(path).name for path in configured.values()))
        self.sources.setText(f"已选本地素材包 · {status}" if status else "可选择已下载的 ZIP，程序会按需读取其中的资料。")

    @safe
    def choose_pdf(self):
        path = QFileDialog.getExistingDirectory(self, "选择原卷 PDF 目录", self.window.prefs.get("pdf_folder", ""))
        if path:
            self.window.prefs["pdf_folder"] = path
            self.window.save_prefs()
            self.pdf.setText(path)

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
        filename, _ = QFileDialog.getSaveFileName(self, "导出学习备份", f"CET-Practice-{datetime.now():%Y-%m-%d}.json", "备份 (*.json)")
        if not filename:
            return
        api = self.window.api
        data = api.request("backup/export") if api.client else None
        write_json(Path(filename), {"format": "cet-practice-qt-backup", "study": data, "vocabulary": list(self.window.book.items.values())})
        QMessageBox.information(self, "学习记录", "备份已保存。")

    @safe
    def import_backup(self):
        filename, _ = QFileDialog.getOpenFileName(self, "导入学习备份", "", "备份 (*.json)")
        if not filename:
            return
        data = read_json(Path(filename), None)
        if not isinstance(data, dict):
            raise ValueError("备份文件格式无效。")
        wrapped = data.get("format") == "cet-practice-qt-backup"
        api_data = data.get("study") if wrapped else data
        if api_data is not None and not self.window.require_bank():
            return
        if api_data is not None:
            self.window.api.request("backup/import", "POST", params={"merge": "true"}, data={"data": api_data})
        if wrapped and data.get("vocabulary"):
            self.window.book.merge(data["vocabulary"])
        QMessageBox.information(self, "学习记录", "已合并所选备份。")


class Window(QMainWindow):
    def __init__(self, profile):
        super().__init__()
        self.content = Content(profile)
        self.api = StudyAPI(self.content)
        self.book = WordBook(profile)
        self.settings = profile / "settings.json"
        self.prefs = read_json(self.settings, {})
        self.exam = self.prefs.get("exam", "cet6")
        if self.exam not in EXAMS:
            self.exam = "cet6"
        self.job = None
        self.esq_job = None
        self.current = "today"
        self.setWindowTitle("英语研习室 · CET Practice")
        self.setMinimumSize(1000, 650)
        self.resize(1290, 820)
        main = QWidget()
        shell = QHBoxLayout(main)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        sidebar, sidebar_body = box("Sidebar", 14, 4)
        sidebar.setFixedWidth(206)
        mark = label("英", "BrandMark")
        mark.setFixedSize(34, 34)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand = QVBoxLayout()
        brand.setSpacing(0)
        brand.addWidget(label("英语研习室", "Brand"))
        brand.addWidget(label("CET Practice", "Muted"))
        masthead = toolbar(mark)
        masthead.addLayout(brand, 1)
        sidebar_body.addLayout(masthead)
        sidebar_body.addSpacing(13)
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
            ("学习", (("today", "今日复习"), ("words", "背单词"), ("listening", "听力专项"), ("papers", "试卷库"))),
            ("复盘", (("review", "错题与收藏"), ("study", "薄弱项报告"), ("report", "题库报告"))),
            ("工具", (("assistant", "AI 学习助手"), ("settings", "设置与备份"))),
        ):
            sidebar_body.addWidget(label(group, "NavGroup"))
            for key, title in entries:
                nav = button(title, lambda name=key: self.go(name), "Nav")
                self.navigation[key] = nav
                sidebar_body.addWidget(nav)
            sidebar_body.addSpacing(7)
        sidebar_body.addStretch(1)
        sidebar_body.addWidget(divider())
        sidebar_body.addSpacing(5)
        self.status = label("词卡可离线使用", "Muted")
        sidebar_body.addWidget(self.status)
        shell.addWidget(sidebar)
        self.stack = QStackedWidget()
        self.papers = Papers(self)
        self.words = VocabularyPage(self.book, self.open_context, self.show_assistant)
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
        self.set_theme(self.prefs.get("dark", False), save=False)
        self.go("today")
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
            self.assistant = AssistantPanel(self.content.profile, lambda: coach_snapshot(self))
            self.assistant_page.layout().addWidget(self.assistant)
        return self.assistant

    def show_assistant(self, draft="", parent=None, task="general"):
        panel = self.assistant_panel()
        if not isinstance(parent, QDialog):
            self.go("assistant")
            panel.prepare(draft, task)
            return
        if panel.job is not None:
            QMessageBox.information(parent, "AI 学习助手", "已有一条回复正在生成，稍后可再打开这道题提问。")
            return
        dialog = QDialog(parent)
        dialog.setWindowTitle("AI 学习助手")
        dialog.resize(920, 690)
        dialog_layout = QVBoxLayout(dialog)
        dialog_layout.setContentsMargins(0, 0, 0, 0)
        dialog_layout.addWidget(panel)
        try:
            panel.prepare(draft, task)
            dialog.exec()
        finally:
            panel.cancel_reply()
            self.assistant_page.layout().addWidget(panel)
            dialog.deleteLater()

    def show_lan(self):
        LanDialog(self).exec()
        self.go(self.current)

    def show_updates(self):
        UpdateDialog(self).exec()

    def study_action(self, work):
        try:
            return work()
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "英语研习室", str(error))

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

    def set_theme(self, dark, save=True):
        application = QApplication.instance()
        application.setProperty("cetDarkTheme", bool(dark))
        application.setStyleSheet(stylesheet(dark))
        if save:
            self.prefs["dark"] = bool(dark)
            self.save_prefs()

    def change_exam(self, _):
        self.exam = self.selector.currentData()
        self.prefs["exam"] = self.exam
        self.save_prefs()
        if getattr(self, "stack", None):
            self.go(self.current)

    def go(self, section):
        if section == "listening" and self.exam == "kaoyan":
            self.selector.blockSignals(True)
            self.selector.setCurrentIndex(self.selector.findData("cet6"))
            self.selector.blockSignals(False)
            self.exam = "cet6"
            self.prefs["exam"] = self.exam
            self.save_prefs()
        self.current = section
        for key, control in self.navigation.items():
            control.setProperty("active", section == key)
            control.style().unpolish(control)
            control.style().polish(control)
        page = {"today": self.today, "papers": self.papers, "listening": self.papers, "words": self.words,
                "review": self.review, "study": self.study, "report": self.report, "settings": self.preferences,
                "assistant": self.assistant_page}[section]
        if section == "assistant":
            self.assistant_panel()
        self.stack.setCurrentWidget(page)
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
        dialog = Practice(self, sid)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
        self.go(self.current)

    def closeEvent(self, event):
        if self.job:
            self.job.stop.set()
        if self.esq_job:
            self.esq_job.stop.set()
        if self.assistant is not None:
            self.assistant.cancel_reply()
        self.api.close()
        event.accept()


def create_application():
    app = QApplication(sys.argv)
    app.setApplicationName("CET Practice")
    app.setApplicationVersion(VERSION)
    app.setStyle("Fusion")
    font = ASSETS / "CETStudySans.ttf"
    font_id = QFontDatabase.addApplicationFont(str(font)) if font.is_file() else -1
    names = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
    app.setFont(QFont(names[0] if names else "Microsoft YaHei UI" if sys.platform == "win32" else "Sans Serif", 10))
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
        QMessageBox.information(None, "英语研习室", "该学习资料已在另一个窗口中打开。")
        return 0
    try:
        window = Window(profile)
        window.show()
        return gui.exec()
    finally:
        lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
