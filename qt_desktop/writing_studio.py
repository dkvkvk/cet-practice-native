"""Native writing practice. Only compositions travel through cloud sync."""
import difflib
import math
import random
import re
import time
import uuid
from collections import Counter

from PySide6.QtCore import Qt, QSize, QThreadPool, QTimer
from PySide6.QtGui import QPixmap, QIcon
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from cloud_sync import loaded_web_records, merge_web_records, web_records_path
from runtime import ASSETS, read_json, write_json
from ui import Job, button, label

GUIDE = read_json(ASSETS / "writing-guide.json", {})
EXAMS = {"cet4": "四级", "cet6": "六级", "kaoyan": "考研"}
TYPES = {"writing": "写作", "translation": "翻译"}
words = re.compile(r"[a-zA-Z]+(?:['’-][a-zA-Z]+)*").findall


def check(text, task):
    tokens = words(text.lower())
    n = len(tokens)
    sizes = [len(words(s)) for s in re.split(r"[.!?。！？]+", text) if s.strip()]
    ref = len(words(task.get("reference", "")))
    if task["type"] == "translation":
        target = (int(ref * .8), math.ceil(ref * 1.2)) if ref else None
    elif task.get("taskType") == "small":
        target = (100, 100)
    else:
        target = {"cet4": (120, 180), "cet6": (150, 200), "kaoyan": (160, 200)}[task["exam"]]
    notes = []
    for term, count in Counter(tokens).items():
        if term not in GUIDE["stop"] and count >= 3 and count * 40 >= n:
            notes.append(f"{term} 重复 {count} 次，试试 " + GUIDE["replace"].get(term, "同义改写或代词"))
    if sum(0 < x < 6 for x in sizes) * 2 > len(sizes):
        notes.append("短句偏多，可合并相关信息")
    if sum(x > 30 for x in sizes) * 3 > len(sizes):
        notes.append("长句偏多，尝试拆分")
    if re.search(r"[a-z][,.!?;:][a-z]|\s+[,.;!?]", text, re.I):
        notes.append("检查标点前后的空格")
    if re.search(r"(^|[.!?])\s*[a-z]", text):
        notes.append("句首请大写")
    paragraphs = sum(bool(line.strip()) for line in text.splitlines())
    summary = f"{n} 词 · {paragraphs} 段 · {len(sizes)} 句 · 平均 {n / max(1, len(sizes)):.1f} 词/句"
    return n, target, summary, notes


def diff(left, right):
    return " ".join(s[0].strip() + s[2:] for s in difflib.ndiff(left.split(), right.split()) if not s.startswith("?"))


def stats(records):
    drafts = [r for r in records["compositions"] if r["draft"].strip()]
    scores = [r["selfScore"] for r in sorted(drafts, key=lambda r: -r["updated_at"]) if "selfScore" in r][:10]
    average = f"{sum(scores)/len(scores):.1f}" if scores else "—"
    return f"写译练习 {len(drafts)} 篇　近十篇均分 {average}　累计 {sum(len(words(r['draft'])) for r in drafts)} 词"


def combo(items):
    control = QComboBox()
    control.addItems(list(items))
    return control


def row(layout, *items):
    line = QHBoxLayout()
    for widget in items:
        line.addWidget(widget)
    layout.addLayout(line)


def plain(text):
    field = QLabel()
    field.setTextFormat(Qt.PlainText)
    field.setWordWrap(True)
    field.setText(text)
    field.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return field


