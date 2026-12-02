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


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.setAlternatingRowColors(True)
    widget.verticalHeader().hide()
    widget.verticalHeader().setDefaultSectionSize(41)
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
    layout.setContentsMargins(26, 18, 26, 24)
    layout.setSpacing(16)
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
        painter.setBrush(QColor(colors["sheet" if self.isEnabled() else "faint"]))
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
    return (dict(bg="#1b2420", sheet="#252f2a", faint="#2c3932", border="#415449",
                 ink="#eff4ef", mute="#bac7be", accent="#a0d6bb", on="#172a21", nav="#212d27",
                 hero="#293c32", selected="#365744", hover="#35463d", warm="#3b3930")
            if dark else dict(bg="#f6f5ef", sheet="#fffefb", faint="#eef2eb", border="#dce4d9",
                              ink="#23352c", mute="#51665a", accent="#326450", on="#ffffff", nav="#edf0e8",
                              hero="#e8efe4", selected="#dceade", hover="#e8efe7", warm="#f3eee2"))


def stylesheet(dark):
    return """
    QWidget {{ background:{bg}; color:{ink}; font-size:14px; }}
    QMainWindow, QDialog, QScrollArea {{ background:{bg}; }}
    QFrame#Sidebar {{ background:{nav}; border:0; border-right:1px solid {border}; }}
    QFrame#Card, QFrame#Panel {{ background:{sheet}; border:1px solid {border}; border-radius:18px; }}
    QFrame#Hero, QFrame#AssistantHeader {{ background:{hero}; border:1px solid {border}; border-radius:22px; }}
    QLabel {{ background:transparent; }}
    QLabel#Brand {{ font-size:22px; font-weight:750; }}
    QLabel#Title {{ font-size:29px; font-weight:750; }}
    QLabel#Heading {{ font-size:18px; font-weight:700; }}
    QLabel#Display {{ font-size:35px; font-weight:730; }}
    QLabel#Muted {{ color:{mute}; font-size:13px; }}
    QLabel#Kicker {{ color:{accent}; font-size:13px; font-weight:700; }}
    QPushButton {{ border:1px solid {border}; background:{sheet}; border-radius:10px; padding:7px 12px; min-height:17px; font-weight:600; }}
    QPushButton:hover {{ background:{hover}; }}
    QPushButton:focus {{ border-color:{accent}; }}
    QPushButton:disabled {{ color:{mute}; background:{faint}; }}
    QPushButton#Primary {{ color:{on}; background:{accent}; border-color:{accent}; }}
    QPushButton#Primary:hover {{ border-color:{ink}; }}
    QPushButton#Primary:focus {{ border-color:{ink}; }}
    QPushButton#Primary:disabled {{ color:{mute}; background:{faint}; border-color:{border}; }}
    QPushButton#AccentSoft {{ color:{accent}; background:{selected}; }}
    QPushButton#AccentSoft:hover {{ border-color:{accent}; }}
    QPushButton#AccentSoft:disabled {{ color:{mute}; background:{faint}; }}
    QPushButton#Nav {{ text-align:left; border:1px solid transparent; padding:8px 12px; background:transparent; }}
    QPushButton#Nav:hover {{ background:{hover}; }}
    QPushButton#Nav:focus {{ border-color:{accent}; }}
    QPushButton#Nav[active="true"] {{ color:{accent}; background:{selected}; }}
    QLineEdit, QTextEdit, QPlainTextEdit, QListWidget, QTableWidget, QComboBox, QSpinBox {{
        background:{sheet}; border:1px solid {border}; border-radius:10px; padding:6px; selection-background-color:{accent}; selection-color:{on};
    }}
    QPlainTextEdit#ChatTranscript {{ background:{warm}; border-radius:16px; padding:0; }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border-color:{accent}; }}
    QComboBox {{ padding-right:24px; }}
    QComboBox QAbstractItemView {{ background:{sheet}; border:1px solid {border}; padding:4px;
         selection-background-color:{selected}; selection-color:{ink}; outline:0; }}
    QCheckBox {{ background:transparent; spacing:7px; }}
    QCheckBox::indicator {{ width:13px; height:13px; border:1px solid {mute}; border-radius:4px; background:{sheet}; }}
    QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border-color:{accent}; }}
    QCheckBox::indicator:checked {{ border-color:{accent}; background:{accent}; }}
    QCheckBox::indicator:disabled {{ border-color:{border}; background:{faint}; }}
    QTableWidget {{ alternate-background-color:{faint}; gridline-color:{border}; }}
    QHeaderView::section {{ background:{faint}; color:{mute}; font-weight:650; padding:9px; border:0; border-bottom:1px solid {border}; }}
    QTabWidget::pane {{ border:1px solid {border}; margin-top:-1px; background:{sheet}; border-radius:10px; }}
    QTabBar::tab {{ background:{faint}; border:1px solid {border}; padding:8px 16px; border-top-left-radius:8px; border-top-right-radius:8px; }}
    QTabBar::tab:selected {{ background:{sheet}; color:{accent}; font-weight:700; }}
    QListWidget::item {{ padding:7px 9px; border-radius:6px; }}
    QListWidget::item:selected {{ background:{accent}; color:{on}; }}
    QRadioButton {{ padding:9px 5px; }}
    QProgressBar {{ border:0; background:{border}; height:7px; border-radius:3px; color:{ink}; }}
    QProgressBar::chunk {{ background:{accent}; border-radius:3px; }}
    QSlider::groove:horizontal {{ border:0; height:5px; background:{border}; border-radius:2px; }}
    QSlider::sub-page:horizontal {{ background:{accent}; border-radius:2px; }}
    QSlider::handle:horizontal {{ margin:-5px 0; width:15px; background:{accent}; border-radius:7px; }}
    QScrollBar:vertical {{ background:{sheet}; width:9px; margin:2px 0; }}
    QScrollBar::handle:vertical {{ background:{border}; min-height:22px; border-radius:4px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
    QSplitter::handle {{ background:{bg}; width:7px; }}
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
