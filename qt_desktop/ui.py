from pathlib import Path
import re
import threading

from PySide6.QtCore import QObject, QRectF, QRunnable, Signal, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget)

from runtime import ASSETS, Cancelled


def button(text, handler=None, style="Secondary"):
    control = QPushButton(text)
    control.setAutoDefault(False)
    control.setObjectName(style)
    control.setCursor(Qt.CursorShape.PointingHandCursor)
    if handler:
        control.clicked.connect(lambda _=False: handler())
    return control


def label(text, style=""):
    obj = QLabel(text)
    obj.setWordWrap(True)
    obj.setTextFormat(Qt.TextFormat.PlainText)
    obj.setObjectName(style)
    return obj


def box(name="Card", margin=20, spacing=12):
    view = QFrame()
    view.setObjectName(name)
    layout = QVBoxLayout(view)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return view, layout


def toolbar(*items):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for item in items:
        if item is None:
            layout.addStretch(1)
        else:
            layout.addWidget(item)
    return layout


def divider():
    line = QFrame()
    line.setObjectName("Divider")
    line.setFrameShape(QFrame.Shape.NoFrame)
    line.setFixedHeight(1)
    return line


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.setAlternatingRowColors(True)
    widget.verticalHeader().hide()
    widget.verticalHeader().setDefaultSectionSize(41)
    widget.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    widget.horizontalHeader().setStretchLastSection(True)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setShowGrid(False)
    return widget


def set_rows(widget, rows):
    widget.setUpdatesEnabled(False)
    widget.setRowCount(len(rows))
    for index, values in enumerate(rows):
        for col, value in enumerate(values):
            item = QTableWidgetItem(str(value if value is not None else "—"))
            widget.setItem(index, col, item)
    widget.setUpdatesEnabled(True)


def reader():
    view = QTextEdit()
    view.setReadOnly(True)
    view.setAcceptRichText(False)
    view.document().setDocumentMargin(13)
    return view


def scroll_body():
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setContentsMargins(30, 26, 30, 26)
    layout.setSpacing(18)
    scroll.setWidget(content)
    return scroll, layout


