from pathlib import Path
import re
import threading

from PySide6.QtCore import QObject, QRectF, QRunnable, Signal, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QComboBox, QFrame, QHBoxLayout,
    QLabel, QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QTextEdit, QVBoxLayout, QWidget)

from runtime import Cancelled


def button(text, handler=None, style="Secondary"):
    control = QPushButton(text)
    control.setAutoDefault(False)
    control.setObjectName(style)
    control.setCursor(Qt.CursorShape.PointingHandCursor)
    if handler:
        control.clicked.connect(lambda _=False: handler())
    return control


def menu_button(text, entries, style="Secondary"):
    control = button(text, style=style)
    menu = QMenu(control)
    for caption, handler in entries:
        action = menu.addAction(caption)
        action.setEnabled(handler is not None)
        if handler is not None:
            action.triggered.connect(lambda _=False, callback=handler: callback())
    control.setMenu(menu)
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


def progress_bar(maximum=100, value=0, weak=False):
    bar = QProgressBar()
    bar.setObjectName("WeakBar" if weak else "ThinBar")
    bar.setRange(0, max(1, maximum))
    bar.setValue(min(value, bar.maximum()))
    bar.setTextVisible(False)
    bar.setFixedHeight(7)
    return bar


def metric_strip(captions):
    row = QHBoxLayout()
    row.setSpacing(12)
    values = []
    for caption in captions:
        card, body = box("Card", 16, 7)
        body.addWidget(label(caption, "Muted"))
        value = label("—", "Metric")
        body.addWidget(value)
        values.append(value)
        row.addWidget(card, 1)
    return row, values


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.verticalHeader().hide()
    widget.verticalHeader().setDefaultSectionSize(45)
    widget.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    widget.horizontalHeader().setStretchLastSection(True)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setShowGrid(False)
    return widget


def set_rows(widget, rows):
    widget.setUpdatesEnabled(False)
    try:
        widget.setRowCount(len(rows))
        for index, values in enumerate(rows):
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value if value is not None else "—"))
                widget.setItem(index, col, item)
    finally:
        widget.setUpdatesEnabled(True)


def highlight_column(widget, column):
    color = QColor(theme_colors(QApplication.instance().property("cetDarkTheme"))["accent"])
    for index in range(widget.rowCount()):
        widget.item(index, column).setForeground(QBrush(color))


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
    layout.setSpacing(17)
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
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 7, 7)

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


class SegmentedOptions(QWidget):
    currentIndexChanged = Signal(int)

    def __init__(self, options):
        super().__init__()
        self.values = tuple(value for _, value in options)
        self.group = QButtonGroup(self)
        self.index = 0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        for index, (caption, _) in enumerate(options):
            control = button(caption, style="Segment")
            control.setCheckable(True)
            self.group.addButton(control, index)
            layout.addWidget(control)
        self.group.button(0).setChecked(True)
        self.group.idClicked.connect(self.setCurrentIndex)

    def currentData(self):
        return self.values[self.index]

    def setCurrentIndex(self, index):
        if 0 <= index < len(self.values) and index != self.index:
            self.index = index
            self.group.button(index).setChecked(True)
            self.currentIndexChanged.emit(index)


