"""Per-section time accounting and native review for a mock exam."""
from collections import Counter
import math
import time

from PySide6.QtWidgets import QCheckBox, QDialog, QMessageBox, QVBoxLayout

from runtime import read_json, section_title, write_json
from study_plans import duration
from ui import box, button, label, set_rows, table, toolbar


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
        self.resize(815, 610)
        self.path = profile / "mock-assessment.json"
        self.key = session["session_key"]
        body = QVBoxLayout(self)
        body.setContentsMargins(24, 18, 24, 20)
        body.addWidget(label("模考复盘", "Title"))
        result = session.get("result") or {}
        result_rows = result.get("detail") or {}
        used, limits = session["mock"]["used"], session["mock"]["limits"]
        correct = result.get("correct", 0)
        total = correct + result.get("wrong", 0) + result.get("unanswered", 0)
        score = result.get("score") or {}
        caption = f"客观题参考分 {correct} / {total}"
        if score.get("total"):
            caption = f"考研客观题参考分 {score['earned']} / {score['total']}"
        body.addWidget(label(caption + f" · 用时 {duration(sum(used.values()))}", "Kicker"))
        results = table(["分区", "正确率", "正确", "错误", "未答", "实用时间 / 时限"])
        names = {q["section"]: section_title(q) for q in questions}
        by_section = {key: Counter() for key in limits}
        for q in questions:
            verdict = result_rows.get(q["uid"], {}).get("verdict")
            if verdict:
                by_section[q["section"]][verdict] += 1
        rows = []
        for section, limit in limits.items():
            counts = by_section[section]
            scorable = counts["correct"] + counts["wrong"] + counts["unanswered"]
            rows.append((names.get(section, section), f"{counts['correct'] / scorable:.1%}" if scorable else "—",
                         counts["correct"] if scorable else "—", counts["wrong"] if scorable else "—",
                         counts["unanswered"] if scorable else "—", f"{duration(used[section])} / {duration(limit)}"))
        set_rows(results, rows)
        body.addWidget(results, 1)
        self.rubric = {}
        saved = read_json(self.path, {}).get(self.key, {})
        for section, criteria in RUBRICS.items():
            if section not in limits:
                continue
            card, content = box("Card", 12, 4)
            content.addWidget(label(names.get(section, section) + "自评", "Heading"))
            checks = [QCheckBox(text) for text in criteria]
            for index, check in enumerate(checks):
                check.setChecked(index in saved.get(section, []))
            content.addLayout(toolbar(*checks))
            body.addWidget(card)
            self.rubric[section] = checks
        body.addLayout(toolbar(None, button("关闭", self.reject), button("保存自评", self.save, "Primary")))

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