def choose(parent, text, title="英语研习室"):
    return QMessageBox.question(parent, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes


class ChoiceBox(QComboBox):
    """Paint a single field while keeping Qt's selection, popup and keyboard behavior."""

    def paintEvent(self, _event):
        colors = theme_colors(QApplication.instance().property("cetDarkTheme"))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        border = "accent" if self.hasFocus() and self.isEnabled() else "border"
        painter.setPen(QColor(colors[border]))
        fill = "faint" if not self.isEnabled() else "hover" if self.underMouse() else "sheet"
        painter.setBrush(QColor(colors[fill]))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 10, 10)

        painter.setFont(self.font())
        painter.setPen(QColor(colors["ink" if self.isEnabled() else "mute"]))
        text_rect = self.rect().adjusted(10, 0, -25, 0)
        text = self.fontMetrics().elidedText(self.currentText(), Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        x, y = self.width() - 14, self.height() / 2
        chevron = QPainterPath()
        chevron.moveTo(x - 4, y - 2)
        chevron.lineTo(x, y + 2)
        chevron.lineTo(x + 4, y - 2)
        painter.setPen(QPen(QColor(colors["mute"]), 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(chevron)


class HeroImage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        display = ASSETS / "study-hero-display.jpg"
        self.pixmap = QPixmap(str(display if display.exists() else ASSETS / "study-hero.png"))
        self.setMinimumSize(220, 147)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 18, 18)
        p.setClipPath(path)
        if not self.pixmap.isNull():
            image = self.pixmap.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                       Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((self.width() - image.width()) // 2, (self.height() - image.height()) // 2, image)
        else:
            p.fillRect(self.rect(), QColor("#edf2e5"))


class Signals(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    progress = Signal(int)


class Job(QRunnable):
    def __init__(self, action):
        super().__init__()
        self.action = action
        self.signals = Signals()
        self.stop = threading.Event()

    def run(self):
        try:
            result = self.action(self.signals.progress.emit, self.stop)
        except Cancelled:
            self.signals.failed.emit("下载已取消。")
        except Exception as error:
            self.signals.failed.emit(str(error))
        else:
            self.signals.succeeded.emit(result)


def theme_colors(dark):
    return (dict(bg="#1b221e", sheet="#242e28", faint="#2c3831", border="#405147",
                 ink="#edf3ee", mute="#bac9bf", accent="#a9d7bc", on="#192921", nav="#222b26",
                 hero="#2b4035", selected="#365446", hover="#32443a", warm="#33352d",
                 press="#8ec3a5", focus="#6d9e81", row_alt="#27322b", disabled="#82948a")
            if dark else dict(bg="#f8f7f2", sheet="#fffefa", faint="#eff0e9", border="#dde3d9",
                              ink="#27362e", mute="#506459", accent="#2b624c", on="#ffffff", nav="#eef0e8",
                              hero="#e6efe5", selected="#dceadd", hover="#e8eee6", warm="#f6f0e4",
                              press="#214938", focus="#5b856f", row_alt="#f5f6f0", disabled="#758579"))


def stylesheet(dark):
    return """
    QWidget {{ background:{bg}; color:{ink}; font-size:14px; }}
    QMainWindow, QDialog, QScrollArea {{ background:{bg}; }}
    QFrame#Sidebar {{ background:{nav}; border:0; border-right:1px solid {border}; }}
    QFrame#Flat {{ background:transparent; border:0; }}
    QFrame#Card, QFrame#Panel, QFrame#SidePanel {{ background:{sheet}; border:1px solid {border}; border-radius:14px; }}
    QFrame#Hero, QFrame#FocusPanel {{ background:{hero}; border:1px solid {border}; border-radius:20px; }}
    QFrame#Flashcard {{ background:{warm}; border:1px solid {border}; border-radius:20px; }}
    QFrame#AudioShelf {{ background:{hero}; border:1px solid {border}; border-radius:14px; }}
    QFrame#Divider {{ background:{border}; border:0; }}
    QLabel {{ background:transparent; }}
    QLabel#Brand {{ font-size:19px; font-weight:750; }}
    QLabel#BrandMark {{ color:{on}; background:{accent}; border-radius:10px; font-size:17px; font-weight:700; }}
    QLabel#Title {{ font-size:32px; font-weight:750; }}
    QLabel#FocusTitle {{ font-size:23px; font-weight:730; }}
    QLabel#Heading {{ font-size:18px; font-weight:700; }}
    QLabel#Display {{ font-size:39px; font-weight:730; }}
    QLabel#NavGroup {{ color:{mute}; font-size:12px; font-weight:650; padding-left:10px; }}
    QLabel#Muted {{ color:{mute}; font-size:13px; }}
    QLabel#Kicker {{ color:{accent}; font-size:13px; font-weight:700; }}
    QPushButton {{ border:1px solid {border}; background:{sheet}; border-radius:10px; padding:7px 12px; min-height:17px; font-weight:600; }}
    QPushButton:hover {{ background:{hover}; }}
    QPushButton:focus {{ border-color:{focus}; }}
    QPushButton:pressed {{ background:{selected}; border-color:{focus}; }}
    QPushButton:disabled {{ color:{mute}; background:{faint}; }}
    QPushButton#Primary {{ color:{on}; background:{accent}; border-color:{accent}; }}
    QPushButton#Primary:hover, QPushButton#Primary:pressed {{ background:{press}; border-color:{press}; }}
    QPushButton#Primary:focus {{ border-color:{ink}; }}
    QPushButton#Primary:disabled {{ color:{mute}; background:{faint}; border-color:{border}; }}
    QPushButton#AccentSoft {{ color:{accent}; background:{selected}; }}
    QPushButton#AccentSoft:hover {{ border-color:{accent}; }}
    QPushButton#AccentSoft:disabled {{ color:{mute}; background:{faint}; }}
    QPushButton#Quiet {{ color:{accent}; background:transparent; border-color:transparent; }}
    QPushButton#Quiet:hover {{ background:{hover}; }}
    QPushButton#Quiet:focus {{ border-color:{focus}; }}
    QPushButton#Quiet:disabled {{ color:{disabled}; background:transparent; }}
    QPushButton#Nav {{ text-align:left; border:1px solid transparent; padding:7px 10px; background:transparent; }}
    QPushButton#Nav:hover {{ background:{hover}; }}
    QPushButton#Nav:focus {{ border-color:{focus}; }}
    QPushButton#Nav[active="true"] {{ color:{accent}; background:{selected}; }}
    QLineEdit, QTextEdit, QPlainTextEdit, QListWidget, QTableWidget, QComboBox, QSpinBox {{
        background:{sheet}; border:1px solid {border}; border-radius:10px; padding:6px; selection-background-color:{accent}; selection-color:{on};
    }}
    QPlainTextEdit#ChatTranscript {{ background:{sheet}; border-radius:14px; padding:0; }}
    QTextEdit#CardMeaning {{ background:transparent; border:0; padding:4px; font-size:17px; }}
    QScrollArea#AnswerOptions, QWidget#AnswerContent, QWidget#AnswerChoice, QRadioButton {{ background:{sheet}; }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border-color:{accent}; }}
    QComboBox {{ padding-right:24px; }}
    QComboBox QAbstractItemView {{ background:{sheet}; border:1px solid {border}; padding:4px;
         selection-background-color:{selected}; selection-color:{ink}; outline:0; }}
    QCheckBox {{ background:transparent; spacing:7px; }}
    QCheckBox:disabled {{ color:{disabled}; }}
    QCheckBox::indicator {{ width:13px; height:13px; border:1px solid {mute}; border-radius:4px; background:{sheet}; }}
    QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border-color:{accent}; }}
    QCheckBox::indicator:checked {{ border-color:{accent}; background:{accent}; }}
    QCheckBox::indicator:disabled {{ border-color:{border}; background:{faint}; }}
    QCheckBox::indicator:checked:disabled {{ border-color:{focus}; background:{focus}; }}
    QTableWidget {{ alternate-background-color:{row_alt}; gridline-color:{border}; }}
    QTableWidget::item:selected {{ background:{selected}; color:{ink}; }}
    QHeaderView::section {{ background:{faint}; color:{mute}; font-weight:650; padding:9px; border:0; border-bottom:1px solid {border}; }}
    QTabWidget::pane {{ border:0; border-top:1px solid {border}; background:{bg}; }}
    QTabBar::tab {{ background:transparent; color:{mute}; border:0; border-bottom:2px solid transparent; padding:9px 15px; }}
    QTabBar::tab:hover {{ background:{hover}; }}
    QTabBar::tab:focus {{ border-bottom-color:{focus}; }}
    QTabBar::tab:selected {{ border-bottom-color:{accent}; color:{accent}; font-weight:700; }}
    QListWidget::item {{ padding:7px 9px; border-radius:6px; }}
    QListWidget::item:selected {{ background:{accent}; color:{on}; }}
    QListWidget#AssistantTasks {{ background:transparent; border:1px solid transparent; padding:0; }}
    QListWidget#AssistantTasks:focus {{ border-color:{focus}; }}
    QListWidget#AssistantTasks::item:hover {{ background:{hover}; }}
    QListWidget#AssistantTasks::item:selected {{ background:{selected}; color:{ink}; }}
    QRadioButton {{ padding:9px 5px; }}
    QProgressBar {{ border:0; background:{border}; height:7px; border-radius:3px; color:{ink}; }}
    QProgressBar::chunk {{ background:{accent}; border-radius:3px; }}
    QSlider {{ background:transparent; }}
    QSlider::groove:horizontal {{ border:0; height:5px; background:{border}; border-radius:2px; }}
    QSlider::sub-page:horizontal {{ background:{accent}; border-radius:2px; }}
    QSlider::handle:horizontal {{ margin:-5px 0; width:15px; background:{accent}; border-radius:7px; }}
    QScrollBar:vertical {{ background:{sheet}; width:9px; margin:2px 0; }}
    QScrollBar::handle:vertical {{ background:{border}; min-height:22px; border-radius:4px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
    QSplitter::handle {{ background:{bg}; width:8px; }}
    """.format(**theme_colors(dark))


def block_text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "\n".join(filter(None, map(block_text, value)))
    if isinstance(value, dict):
        if any(k in value for k in ("en", "cn", "text")):
            prefix = " · ".join(str(value[k]) for k in ("speaker", "label") if value.get(k))
            body = "\n".join(str(value[k]) for k in ("text", "en", "cn") if value.get(k))
            return (prefix + "\n" + body).strip() if prefix else body
        return "\n".join(block_text(item) for item in value.values() if isinstance(item, (str, list, dict)))
    return ""


def material_for(session, question):
    by_paper = session.get("sections_by_paper") or {}
    sections = by_paper.get(question.get("paper_key"), session.get("sections") or {})
    part = sections.get(question.get("section"), {})
    return part.get(question.get("group_key")) or part.get("main") or next(iter(part.values()), {})


def aligned_translation(text):
    if not isinstance(text, str):
        return ""
    text = re.split(r"题目\s*与\s*逐题解析", text.replace("\r", ""))[0]
    labels = list(re.finditer(r"^P(\d+)\s+(?=[A-Za-z“‘\"\d(])", text, re.M))
    if not labels or any(int(marker[1]) != index for index, marker in enumerate(labels, 1)):
        return ""
    output = []
    for i, marker in enumerate(labels):
        block = text[marker.end():(labels[i + 1].start() if i + 1 < len(labels) else len(text))]
        block = re.sub(r"\bQuestions\s+\d+\s+(?:to|and)\s+\d+\s+are\s+based\s+on\s+the\s+following\s+passage\.?", "", block, flags=re.I)
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        split = None
        for index, line in enumerate(lines):
            if re.match(r"^[\u3400-\u9fff\s]+[)）]", line):
                continue
            plain = re.sub(r"[（(][^()（）]*[）)]", "", line)
            han = re.findall(r"[\u3400-\u9fff]", plain)
            if re.match(r'^[\s“"「『（(]*[\u3400-\u9fff]', line) or len(han) / max(len(plain.replace(" ", "")), 1) > .2:
                split = index
                break
        if split is None:
            return ""
        output.append(f"第 {i + 1} 段\n" + "\n".join(lines[:split]) + "\n\n" + "\n".join(lines[split:]))
    return "\n\n".join(output)


def material_text(material, section, references=False):
    content = material.get("content") or {}
    blocks = [block_text(material.get("directions")), block_text(content.get("title"))]
    if section == "listening":
        groups = content.get("groups") or []
        if not references:
            blocks.append("请听录音作答。交卷后可查看录音原文和译文。")
        for index, group in enumerate(groups):
            if not isinstance(group, dict):
                continue
            blocks.append(f"篇目 {index + 1} · 第 {group.get('from', '—')}–{group.get('to', '—')} 题")
            if references:
                blocks.append(block_text(group.get("lines")))
    else:
        for name in ("prompt", "passage", "passage2", "passages", "paragraphs", "texts", "sentences",
                     "instructions", "prose", "options"):
            if content.get(name):
                blocks.append(block_text(content[name]))
        word_bank = content.get("word_bank") or []
        if word_bank:
            blocks.append("词库\n" + "   ".join(f"{word.get('key', '')}  {word.get('text', '')}" for word in word_bank))
    if references:
        translation = material.get("translation") or {}
        aligned = aligned_translation(translation.get("passage_translation")) if section in {"reading1", "reading2"} else ""
        ref = ((("中英对照" if aligned else "参考译文"), aligned or content.get("reference_translation") or translation.get("passage_translation")),
               ("文章段落译文", content.get("reference_paragraphs") or translation.get("paragraph_translations")),
               ("参考范文", content.get("model_essay")),
               ("范文译文", content.get("model_essay_cn")),
               ("句子精讲", content.get("sentence_insights")))
        blocks.extend(title + "\n" + block_text(value) for title, value in ref if value)
        if section == "listening" and content.get("transcript"):
            blocks.append("听力原文\n" + block_text(content["transcript"]))
    return re.sub(r"__\((\d+)\)__", r"〔\1〕", "\n\n".join(filter(None, blocks))) or "本题暂无附加材料。"


def question_options(question, material):
    options = question.get("options") or []
    content = material.get("content") or {}
    if not options and question.get("qtype") == "blank":
        options = content.get("word_bank") or []
    if not options and question.get("qtype") == "match":
        options = [{"key": block.get("label", "").strip("[]"), "text": "对应段落"}
                   for block in content.get("paragraphs", []) if isinstance(block, dict)]
    return [(item.get("key", ""), item.get("text", "")) for item in options
            if isinstance(item, dict) and item.get("key")]


def opened_file(path):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).resolve())))