def navigation_icon(name, active, dark):
    colors = theme_colors(dark)
    size = 18
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(colors["accent" if active else "mute"]), 1.45, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if name == "words":
        painter.drawRoundedRect(QRectF(2, 3, 14, 12), 1.8, 1.8)
        painter.drawLine(9, 4, 9, 14)
    elif name == "listening":
        painter.drawArc(QRectF(2.5, 2, 13, 14), 0, 180 * 16)
        painter.drawRoundedRect(QRectF(2, 8, 3.8, 6), 1.5, 1.5)
        painter.drawRoundedRect(QRectF(12.1, 8, 3.8, 6), 1.5, 1.5)
    elif name == "study":
        for x, height in ((4, 5), (9, 9), (14, 13)):
            painter.drawLine(x, 15, x, 15 - height)
    elif name == "assistant":
        painter.drawLine(9, 1, 9, 17)
        painter.drawLine(1, 9, 17, 9)
        painter.drawLine(4, 4, 14, 14)
        painter.drawLine(4, 14, 14, 4)
    elif name == "settings":
        painter.drawEllipse(QRectF(2, 2, 14, 14))
        painter.drawEllipse(QRectF(6, 6, 6, 6))
    else:
        painter.drawRoundedRect(QRectF(3, 2, 12, 14), 1.6, 1.6)
        painter.drawLine(6, 7, 12, 7)
        painter.drawLine(6, 11, 12, 11)
    painter.end()
    return QIcon(pixmap)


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
    return (dict(bg="#171c27", sheet="#202736", faint="#252e40", border="#3b4960", ink="#edf3ff",
                 mute="#aebbd3", accent="#91b5ff", on="#121e3b", nav="#1b2331", selected="#2b3e64",
                 hover="#2c374d", press="#7aa4f5", focus="#7598d9", disabled="#8391a9", weak="#e1af55")
            if dark else dict(bg="#f5f6f8", sheet="#ffffff", faint="#f0f3f7", border="#dbe2ed", ink="#192437",
                              mute="#59697f", accent="#245fe5", on="#ffffff", nav="#eef1f5", selected="#e8efff",
                              hover="#eef3ff", press="#194fc8", focus="#245fe5", disabled="#73849b", weak="#a46409"))


