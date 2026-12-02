"""Per-section time accounting and native review for a mock exam."""
from collections import Counter
import math
import time

from PySide6.QtWidgets import QCheckBox, QDialog, QGridLayout, QHBoxLayout, QMessageBox, QVBoxLayout

from runtime import paper_title, read_json, section_title, write_json
from study_plans import duration
from ui import box, button, label, metric_strip, progress_bar, scroll_body, set_rows, table, toolbar


class MockClock:
    def __init__(self, config):
        self.limits = dict(config["limits"])
        self.used = dict(config["used"])
        self.section = None
        self.started = time.monotonic()

    def elapsed(self, section, now):
        current = now - self.started if section == self.section else 0
        return min(self.limits[section], self.used[section] + current)

    def enter(self, section):
        if section != self.section:
            now = time.monotonic()
            if self.section is not None:
                self.used[self.section] = self.elapsed(self.section, now)
            self.section = section
            self.started = now

    def snapshot(self):
        now = time.monotonic()
        return {section: int(self.elapsed(section, now)) for section in self.limits}

    def remaining(self, section):
        return math.ceil(self.limits[section] - self.elapsed(section, time.monotonic()))


RUBRICS = {
    "writing": ("切题并完成题目要求", "结构清晰，段落有衔接", "表达准确，用词自然", "已检查拼写与语法"),
    "translation": ("关键信息齐全", "句间逻辑和语气准确", "译文自然流畅", "已检查遗漏和歧义"),
}


class MockReport(QDialog):
    def __init__(self, parent, profile, session, questions):
        super().__init__(parent)
        self.setWindowTitle("模考复盘")
        self.resize(1070, 720)
        self.path = profile / "mock-assessment.json"
        self.key = session["session_key"]
        wrapper = QVBoxLayout(self)
        wrapper.setContentsMargins(0, 0, 0, 0)
        scroll, body = scroll_body()
        wrapper.addWidget(scroll)
        body.addWidget(label("模考复盘", "Title"))
        body.addWidget(label(f"{paper_title(parent.paper)} · 已交卷", "Muted"))
        result = session.get("result") or {}
        result_rows = result.get("detail") or {}
        used, limits = session["mock"]["used"], session["mock"]["limits"]
        correct = result.get("correct", 0)
        total = correct + result.get("wrong", 0) + result.get("unanswered", 0)
        score = result.get("score") or {}
        stats, values = metric_strip(("客观题正确率", "答对 / 客观题总数", "总用时"))
        for control, value in zip(values, (f"{correct / total:.0%}" if total else "—", f"{correct} / {total}",
                                            duration(sum(used.values())))):
            control.setText(value)
        body.addLayout(stats)
        if score.get("total"):
            body.addWidget(label(f"考研客观题参考分 {score['earned']} / {score['total']}", "Muted"))
        split = QHBoxLayout()
        split.setSpacing(12)
        chart, chart_body = box("Card", 16, 13)
        chart_body.addWidget(label("各区用时", "Heading"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(13)
        grid.setColumnStretch(1, 1)
        chart_body.addLayout(grid)
        chart_body.addStretch(1)
        split.addWidget(chart, 1)
        self.results = table(["分区", "正确率", "正确", "错误", "未答", "实用时间 / 时限"])
        self.results.setMinimumHeight(231)
        names = {q["section"]: section_title(q) for q in questions}
        by_section = {key: Counter() for key in limits}
        for q in questions:
            verdict = result_rows.get(q["uid"], {}).get("verdict")
            if verdict:
                by_section[q["section"]][verdict] += 1
        rows = []
        for index, (section, limit) in enumerate(limits.items()):
            counts = by_section[section]
            scorable = counts["correct"] + counts["wrong"] + counts["unanswered"]
            rows.append((names.get(section, section), f"{counts['correct'] / scorable:.1%}" if scorable else "—",
                         counts["correct"] if scorable else "—", counts["wrong"] if scorable else "—",
                         counts["unanswered"] if scorable else "—", f"{duration(used[section])} / {duration(limit)}"))
            grid.addWidget(label(names.get(section, section)), index, 0)
            grid.addWidget(progress_bar(limit, used[section]), index, 1)
            grid.addWidget(label(f"{duration(used[section])} / {duration(limit)}", "Muted"), index, 2)
        set_rows(self.results, rows)
        self.results.hide()
        self.rubric = {}
        saved = read_json(self.path, {}).get(self.key, {})
        assessment, content = box("Card", 16, 8)
        content.addWidget(label("主观题自评", "Heading"))
        for section, criteria in RUBRICS.items():
            if section not in limits:
                continue
            content.addWidget(label(names.get(section, section), "Kicker"))
            checks = [QCheckBox(text) for text in criteria]
            for index, check in enumerate(checks):
                check.setChecked(index in saved.get(section, []))
                content.addWidget(check)
            self.rubric[section] = checks
        if self.rubric:
            content.addLayout(toolbar(None, button("保存自评", self.save)))
        else:
            content.addWidget(label("本套试卷没有写作或翻译自评项。", "Muted"))
        content.addStretch(1)
        split.addWidget(assessment, 1)
        body.addLayout(split)
        self.first_wrong = next((i for i, q in enumerate(questions)
                                 if result_rows.get(q["uid"], {}).get("verdict") == "wrong"), None)
        errors = button("进入错题复盘", self.open_errors, "Primary")
        errors.setEnabled(self.first_wrong is not None)
        body.addLayout(toolbar(button("返回练习", self.reject), button("查看分区明细", self.toggle_details, "Quiet"),
                               None, errors))
        body.addWidget(self.results)
        body.addStretch(1)

    def toggle_details(self):
        self.results.setVisible(self.results.isHidden())

    def open_errors(self):
        if self.first_wrong is not None:
            self.parent().goto(self.first_wrong)
            self.accept()

    def save(self):
        try:
            saved = read_json(self.path, {})
            saved[self.key] = {section: [index for index, check in enumerate(checks) if check.isChecked()]
                               for section, checks in self.rubric.items()}
            write_json(self.path, saved)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "模考复盘", str(error))
            return
        self.accept()
