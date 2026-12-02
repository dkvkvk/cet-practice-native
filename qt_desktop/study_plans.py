"""Daily review, recent results and user-configured mock sessions."""
from datetime import date, datetime
import time

from PySide6.QtWidgets import (QDialog, QFormLayout, QMessageBox, QSpinBox, QVBoxLayout, QWidget)

from runtime import EXAMS, exam_of, paper_title, section_title
from ui import ChoiceBox, HeroImage, box, button, label, scroll_body, set_rows, table, toolbar


def duration(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f"{minutes:02d}:{seconds:02d}"


def ranked_errors(window, section=None):
    if not window.api.client:
        return []
    eligible = (row for row in window.api.request("review/wrong")["wrong"]
                if not row.get("resolved") and exam_of(row) == window.exam
                and (section is None or row["section"] == section))
    return sorted(eligible, key=lambda row: (row["wrong_count"], row.get("last_wrong_at") or ""), reverse=True)


def coach_snapshot(window):
    now = time.time()
    words = window.book.items.values()
    facts = {"word_stats": {"词卡总数": len(words), "当前到期": sum(word["due"] <= now for word in words)}}
    if window.api.client:
        summary = window.api.request("stats/study", params={"exam": window.exam, "days": 7})
        facts["review_stats"] = {
            "考试": EXAMS[window.exam], "天数": 7, "交卷次数": summary["rounds"],
            "待复盘错题总数（不限日期）": len(ranked_errors(window)),
            "题型": [{"名称": section_title({"section": row["section"], "exam_type": window.exam}),
                     "正确": row["correct"], "可判分": row["correct"] + row["wrong"] + row["unanswered"],
                     "重复错题": row["repeat_wrong"]} for row in summary["sections"]],
        }
    return facts


class TodayPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.wrong = []
        self.pending_audio = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, body = scroll_body()
        outer.addWidget(scroll)
        banner, top = box("Hero", 22)
        self.budget = ChoiceBox()
        for minutes in (10, 20):
            self.budget.addItem(f"约 {minutes} 分钟", minutes)
        self.budget.currentIndexChanged.connect(lambda _: self.refresh())
        image = HeroImage()
        image.setMaximumHeight(165)
        intro = QVBoxLayout()
        intro.addStretch(1)
        intro.addWidget(label("今日复习", "Title"))
        self.caption = label("", "Muted")
        intro.addWidget(self.caption)
        intro.addLayout(toolbar(self.budget, button("AI 帮我安排", self.open_coach, "AccentSoft"),
                                button("查看试卷库", lambda: window.go("papers")), None))
        intro.addStretch(1)
        row = toolbar(image)
        row.insertLayout(0, intro, 3)
        row.setStretch(1, 2)
        top.addLayout(row)
        body.addWidget(banner)
        self.descriptions = []
        self.actions = []
        rows = (
            ("到期词卡", "开始词卡", self.start_words),
            ("待复盘错题", "重做错题", self.start_errors),
            ("未完成听力", "继续听力", self.resume_audio),
        )
        for title, action, callback in rows:
            card, content = box()
            heading = QVBoxLayout()
            heading.addWidget(label(title, "Heading"))
            description = label("", "Muted")
            heading.addWidget(description)
            self.descriptions.append(description)
            control = button(action, callback, "Primary")
            self.actions.append(control)
            row = toolbar(control)
            row.insertLayout(0, heading, 1)
            content.addLayout(row)
            body.addWidget(card)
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
        self.descriptions[0].setText(f"{due} 张到期 · 本轮安排 {min(due, self.budget.currentData())} 张")
        self.descriptions[1].setText(f"{len(self.wrong)} 道待巩固 · 本轮安排 {min(len(self.wrong), self.error_limit())} 道，优先重复错题"
                                     if self.window.api.client else "准备题库后，可按当前考试安排错题复盘。")
        available_audio = bool(self.pending_audio and self.window.content.audio_available(self.pending_audio["audio_path"]))
        self.descriptions[2].setText(f"{paper_title(self.pending_audio)} · 已听至 {duration(self.pending_audio['audio_pos'])}"
                                     if available_audio else "当前考试暂无可续做的听力。")
        for control, available in zip(self.actions, (due > 0, bool(self.wrong), available_audio)):
            control.setEnabled(available)

    def error_limit(self):
        return 3 if self.budget.currentData() == 10 else 6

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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 16, 26, 18)
        layout.addWidget(label("薄弱项报告", "Title"))
        self.period = ChoiceBox()
        self.period.addItem("近 7 天", 7)
        self.period.addItem("近 30 天", 30)
        self.period.currentIndexChanged.connect(lambda _: window.study_action(self.refresh))
        summary, body = box()
        self.summary = label("", "Heading")
        self.summary.setWordWrap(False)
        body.addLayout(toolbar(self.summary, None, self.period))
        self.hint = label("", "Muted")
        body.addWidget(self.hint)
        self.training = button("练习薄弱题型", lambda: window.study_action(self.train), "Primary")
        body.addLayout(toolbar(self.training, button("用 AI 制订复盘计划", lambda: window.show_assistant(
            "请按近 7 天的薄弱题型给我一份有明确练习量的复盘计划。", self, "coach"), "AccentSoft"), None))
        layout.addWidget(summary)
        self.results = table(["题型", "正确率", "正确 / 可判分", "重复错题", "模考平均用时"])
        layout.addWidget(self.results, 1)

    def refresh(self):
        report = self.window.api.request("stats/study", params={"exam": self.window.exam, "days": self.period.currentData()}) if self.window.api.client else {"rounds": 0, "sections": []}
        self.summary.setText(f"{report['rounds']} 次已交卷练习")
        def total(row):
            return row["correct"] + row["wrong"] + row["unanswered"]

        rows = report["sections"]
        candidates = [row for row in rows if total(row) >= 3 and row["correct"] < total(row)]
        self.weak = min(candidates, key=lambda row: (row["correct"] / total(row), -row["repeat_wrong"])) if candidates else None
        self.hint.setText(f"优先复盘 {self.section(self.weak['section'])}。正确率按可判分题目计算，含漏答。"
                          if self.weak else "交卷后按题型汇总。至少完成 3 道同题型的可判分题，才纳入薄弱项排序。")
        set_rows(self.results, [(self.section(row["section"]), f"{row['correct'] / total(row):.1%}" if total(row) else "—",
                                 f"{row['correct']} / {total(row)}", row["repeat_wrong"],
                                 duration(row["timed_seconds"] / row["timed_rounds"]) if row["timed_rounds"] else "—")
                                for row in rows])
        self.training.setEnabled(bool(self.weak))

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
        self.setWindowTitle("设置限时模考")
        self.setMinimumWidth(465)
        outer = QVBoxLayout(self)
        outer.addWidget(label("分区倒计时", "Title"))
        outer.addWidget(label(paper_title(paper), "Muted"))
        form = QFormLayout()
        outer.addLayout(form)
        defaults = {"writing": 30, "listening": 25, "cloze": 12, "matching": 12,
                    "reading1": 18, "reading2": 18, "translation": 25}
        self.controls = {}
        for section in dict.fromkeys(q["section"] for q in questions):
            control = QSpinBox()
            control.setRange(1, 120)
            control.setValue(defaults.get(section, 15))
            control.setSuffix(" 分钟")
            form.addRow(section_title(next(q for q in questions if q["section"] == section)), control)
            self.controls[section] = control
        outer.addWidget(label("这里是可调整的练习时限。某个分区到时后会锁定，所有分区到时会自动交卷。", "Muted"))
        outer.addLayout(toolbar(None, button("取消", self.reject), button("开始模考", self.accept, "Primary")))

    def limits(self):
        return {section: control.value() * 60 for section, control in self.controls.items()}