def stylesheet(dark):
    return """
    QWidget {{ background:{bg}; color:{ink}; font-size:14px; }}
    QMainWindow, QDialog, QScrollArea {{ background:{bg}; }}
    QFrame#Sidebar {{ background:{nav}; border:0; border-right:1px solid {border}; }}
    QFrame#Flat {{ background:transparent; border:0; }}
    QFrame#Card, QFrame#Panel, QFrame#SidePanel, QFrame#FocusPanel, QFrame#Flashcard, QFrame#AudioShelf {{
        background:{sheet}; border:1px solid {border}; border-radius:8px;
    }}
    QFrame#Divider {{ background:{border}; border:0; }}
    QLabel {{ background:transparent; }}
    QLabel#Brand {{ font-size:21px; font-weight:750; }}
    QLabel#Title {{ font-size:32px; font-weight:750; }}
    QLabel#FocusTitle {{ font-size:23px; font-weight:730; }}
    QLabel#Heading {{ font-size:18px; font-weight:700; }}
    QLabel#Display {{ font-size:39px; font-weight:730; }}
    QLabel#VocabularyWord {{ font-size:52px; font-weight:750; }}
    QLabel#Metric {{ font-size:28px; font-weight:750; }}
    QLabel#QuestionStem {{ font-size:16px; font-weight:650; }}
    QLabel#NavGroup {{ color:{mute}; font-size:12px; font-weight:650; padding-left:10px; }}
    QLabel#Muted {{ color:{mute}; font-size:13px; }}
    QLabel#Kicker {{ color:{accent}; font-size:13px; font-weight:700; }}
    QPushButton {{ border:1px solid {border}; background:{sheet}; border-radius:7px; padding:7px 12px; min-height:17px; font-weight:600; }}
    QPushButton:hover {{ background:{hover}; }}
    QPushButton:focus {{ border-color:{focus}; }}
    QPushButton:pressed {{ background:{selected}; border-color:{focus}; }}
    QPushButton:disabled {{ color:{mute}; background:{faint}; }}
    QPushButton#Primary {{ color:{on}; background:{accent}; border-color:{accent}; }}
    QPushButton#Primary:hover, QPushButton#Primary:pressed {{ background:{press}; border-color:{press}; }}
    QPushButton#Primary:focus {{ border-color:{ink}; }}
    QPushButton#Primary:disabled {{ color:{mute}; background:{faint}; border-color:{border}; }}
    QPushButton#Segment:checked {{ color:{on}; background:{accent}; border-color:{accent}; }}
    QPushButton#Segment:focus {{ border-color:{ink}; }}
    QPushButton#AccentSoft {{ color:{accent}; background:{selected}; }}
    QPushButton#AccentSoft:hover {{ border-color:{accent}; }}
    QPushButton#AccentSoft:disabled {{ color:{mute}; background:{faint}; }}
    QPushButton#Quiet {{ color:{accent}; background:transparent; border-color:transparent; }}
    QPushButton#Quiet:hover {{ background:{hover}; }}
    QPushButton#Quiet:focus {{ border-color:{focus}; }}
    QPushButton#Quiet:disabled {{ color:{disabled}; background:transparent; }}
    QPushButton#Nav {{ text-align:left; border:1px solid transparent; border-left:3px solid transparent; padding:7px 10px; background:transparent; }}
    QPushButton#Nav:hover {{ background:{hover}; }}
    QPushButton#Nav:focus {{ border-color:{focus}; }}
    QPushButton#Nav[active="true"] {{ color:{accent}; background:{selected}; border-left-color:{accent}; }}
    QPushButton::menu-indicator {{ image:none; width:0; }}
    QLineEdit, QTextEdit, QPlainTextEdit, QListWidget, QTableWidget, QComboBox, QSpinBox {{
        background:{sheet}; border:1px solid {border}; border-radius:7px; padding:6px; selection-background-color:{accent}; selection-color:{on};
    }}
    QTextEdit#ChatTranscript {{ background:{sheet}; border-radius:8px; padding:0; }}
    QPlainTextEdit#ChatPrompt {{ border:0; background:{sheet}; }}
    QTextEdit#CardMeaning {{ background:transparent; border:0; padding:4px; font-size:17px; }}
    QScrollArea#AnswerOptions, QWidget#AnswerContent, QRadioButton {{ background:{sheet}; }}
    QFrame#AnswerChoice {{ background:{sheet}; border:1px solid {border}; border-radius:7px; }}
    QFrame#AnswerChoice:hover {{ border-color:{focus}; }}
    QFrame#AnswerChoice[chosen="true"] {{ background:{selected}; border-color:{accent}; }}
    QRadioButton#OptionLetter {{ background:transparent; padding:5px; font-weight:700; }}
    QRadioButton#OptionLetter::indicator {{ image:none; width:0; height:0; border:0; }}
    QRadioButton#OptionLetter:focus {{ color:{accent}; }}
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
    QTableWidget {{ gridline-color:{border}; }}
    QTableWidget::item {{ border-bottom:1px solid {border}; padding:4px 8px; }}
    QTableWidget::item:selected {{ background:{selected}; color:{ink}; }}
    QHeaderView::section {{ background:{faint}; color:{mute}; font-weight:650; padding:9px; border:0; border-bottom:1px solid {border}; }}
    QTabWidget::pane {{ border:0; border-top:1px solid {border}; background:{bg}; }}
    QTabBar::tab {{ background:transparent; color:{mute}; border:0; border-bottom:2px solid transparent; padding:9px 15px; }}
    QTabBar::tab:hover {{ background:{hover}; }}
    QTabBar::tab:focus {{ border-bottom-color:{focus}; }}
    QTabBar::tab:selected {{ border-bottom-color:{accent}; color:{accent}; font-weight:700; }}
    QListWidget::item {{ padding:7px 9px; border-radius:6px; }}
    QListWidget::item:selected {{ background:{accent}; color:{on}; }}
    QListWidget#AnswerGrid {{ border:0; padding:1px; background:{sheet}; }}
    QListWidget#AnswerGrid::item {{ padding:2px; margin:2px; border:1px solid {border}; border-radius:5px; }}
    QListWidget#AnswerGrid::item:selected {{ color:{accent}; border-color:{accent}; background:{selected}; }}
    QRadioButton {{ padding:9px 5px; }}
    QProgressBar {{ border:0; background:{border}; height:7px; border-radius:3px; color:{ink}; }}
    QProgressBar::chunk {{ background:{accent}; border-radius:3px; }}
    QProgressBar#WeakBar::chunk {{ background:{weak}; }}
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