class Figure(QPushButton):
    """Load in the content queue. Qt disconnects bound slots when the editor closes."""
    def __init__(self, studio, source):
        super().__init__()
        self.studio = studio
        self.key = "kaoyan-assets/" + source.split("/")[-1]
        self.path = None
        self.clicked.connect(self.open_picture)
        self.open_picture()

    def open_picture(self):
        if self.path:
            self.studio.zoom(self.path)
            return
        self.setText("正在读取原卷题图…")
        self.setEnabled(False)
        content = self.studio.app.content
        key = self.key
        self.job = Job(lambda status, stop: content.fetch("bank", key, status, stop))
        self.job.signals.succeeded.connect(self.ready, Qt.QueuedConnection)
        self.job.signals.failed.connect(self.failed, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(self.job)

    def ready(self, path):
        image = QPixmap(str(path))
        if image.isNull():
            self.failed("图片无法读取")
            return
        self.path = path
        small = image.scaled(300, 215, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.setText("")
        self.setAccessibleName("放大原卷题图")
        self.setToolTip("点击放大")
        self.setIcon(QIcon(small))
        self.setIconSize(small.size())
        self.setMinimumHeight(small.height()+22)
        self.setEnabled(True)

    def failed(self, message):
        self.setToolTip(message)
        self.setText("题图加载失败 · 重试")
        self.setEnabled(True)


class Studio(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.app = window
        self.setWindowTitle("写译专项 · 素笺研习")
        self.resize(1190, 790)
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self.tick)
        self.stack = QStackedWidget()
        QVBoxLayout(self).addWidget(self.stack)
        self.listing = QWidget()
        self.stack.addWidget(self.listing)
        layout = QVBoxLayout(self.listing)
        layout.addWidget(label("写译工坊", "Title"))
        self.summary = plain("")
        layout.addWidget(self.summary)
        self.tasks = read_json(ASSETS / "writing-tasks.json", [])
        years = sorted({t["year"] for t in self.tasks}, reverse=True)
        self.exam = combo(["全部考试", *EXAMS.values()])
        self.kind = combo(["全部题型", *TYPES.values()])
        self.year = combo(["全部年份", *years])
        self.status = combo(["全部状态", "未写", "草稿", "已自评"])
        self.draw = button("随机抽一题", lambda: self.start(random.choice(self.filtered)))
        row(layout, self.exam, self.kind, self.year, self.status, self.draw, button("自定义题目", self.custom))
        self.list = QListWidget()
        layout.addWidget(self.list)
        self.list.itemClicked.connect(lambda item: self.start(self.filtered[self.list.row(item)]))
        for control in (self.exam, self.kind, self.year, self.status):
            control.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.clock.stop()
        self.stack.setCurrentIndex(0)
        records = loaded_web_records(self.app)
        self.summary.setText(stats(records))
        self.saved = {(r["paper_key"], r["uid"]): r for r in records["compositions"]}
        custom = [dict(r, title="自拟题目", prompt=r["customPrompt"]) for r in self.saved.values() if r.get("customPrompt")]
        self.filtered = []
        self.list.clear()
        for t in custom + self.tasks:
            record = self.saved.get((t["paper_key"], t["uid"]), {})
            status = "已自评" if "selfScore" in record else "草稿" if record.get("draft") else "未写"
            kind = TYPES[t["type"]]
            if any(c.currentIndex() and c.currentText() != v for c, v in (
                    (self.exam, EXAMS.get(t.get("exam"))), (self.kind, kind),
                    (self.year, t.get("year")), (self.status, status))):
                continue
            self.filtered.append(t)
            self.list.addItem(f"  {t['title']}   ·   {kind}   ·   {status}     " + " ".join(t["prompt"].split())[:70])
        self.draw.setEnabled(bool(self.filtered))

    def custom(self):
        text, ok = QInputDialog.getMultiLineText(self, "自拟题目", "沿用当前筛选的考试和题型，默认四级写作。请输入题目或原文。")
        if ok and text.strip():
            kind = list(TYPES)[max(0, self.kind.currentIndex()-1)]
            self.start(dict(prompt=text, customPrompt=text, title="自拟题目", uid="custom-"+str(uuid.uuid4()),
                            paper_key="custom", type=kind, taskType=kind, exam=list(EXAMS)[max(0,self.exam.currentIndex()-1)]))

    def save(self, **change):
        self.record.update(change, updated_at=max(time.time(), self.record.get("updated_at", 0)+.001))
        merged = merge_web_records(loaded_web_records(self.app), {"compositions": [self.record]})
        write_json(web_records_path(self.app), merged)

    def start(self, task):
        if self.stack.count() > 1:
            old = self.stack.widget(1)
            self.stack.removeWidget(old)
            old.deleteLater()
        self.task = task
        self.record = dict(draft="", ai_feedback="", rubric_checks=[])
        self.record.update({k: task[k] for k in ("uid","paper_key","type","taskType","customPrompt","exam") if k in task})
        self.record.update(self.saved.get((task["paper_key"], task["uid"]), {}))
        if "customPrompt" in task:
            self.save()
        page = QWidget()
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        layout = QVBoxLayout(page)
        self.timer = button("", self.toggle)
        row(layout, button("← 写译专项", self.refresh), label(task["title"]+" · "+TYPES[task["type"]], "Heading"),
            self.timer, button("重置", self.reset))
        split = QSplitter()
        layout.addWidget(split)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        left = QWidget()
        scroll.setWidget(left)
        split.addWidget(scroll)
        sidebar = QVBoxLayout(left)
        sidebar.addWidget(label("题目与材料", "Heading"))
        sidebar.addWidget(plain(task["prompt"]))
        for src in task.get("images", []):
            sidebar.addWidget(Figure(self, src))
        self.bank = QWidget()
        self.bank.setVisible(False)
        toggle = button("高分表达与句型", lambda: self.bank.setVisible(not self.bank.isVisible()))
        sidebar.addWidget(toggle)
        sidebar.addWidget(self.bank)
        panel = QVBoxLayout(self.bank)
        self.query = QLineEdit(placeholderText="搜索英文或中文")
        self.group = combo(["全部分类", *dict.fromkeys(p["group"] for p in GUIDE["phrases"])])
        row(panel, self.query, self.group)
        self.phrases = QListWidget()
        self.phrases.setMinimumHeight(330)
        self.phrases.setWordWrap(True)
        self.phrases.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.phrases.setTextElideMode(Qt.ElideNone)
        panel.addWidget(self.phrases)
        self.query.textChanged.connect(self.filter_phrases)
        self.group.currentIndexChanged.connect(self.filter_phrases)
        self.phrases.itemClicked.connect(lambda item: self.editor.insertPlainText(self.matches[self.phrases.row(item)]["en"]+" "))
        self.filter_phrases()
        sidebar.addStretch()
        right = QWidget()
        split.addWidget(right)
        split.setSizes([440,700])
        body = QVBoxLayout(right)
        self.count = plain("")
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(10)
        self.editor = QPlainTextEdit(self.record["draft"])
        self.editor.setPlaceholderText("写下第一句…")
        self.editor.setStyleSheet("font-size:19px;padding:14px")
        body.addWidget(label("我的习作", "Heading"))
        body.addWidget(self.count)
        body.addWidget(self.progress)
        body.addWidget(self.editor)
        self.version = button("保存稿件", self.revise)
        row(body, self.version, button("完成与复盘", self.review), button("AI 精批", self.grade))
        self.editor.textChanged.connect(self.changed)
        self.update_counts()

    def zoom(self, path):
        dialog = QDialog(self)
        dialog.resize(900,650)
        scroll = QScrollArea()
        picture = QLabel()
        picture.setPixmap(QPixmap(str(path)).scaledToWidth(1100,Qt.SmoothTransformation))
        scroll.setWidget(picture)
        QVBoxLayout(dialog).addWidget(scroll)
        dialog.exec()

    def filter_phrases(self):
        self.matches = [p for p in GUIDE["phrases"] if self.task["exam"] in p["exams"]
                        and (not self.group.currentIndex() or self.group.currentText() == p["group"])
                        and self.query.text().lower() in (p["en"]+p["zh"]).lower()]
        self.phrases.clear()
        for phrase in self.matches:
            title = phrase["en"]+" · "+phrase["zh"]
            item = QListWidgetItem(self.phrases)
            item.setSizeHint(QSize(220, 96))
            item.setData(Qt.AccessibleTextRole, title)
            item.setToolTip(phrase["example"])
            field = plain(title+"\n"+phrase["example"])
            field.setContentsMargins(8, 4, 8, 4)
            field.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.phrases.setItemWidget(item, field)

    def changed(self):
        self.save(draft=self.editor.toPlainText(), ai_feedback="")
        self.update_counts()

    def update_counts(self):
        n, target, summary, _ = check(self.record["draft"], self.task)
        self.count.setText(summary + ("　目标 %d–%d 词" % target if target else "　按原文完整表达"))
        self.progress.setVisible(bool(target))
        if target:
            self.progress.setMaximum(target[1])
            self.progress.setValue(min(n,target[1]))
        left = max(0,1800-self.record.get("durationSec",0))
        if not left:
            self.clock.stop()
        self.timer.setText(("%02d:%02d" % divmod(left,60))+("  暂停" if self.clock.isActive() else "  开始"))
        self.timer.setEnabled(bool(left))

    def tick(self):
        self.save(durationSec=self.record.get("durationSec",0)+1)
        self.update_counts()

    def toggle(self):
        self.clock.stop() if self.clock.isActive() else self.clock.start()
        self.update_counts()

    def reset(self):
        self.clock.stop()
        self.save(durationSec=0)
        self.update_counts()

    def revise(self):
        if self.record["draft"].strip():
            self.save(revisions=self.record.get("revisions",[])+[dict(text=self.record["draft"],at=time.time())])
            self.version.setText(f"已存 v{len(self.record['revisions'])} · 再存一稿")

    def grade(self):
        text = self.record["draft"]
        if not text.strip():
            return
        record = self.record
        def feedback(reply):
            if self.record is record and record["draft"] == text:
                self.save(ai_feedback=reply)
        self.app.show_assistant("请按审题、结构、词汇、句式、语法逐项评分，给出逐句纠错、理由和润色全文。\n"
                                + self.task["prompt"]+"\n"+text, self, task="composition",
                                thread_id="studio:"+record["uid"], thread_title=self.task["title"],
                                exam_name=EXAMS[self.task["exam"]], on_reply=feedback, auto_send=True)

    def review(self):
        if not self.record["draft"].strip():
            return
        self.clock.stop()
        self.update_counts()
        self.save(completed_at=time.time())
        dialog = QDialog(self)
        dialog.setWindowTitle("完成与复盘")
        dialog.resize(1120,790)
        layout = QVBoxLayout(dialog)
        _, _, summary, notes = check(self.record["draft"], self.task)
        layout.addWidget(plain(summary + "\n" + " · ".join(notes)))
        mine = QPlainTextEdit(self.record["draft"], readOnly=True)
        ref = QPlainTextEdit(self.task.get("reference") or "暂无参考作答", readOnly=True)
        row(layout, mine, ref)
        def collect():
            term = ref.textCursor().selectedText().strip()
            if not term or len(term)>160:
                return
            core = dict(line.split("\t")[:2] for line in (ASSETS/"words.tsv").read_text("utf8").splitlines() if "\t" in line)
            meaning = self.app.book.items.get(term.lower(),{}).get("meaning") or core.get(term.lower(),"")
            if not meaning:
                from vocab_dicts import DictionaryCache
                cache = DictionaryCache(self.app.content.profile)
                for path in cache.root.glob("*.json"):
                    try:
                        meaning = next((w.get("meaning") for w in cache.load(path.stem)
                                        if w["term"].lower() == term.lower()), "")
                    except (ValueError, OSError):
                        continue
                    if meaning:
                        break
            value, ok = QInputDialog.getText(dialog, term, "本地释义 · 确定收入生词本", text=meaning)
            if ok:
                self.app.book.merge([dict(term=term,meaning=value,contexts=[dict(uid=self.task["uid"],paper_key=self.task["paper_key"],
                    sentence=ref.toPlainText()[:500],title=self.task["title"])])])
        layout.addWidget(button("选中参考作答中的词 · 查义并收藏", collect))
        scores = [combo("0123") for _ in range(5)]
        total = plain("")
        history = plain("")
        def calculate():
            total.setText(str(sum(c.currentIndex() for c in scores))+" / 15")
            history.setText("历史趋势　"+" ".join("▁▂▃▄▅▆▇█"[v//2]+str(v) for v in self.record.get("scoreHistory",[])))
        for c, value in zip(scores, self.record.get("rubric",[0]*5)):
            c.setCurrentIndex(value)
            c.currentIndexChanged.connect(calculate)
        def rate():
            values = [c.currentIndex() for c in scores]
            self.save(rubric=values,selfScore=sum(values),scoreHistory=self.record.get("scoreHistory",[])+[sum(values)])
            calculate()
        row(layout, *[w for i,c in enumerate(scores) for w in (plain(GUIDE["dimensions"][i]),c)],total,button("记录自评",rate))
        calculate()
        layout.addWidget(history)
        note = QPlainTextEdit(self.record.get("reflection",""))
        note.setPlaceholderText("复盘笔记")
        note.setMaximumHeight(85)
        note.textChanged.connect(lambda:self.save(reflection=note.toPlainText()))
        layout.addWidget(note)
        rev = self.record.get("revisions",[])
        if len(rev)>=2:
            versions = ["初稿 v1"]+[f"润色稿 v{i+1}" for i in range(1,len(rev))]
            a,b = combo(versions),combo(versions)
            b.setCurrentIndex(len(rev)-1)
            output = QPlainTextEdit(readOnly=True)
            row(layout,a,b)
            layout.addWidget(output)
            def compare():
                output.setPlainText(diff(rev[a.currentIndex()]["text"],rev[b.currentIndex()]["text"]))
            a.currentIndexChanged.connect(compare)
            b.currentIndexChanged.connect(compare)
            compare()
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.exec()
