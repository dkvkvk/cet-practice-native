"""Daily review, recent results and user-configured mock sessions."""
from datetime import date, datetime
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractSpinBox, QDialog, QFormLayout, QGridLayout, QHBoxLayout,
                               QSpinBox, QVBoxLayout, QWidget)

from runtime import EXAMS, exam_of, paper_title, section_title
from ui import SegmentedOptions, box, button, divider, label, progress_bar, scroll_body, set_rows, table, theme_colors, toolbar
from vocab_study import all_missed_letters, daily_summary, goal_calendar, spelling_days, study_streak, top_missed_letters
from cloud_sync import review_mastery


def duration(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f"{minutes:02d}:{seconds:02d}"


def ranked_errors(window, section=None):
    if not window.api.client:
        return []
    rows = window.api.request("review/wrong")["wrong"]
    mastered = review_mastery(window, rows)
    eligible = (row for row in rows
                if not mastered.get(row["uid"], row.get("resolved")) and exam_of(row) == window.exam
                and (section is None or row["section"] == section))
    return sorted(eligible, key=lambda row: (row["wrong_count"], row.get("last_wrong_at") or ""), reverse=True)


def coach_snapshot(window):
    now = time.time()
    words = list(window.book.items.values())
    due_list = sorted((w for w in words if w["due"] <= now), key=lambda w: w["due"])
    facts = {
        "exam": EXAMS[window.exam],
        "word_stats": {
            "词卡总数": len(words),
            "当前到期": len(due_list),
            "已掌握": sum(1 for w in words if w.get("stage", 0) >= 3),
            "学习中": sum(1 for w in words if 0 < w.get("stage", 0) < 3),
        },
        "due_words": [
            {
                "term": w["term"],
                "meaning": w.get("meaning", ""),
                "stage": w.get("stage", 0),
                "sentence": (w.get("contexts") or [{}])[0].get("sentence", ""),
            }
            for w in due_list[:20]
        ],
        "vocabulary": [
            {"term": w["term"], "meaning": w.get("meaning", ""), "stage": w.get("stage", 0)}
            for w in sorted(words, key=lambda item: item["term"].casefold())[:400]
        ],
    }
    if window.api.client:
        wrong_rows = ranked_errors(window)
        for days, field in ((7, "review_stats"), (30, "review_stats_30d")):
            summary = window.api.request("stats/study", params={"exam": window.exam, "days": days})
            facts[field] = {
                "考试": EXAMS[window.exam],
                "天数": days,
                "交卷次数": summary["rounds"],
                "待复盘错题总数（不限日期）": len(wrong_rows),
                "题型": [
                    {
                        "名称": section_title({"section": row["section"], "exam_type": window.exam}),
                        "正确": row["correct"],
                        "可判分": row["correct"] + row["wrong"] + row["unanswered"],
                        "重复错题": row["repeat_wrong"],
                    }
                    for row in summary["sections"]
                ],
            }
        facts["wrong_questions"] = [
            {
                "section": row.get("section", ""),
                "section_name": section_title(row),
                "paper": paper_title(row),
                "q_no": row.get("q_no"),
                "wrong_count": row.get("wrong_count", 1),
                "stem": (row.get("preview") or row.get("stem") or "").replace("\n", " ")[:180],
            }
            for row in wrong_rows[:30]
        ]
    return facts


class TodayPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.wrong = []
        self.pending_audio = None
        self.priority = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, body = scroll_body()
        outer.addWidget(scroll)
        header, intro = box("Flat", 0, 6)
        intro.addWidget(label("今日日课", "Title"))
        self.caption = label("", "Muted")
        intro.addWidget(self.caption)
        body.addWidget(header)

        goal, goal_body = box("Card", 18, 8)
        self.daily_goal_text = label("", "RowTitle")
        self.daily_goal_progress = progress_bar()
        goal_body.addWidget(self.daily_goal_text)
        goal_body.addWidget(self.daily_goal_progress)
        body.addWidget(goal)

        plan, plan_body = box("Card", 20, 13)
        plan_body.addWidget(label("本轮复习", "Heading"))
        self.budget = SegmentedOptions((("10 分钟", 10), ("20 分钟", 20)))
        self.budget.setAccessibleName("本轮复习时长")
        self.budget.currentIndexChanged.connect(lambda _: self.refresh())
        self.plan_note = label("", "Muted")
        self.plan_note.setWordWrap(False)
        self.primary = button("开始复习", self.start_priority, "Primary")
        self.primary.setMinimumWidth(129)
        plan_body.addLayout(toolbar(self.budget, self.plan_note, None, self.primary))
        body.addWidget(plan)

        tasks, task_body = box("Card", 22, 14)
        task_body.addWidget(label("待复习任务", "Heading"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(1, 1)
        self.descriptions = []
        self.actions = []
        self.activations = (self.start_words, self.start_errors, self.resume_audio)
        rows = (
            ("到期词卡", "复习单词"),
            ("待复盘错题", "重做错题"),
            ("未完成听力", "继续听力"),
        )
        for index, ((title, action), callback) in enumerate(zip(rows, self.activations)):
            description = label("", "Muted")
            self.descriptions.append(description)
            control = button(action, callback)
            control.setMinimumWidth(112)
            self.actions.append(control)
            grid.addWidget(label(title, "RowTitle"), index * 2, 0)
            grid.addWidget(description, index * 2, 1)
            grid.addWidget(control, index * 2, 2)
            if index < len(rows) - 1:
                grid.addWidget(divider(), index * 2 + 1, 0, 1, 3)
        task_body.addLayout(grid)
        body.addWidget(tasks)
        body.addLayout(toolbar(button("AI 安排计划", self.open_coach, "AccentSoft"), None))
        body.addStretch(1)

    def refresh(self):
        now = time.time()
        due = sum(word["due"] <= now for word in self.window.book.items.values())
        today = date.today()
        reviewed = sum(word.get("reviewed_at", 0) > 0
                       and datetime.fromtimestamp(word["reviewed_at"]).date() == today for word in self.window.book.items.values())
        self.wrong = ranked_errors(self.window)
        self.pending_audio = self.window.api.request("stats/unfinished-listening", params={"exam": self.window.exam})["session"] if self.window.api.client else None
        self.caption.setText(f"{today.month} 月 {today.day} 日 · 今天已复习 {reviewed} 张词卡")
        study = self.window.book.study
        goal = study.setting("daily_goal")
        words = daily_summary(study.data, 1, today)["words"]
        self.daily_goal_text.setText(f"今日已拼 {words} / {goal} 词 · 连续 {study_streak(study.data, today)} 天")
        self.daily_goal_progress.setAccessibleName(self.daily_goal_text.text())
        self.daily_goal_progress.setMaximum(goal)
        self.daily_goal_progress.setValue(min(words, goal))
        self.descriptions[0].setText(f"{due} 张到期")
        self.descriptions[1].setText(f"{len(self.wrong)} 道待巩固"
                                     if self.window.api.client else "准备题库后，可按当前考试安排错题复盘。")
        available_audio = bool(self.pending_audio and self.window.content.audio_available(self.pending_audio["audio_path"]))
        self.descriptions[2].setText(f"{paper_title(self.pending_audio)} · 已听至 {duration(self.pending_audio['audio_pos'])}"
                                     if available_audio else "当前考试暂无可续做的听力。")
        ready = (due > 0, bool(self.wrong), available_audio)
        for control, available in zip(self.actions, ready):
            control.setEnabled(available)
        self.priority = next((index for index, available in enumerate(ready) if available), None)
        if self.priority is None:
            self.plan_note.setText("当前没有待复习项目")
            self.primary.setText("查看试卷")
        else:
            self.plan_note.setText(f"{sum(ready)} 项待复习")
            self.primary.setText("开始复习 →")

    def error_limit(self):
        return 3 if self.budget.currentData() == 10 else 6

    def start_priority(self):
        if self.priority is None:
            self.window.go("papers")
        else:
            self.activations[self.priority]()

    def open_coach(self):
        self.window.show_assistant(f"我今天有 {self.budget.currentData()} 分钟，请帮我安排英语复习。", self, "coach")

    def start_words(self):
        self.window.go("words")
        self.window.words.start(limit=self.budget.currentData())

    def start_errors(self):
        def work():
            selected = [row["uid"] for row in self.wrong[:self.error_limit()]]
            if selected:
                result = self.window.api.request("sessions/redo", "POST", data={"uids": selected, "mode": "wrong_redo"})
                self.window.practice(result["session_id"])
        self.window.study_action(work)

    def resume_audio(self):
        if self.pending_audio:
            self.window.study_action(lambda: self.window.practice(self.pending_audio["id"]))


class StudyReport(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.weak = None
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        scroll, layout = scroll_body()
        shell.addWidget(scroll)
        self.period = SegmentedOptions((("近 7 天", 7), ("近 30 天", 30)))
        self.period.setAccessibleName("统计时间范围")
        self.period.currentIndexChanged.connect(lambda _: window.study_action(self.refresh))
        layout.addLayout(toolbar(label("学情析微", "Title"), None, self.period))
        calendar, calendar_body = box("Card", 18, 10)
        self.goal_period = SegmentedOptions((("近 14 天", 14), ("近 30 天", 30)))
        self.goal_period.setAccessibleName("目标统计时间范围")
        self.goal_period.currentIndexChanged.connect(lambda _: self.refresh_calendar())
        calendar_body.addLayout(toolbar(label("每日目标达成日历", "Heading"), None, self.goal_period))
        self.goal_summary = label("", "RowTitle")
        calendar_body.addWidget(self.goal_summary)
        calendar_grid = QGridLayout()
        calendar_grid.setSpacing(5)
        self.goal_tiles = [label("") for _ in range(30)]
        for index, tile in enumerate(self.goal_tiles):
            tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tile.setMinimumHeight(29)
            calendar_grid.addWidget(tile, index // 7, index % 7)
        calendar_body.addLayout(calendar_grid)
        self.goal_legend = [label(name) for name in ("未练习", "进行中", "已达标")]
        calendar_body.addLayout(toolbar(*self.goal_legend, None))
        layout.addWidget(calendar)
        spelling, spelling_body = box("Card", 18, 10)
        self.spelling_period = SegmentedOptions((("近 14 天", 14), ("近 30 天", 30)))
        self.spelling_period.setAccessibleName("拼写统计时间范围")
        self.spelling_period.currentIndexChanged.connect(lambda _: self.refresh_spelling())
        spelling_body.addLayout(toolbar(label("词汇拼写", "Heading"), None, self.spelling_period))
        self.spelling_stats = label("", "Muted")
        self.spelling_stats.setAccessibleName("拼写统计")
        spelling_body.addWidget(self.spelling_stats)
        grid = QGridLayout()
        grid.setSpacing(5)
        self.spelling_tiles = [label("") for _ in range(30)]
        for index, tile in enumerate(self.spelling_tiles):
            tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tile.setMinimumHeight(29)
            tile.setWordWrap(False)
            grid.addWidget(tile, index // 7, index % 7)
        spelling_body.addLayout(grid)
        spelling_body.addWidget(label("累计易错字母", "RowTitle"))
        self.spelling_mistakes = label("", "Muted")
        self.spelling_mistakes.setAccessibleName("累计易错字母排行")
        spelling_body.addWidget(self.spelling_mistakes)
        spelling_body.addWidget(label("QWERTY 键位错按热力图", "RowTitle"))
        self.qwerty_keys = {}
        key_font = QFont("Consolas", 9)
        key_font.setStyleHint(QFont.StyleHint.Monospace)
        key_font.setBold(True)
        qwerty_box = QVBoxLayout()
        qwerty_box.setSpacing(5)
        for row_keys in ("QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"):
            row_layout = QHBoxLayout()
            row_layout.setSpacing(5)
            row_layout.addStretch(1)
            for ch in row_keys:
                keycap = label(ch)
                keycap.setFont(key_font)
                keycap.setAlignment(Qt.AlignmentFlag.AlignCenter)
                keycap.setFixedSize(40, 36)
                keycap.setWordWrap(False)
                row_layout.addWidget(keycap)
                self.qwerty_keys[ch] = keycap
            row_layout.addStretch(1)
            qwerty_box.addLayout(row_layout)
        spelling_body.addLayout(qwerty_box)
        layout.addWidget(spelling)
        results, chart_body = box("Card", 18, 12)
        chart_body.addWidget(label("各题型正确率", "Heading"))
        self.summary = label("", "Muted")
        chart_body.addWidget(self.summary)
        self.chart = QGridLayout()
        self.chart.setColumnStretch(1, 1)
        self.chart.setHorizontalSpacing(16)
        self.chart.setVerticalSpacing(12)
        chart_body.addLayout(self.chart)
        layout.addWidget(results)
        summary, body = box("Card", 18, 10)
        body.addWidget(label("优先复习", "Heading"))
        self.hint = label("", "Muted")
        body.addWidget(self.hint)
        self.training = button("练习薄弱题型", lambda: window.study_action(self.train), "Primary")
        self.detail = button("查看统计明细", self.toggle_details, "Quiet")
        body.addLayout(toolbar(self.detail, None, button("AI 制订计划", lambda: window.show_assistant(
            "请按近 7 天的薄弱题型给我一份有明确练习量的复盘计划。", self, "coach"), "AccentSoft"), self.training))
        layout.addWidget(summary)
        self.results = table(["题型", "正确率", "正确 / 可判分", "重复错题", "模考平均用时"])
        self.results.setMinimumHeight(246)
        self.results.hide()
        layout.addWidget(self.results, 1)
        layout.addStretch(0)

    def refresh_spelling(self):
        study = self.window.book.study.data
        self.refresh_calendar()
        days = self.spelling_period.currentData()
        metrics = daily_summary(study, days)
        accuracy = f"{metrics['accuracy']}%" if metrics["accuracy"] is not None else "—"
        self.spelling_stats.setText(
            f"拼对 {metrics['words']} 词 · 完成 {metrics['rounds']} 轮 · 按键正确率 {accuracy} · {metrics['wpm']} WPM"
            if metrics["keystrokes"] or metrics["rounds"] else "完成拼写或默写后，这里会汇总练习量与按键正确率。")
        colors = theme_colors()
        accent, sheet = QColor(colors["accent"]), QColor(colors["sheet"])
        fills = [colors["faint"]]
        for strength in (0.12, 0.22, 0.34):
            fills.append(QColor.fromRgbF(*(base + strength * (ink - base)
                                         for base, ink in zip(sheet.getRgbF()[:3], accent.getRgbF()[:3]))).name())
        activity = spelling_days(study, days)
        for index, tile in enumerate(self.spelling_tiles):
            tile.setVisible(index < days)
            if index < days:
                day, keys = activity[index]
                level = 0 if not keys else 1 if keys < 20 else 2 if keys < 60 else 3
                detail = f"{day.isoformat()} · {keys} 次按键"
                tile.setText(day.strftime("%m/%d"))
                tile.setToolTip(detail)
                tile.setAccessibleName(detail)
                tile.setStyleSheet(f"background: {fills[level]}; color: {colors['ink']};"
                                   f"border: 1px solid {colors['border']}; border-radius: 9px;")
        mistakes = top_missed_letters(study)
        self.spelling_mistakes.setText("    ".join(f"{index}  {key} × {hits}" for index, (key, hits) in enumerate(mistakes, 1))
                                       if mistakes else "暂无错按字母。")
        all_missed = all_missed_letters(study)
        max_missed = max(all_missed.values(), default=0)
        danger = QColor(colors["danger"])
        key_fills = [colors["faint"]]
        for strength in (0.15, 0.30, 0.46):
            key_fills.append(QColor.fromRgbF(*(base + strength * (ink - base)
                                             for base, ink in zip(sheet.getRgbF()[:3], danger.getRgbF()[:3]))).name())
        for ch, keycap in self.qwerty_keys.items():
            hits = all_missed.get(ch, 0)
            lvl = 0 if not hits or not max_missed else 1 if hits / max_missed <= 0.34 else 2 if hits / max_missed <= 0.67 else 3
            detail = f"{ch} 键 · 累计错按 {hits} 次"
            keycap.setText(f"{ch}\n{hits}" if hits else ch)
            keycap.setToolTip(detail)
            keycap.setAccessibleName(detail)
            border = colors["danger"] if lvl >= 2 else colors["border"]
            keycap.setStyleSheet(f"background: {key_fills[lvl]}; color: {colors['ink']};"
                                 f"border: 1px solid {border}; border-radius: 8px; font-size: 11px;")

    def refresh_calendar(self):
        days = self.goal_period.currentData()
        result = goal_calendar(self.window.book.study.data, days)
        self.goal_summary.setText(f"每天 {result['goal']} 词 · 达标 {result['attained']} 天（{result['rate']}%）"
                                  f" · 当前连续 {result['current']} 天 · 最长连续 {result['longest']} 天")
        colors = theme_colors()
        options = {"none": ("未练习", colors["faint"], colors["border"]),
                   "active": ("进行中", colors["faint"], colors["accent"]),
                   "met": ("已达标", colors["success_bg"], colors["success"])}
        def paint(widget, status):
            _, fill, border = options[status]
            widget.setStyleSheet(f"background:{fill}; color:{colors['ink']}; border:1px solid {border};"
                                 "border-radius:11px; padding:2px 6px;")
        for status, label_widget in zip(options, self.goal_legend):
            paint(label_widget, status)
        for index, tile in enumerate(self.goal_tiles):
            tile.setVisible(index < days)
            if index >= days:
                continue
            entry = result["entries"][index]
            day, status = entry["day"], entry["status"]
            name = options[status][0]
            detail = f"{day} · {name} · {entry['words']} / {result['goal']} 词"
            tile.setText(day[5:].replace("-", "/"))
            tile.setAccessibleName(detail)
            tile.setToolTip(detail)
            paint(tile, status)

    def refresh(self):
        self.refresh_spelling()
        report = self.window.api.request("stats/study", params={"exam": self.window.exam, "days": self.period.currentData()}) if self.window.api.client else {"rounds": 0, "sections": []}
        self.summary.setText(f"{report['rounds']} 次已交卷练习")
        def total(row):
            return row["correct"] + row["wrong"] + row["unanswered"]

        rows = report["sections"]
        if not rows:
            self.summary.setText("交卷后会在这里显示各题型正确率。")
        candidates = [row for row in rows if total(row) >= 3 and row["correct"] < total(row)]
        self.weak = min(candidates, key=lambda row: (row["correct"] / total(row), -row["repeat_wrong"])) if candidates else None
        self.hint.setText(f"{self.section(self.weak['section'])} · 正确率 {self.weak['correct'] / total(self.weak):.1%}"
                          f" · 重复错题 {self.weak['repeat_wrong']} 道"
                          if self.weak else "交卷后按题型汇总。至少完成 3 道同题型的可判分题，才纳入薄弱项排序。")
        while self.chart.count():
            widget = self.chart.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        for index, row in enumerate(rows):
            rate = row["correct"] / total(row) if total(row) else None
            self.chart.addWidget(label(self.section(row["section"])), index, 0)
            self.chart.addWidget(progress_bar(1000, round(rate * 1000) if rate is not None else 0, row is self.weak), index, 1)
            self.chart.addWidget(label(f"{rate:.0%}" if rate is not None else "—", "Kicker"), index, 2)
        set_rows(self.results, [(self.section(row["section"]), f"{row['correct'] / total(row):.1%}" if total(row) else "—",
                                 f"{row['correct']} / {total(row)}", row["repeat_wrong"],
                                 duration(row["timed_seconds"] / row["timed_rounds"]) if row["timed_rounds"] else "—")
                                for row in rows])
        self.training.setEnabled(bool(self.weak))

    def toggle_details(self):
        visible = self.results.isHidden()
        self.results.setVisible(visible)
        self.detail.setText("收起统计明细" if visible else "查看统计明细")

    def section(self, section):
        return section_title({"section": section, "exam_type": self.window.exam})

    def train(self):
        if not self.weak:
            return
        section = self.weak["section"]
        wrong = ranked_errors(self.window, section)[:8]
        api = self.window.api
        if wrong:
            answer = api.request("sessions/redo", "POST", data={"uids": [row["uid"] for row in wrong], "mode": "wrong_redo"})
        else:
            papers = api.request("papers", params={"exam": self.window.exam})["papers"]
            if section == "listening":
                row = next((row for row in papers if self.window.content.audio_available(row.get("audio_path"))), None)
                if row is None:
                    raise RuntimeError("这一题库暂时没有可播放的听力。")
                questions = api.request(f"papers/{row['paper_key']}")["questions"]
                answer = api.request("sessions/redo", "POST", data={
                    "uids": [q["uid"] for q in questions if q["section"] == "listening"], "mode": "redo"})
            else:
                kind = "reading" if section in {"reading1", "reading2"} else section
                keys = [row["paper_key"] for row in papers if section in row["question_counts"]]
                payload = {"paper_keys": keys, "kind": kind}
                if kind == "reading":
                    payload["reading_section"] = section
                answer = api.request("sessions/passage", "POST", data=payload)
        self.window.practice(answer["session_id"])


class MockSetup(QDialog):
    def __init__(self, parent, paper, questions):
        super().__init__(parent)
        self.setWindowTitle("模考设置")
        self.resize(690, 560)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 20, 26, 22)
        outer.addWidget(label("模考设置", "Title"))
        outer.addWidget(label("确认试卷及各区时限后开始。", "Muted"))
        card, content = box("Card", 20, 10)
        content.addWidget(label("考试配置", "Heading"))
        content.addWidget(label(paper_title(paper)))
        content.addWidget(divider())
        content.addWidget(label("分区计时", "Heading"))
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(7)
        content.addLayout(form)
        defaults = {"writing": 30, "listening": 25, "cloze": 12, "matching": 12,
                    "reading1": 18, "reading2": 18, "translation": 25}
        self.controls = {}
        self.total = label("", "Heading")
        for section in dict.fromkeys(q["section"] for q in questions):
            control = QSpinBox()
            control.setRange(1, 120)
            control.setValue(defaults.get(section, 15))
            control.setSuffix(" 分钟")
            control.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            control.valueChanged.connect(self.update_total)
            form.addRow(section_title(next(q for q in questions if q["section"] == section)), control)
            self.controls[section] = control
        content.addWidget(divider())
        content.addWidget(self.total)
        content.addWidget(label("分区到时会锁定。所有分区到时会自动交卷。", "Muted"))
        content.addLayout(toolbar(None, button("取消", self.reject), button("开始模考", self.accept, "Primary")))
        outer.addWidget(card, 1)
        self.update_total()

    def update_total(self, _=0):
        self.total.setText(f"总计 {sum(control.value() for control in self.controls.values())} 分钟")

    def limits(self):
        return {section: control.value() * 60 for section, control in self.controls.items()}
