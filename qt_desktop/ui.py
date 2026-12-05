from pathlib import Path
import re
import threading

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QRunnable, QSize, Signal, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap,
                           QTextBlockFormat, QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QComboBox, QFrame, QHBoxLayout,
                               QLabel, QListView, QMenu, QMessageBox, QProgressBar, QProxyStyle, QPushButton,
                               QScrollArea, QStyle, QStyleOptionButton, QStyledItemDelegate, QTableWidget,
                               QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget)

from runtime import Cancelled

_CJK_CHAR_RE = re.compile(r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]")
_CJK_INNER_SPACE_RE = re.compile(r"([\u3400-\u9fff])[ \t]+(?=[\u3400-\u9fff])")
_READING_HEADING_LINES = {
    "中英对照", "参考译文", "文章段落译文", "参考范文", "范文译文", "句子精讲", "听力原文", "词库",
}


class AppStyle(QProxyStyle):
    """Consistent Fusion-based style with crisp vector checkboxes and no dotted focus rects."""

    def __init__(self):
        super().__init__("Fusion")

    def pixelMetric(self, metric, option=None, widget=None):
        if metric in (QStyle.PixelMetric.PM_IndicatorWidth, QStyle.PixelMetric.PM_IndicatorHeight):
            return 16
        return super().pixelMetric(metric, option, widget)

    def drawPrimitive(self, element, option, painter, widget=None):
        if element == QStyle.PrimitiveElement.PE_FrameFocusRect:
            return
        if element == QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            colors = theme_colors(bool(QApplication.instance().property("cetDarkTheme")))
            rect = QRectF(option.rect).adjusted(0.75, 0.75, -0.75, -0.75)
            side = min(rect.width(), rect.height())
            box_rect = QRectF(
                rect.center().x() - side / 2,
                rect.center().y() - side / 2,
                side,
                side,
            )
            enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
            hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
            checked = bool(option.state & QStyle.StateFlag.State_On)
            partial = bool(option.state & QStyle.StateFlag.State_NoChange)

            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            if checked or partial:
                fill = QColor(colors["accent"] if enabled else colors["disabled"])
                border = fill
            else:
                fill = QColor(colors["hover_card"] if (hovered and enabled) else (colors["sheet"] if enabled else colors["faint"]))
                border = QColor(colors["accent"] if (hovered and enabled) else (colors["border_strong"] if enabled else colors["border"]))

            painter.setPen(QPen(border, 1.25))
            painter.setBrush(fill)
            painter.drawRoundedRect(box_rect, 5.5, 5.5)

            if checked:
                check = QPainterPath()
                cx, cy, s = box_rect.center().x(), box_rect.center().y(), box_rect.width()
                check.moveTo(cx - s * 0.27, cy + s * 0.02)
                check.lineTo(cx - s * 0.06, cy + s * 0.23)
                check.lineTo(cx + s * 0.29, cy - s * 0.20)
                painter.setPen(QPen(QColor(colors["on"]), 1.85, Qt.PenStyle.SolidLine,
                                    Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(check)
            elif partial:
                painter.setPen(QPen(QColor(colors["on"]), 1.85, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(
                    QPoint(int(box_rect.left() + 4), int(box_rect.center().y())),
                    QPoint(int(box_rect.right() - 4), int(box_rect.center().y())),
                )
            painter.restore()
            return
        super().drawPrimitive(element, option, painter, widget)


def button(text, handler=None, style="Secondary"):
    control = QPushButton(text)
    control.setAutoDefault(False)
    control.setObjectName(style)
    control.setCursor(Qt.CursorShape.PointingHandCursor)
    if handler:
        control.clicked.connect(lambda _=False: handler())
    return control


def rounded_menu(parent=None):
    menu = QMenu(parent)
    menu.setWindowFlags(
        Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
    )
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    return menu


def menu_button(text, entries, style="Secondary"):
    control = button(text, style=style)
    menu = rounded_menu(control)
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
        card, body = box("Card", 18, 6)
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
    widget.verticalHeader().setDefaultSectionSize(46)
    widget.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    widget.horizontalHeader().setStretchLastSection(True)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setShowGrid(False)
    widget.setAlternatingRowColors(False)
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
        item = widget.item(index, column)
        if item is not None:
            item.setForeground(QBrush(color))


def reader():
    view = QTextEdit()
    view.setReadOnly(True)
    view.setAcceptRichText(False)
    view.document().setDocumentMargin(18)
    return view


def scroll_body():
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setContentsMargins(32, 26, 32, 28)
    layout.setSpacing(18)
    scroll.setWidget(content)
    return scroll, layout


def choose(parent, text, title="素笺研习"):
    return QMessageBox.question(parent, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes


class _ChoiceItemDelegate(QStyledItemDelegate):
    """Custom-painted popup menu rows: rounded pill highlight, zero harsh native blue."""

    def __init__(self, combo):
        super().__init__(combo)
        self.combo = combo

    def sizeHint(self, option, index):
        base = super().sizeHint(option, index)
        return QSize(base.width() + 28, 36)

    def paint(self, painter, option, index):
        colors = theme_colors(bool(QApplication.instance().property("cetDarkTheme")))
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected) or (index.row() == self.combo.currentIndex())

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pill = QRectF(option.rect).adjusted(2, 1.5, -2, -1.5)

        if selected and enabled:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors["selected"]))
            painter.drawRoundedRect(pill, 9, 9)
        elif hovered and enabled:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors["hover"]))
            painter.drawRoundedRect(pill, 9, 9)

        font = QFont(option.font)
        font.setWeight(QFont.Weight.Bold if selected else QFont.Weight.Normal)
        painter.setFont(font)
        text_color = colors["accent"] if (selected and enabled) else (colors["ink"] if enabled else colors["disabled"])
        painter.setPen(QColor(text_color))

        text_rect = pill.adjusted(10, 0, -26 if selected else -10, 0)
        text = painter.fontMetrics().elidedText(str(index.data() or ""), Qt.TextElideMode.ElideRight, int(text_rect.width()))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

        if selected and enabled:
            cx, cy = pill.right() - 14, pill.center().y()
            check = QPainterPath()
            check.moveTo(cx - 4.2, cy + 0.3)
            check.lineTo(cx - 1.2, cy + 3.3)
            check.lineTo(cx + 4.3, cy - 3.0)
            painter.setPen(QPen(QColor(colors["accent"]), 1.75, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(check)
        painter.restore()


class ChoiceBox(QComboBox):
    """Custom-painted dropdown selector with a polished rounded popup menu."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._popup_open = False
        self.setMinimumHeight(36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        view = QListView(self)
        view.setObjectName("ChoicePopupList")
        view.setMouseTracking(True)
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setSpacing(2)
        view.viewport().setAutoFillBackground(False)
        self.setView(view)
        self.setItemDelegate(_ChoiceItemDelegate(self))

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(hint.width() + 18, max(36, hint.height()))

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        return QSize(hint.width() + 18, max(36, hint.height()))

    def showPopup(self):
        self._popup_open = True
        view = self.view()
        metrics = self.fontMetrics()
        max_w = self.width()
        for idx in range(self.count()):
            max_w = max(max_w, metrics.horizontalAdvance(self.itemText(idx)) + 52)
        view.setMinimumWidth(max_w)
        container = view.parentWidget()
        if container is not None and container is not self:
            container.setObjectName("ChoicePopupContainer")
            if isinstance(container, QFrame):
                container.setFrameShape(QFrame.Shape.NoFrame)
                container.setLineWidth(0)
            container.setWindowFlags(
                Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
            )
            container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            container.setAutoFillBackground(False)
            container.setStyleSheet("QFrame#ChoicePopupContainer { background: transparent; border: 0; }")
        self.update()
        super().showPopup()
        if container is not None and container is not self:
            pos = self.mapToGlobal(QPoint(0, self.height() + 4))
            screen = self.screen()
            if screen is not None:
                avail = screen.availableGeometry()
                if pos.y() + container.height() > avail.bottom():
                    pos.setY(max(avail.top(), self.mapToGlobal(QPoint(0, 0)).y() - container.height() - 4))
                if pos.x() + container.width() > avail.right():
                    pos.setX(max(avail.left(), avail.right() - container.width()))
            container.move(pos)

    def hidePopup(self):
        super().hidePopup()
        self._popup_open = False
        self.update()

    def paintEvent(self, _event):
        colors = theme_colors(bool(QApplication.instance().property("cetDarkTheme")))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        active = self._popup_open or (self.hasFocus() and self.isEnabled())
        border = "accent" if active else "border_strong"
        fill = "faint" if not self.isEnabled() else "hover_card" if self.underMouse() else "sheet"
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(colors[border]), 1.2 if active else 1.0))
        painter.setBrush(QColor(colors[fill]))
        painter.drawRoundedRect(rect, 11, 11)

        painter.setFont(self.font())
        painter.setPen(QColor(colors["ink" if self.isEnabled() else "mute"]))
        text_rect = self.rect().adjusted(12, 0, -28, 0)
        text = self.fontMetrics().elidedText(self.currentText(), Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

        x, y = self.width() - 15, self.height() / 2.0
        chevron = QPainterPath()
        if self._popup_open:
            chevron.moveTo(x - 4, y + 1.8)
            chevron.lineTo(x, y - 2.2)
            chevron.lineTo(x + 4, y + 1.8)
        else:
            chevron.moveTo(x - 4, y - 1.8)
            chevron.lineTo(x, y + 2.2)
            chevron.lineTo(x + 4, y - 1.8)
        painter.setPen(QPen(QColor(colors["accent" if active else "mute"]), 1.5, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(chevron)


class SegmentedOptions(QFrame):
    currentIndexChanged = Signal(int)

    def __init__(self, options):
        super().__init__()
        self.setObjectName("SegmentTrack")
        self.values = tuple(value for _, value in options)
        self.group = QButtonGroup(self)
        self.index = 0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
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
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(colors["accent" if active else "mute"]), 1.5, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if name == "today":
        # Calendar with a subtle checkmark
        painter.drawRoundedRect(QRectF(2.5, 3.5, 13, 12), 2.2, 2.2)
        painter.drawLine(QRectF(6, 2, 6, 4.5).topLeft(), QRectF(6, 2, 6, 4.5).bottomLeft())
        painter.drawLine(QRectF(12, 2, 12, 4.5).topLeft(), QRectF(12, 2, 12, 4.5).bottomLeft())
        painter.drawLine(QRectF(3, 7, 15, 7).topLeft(), QRectF(3, 7, 15, 7).topRight())
        path = QPainterPath()
        path.moveTo(6.3, 11.2)
        path.lineTo(8.3, 13.0)
        path.lineTo(11.9, 9.5)
        painter.drawPath(path)
    elif name == "words":
        # Open book
        painter.drawRoundedRect(QRectF(2, 3.2, 14, 11.6), 2.0, 2.0)
        painter.drawLine(9, 4, 9, 14)
        painter.drawLine(QRectF(4.5, 6.8, 2.8, 0).topLeft(), QRectF(7.3, 6.8, 0, 0).topLeft())
        painter.drawLine(QRectF(10.7, 6.8, 2.8, 0).topLeft(), QRectF(13.5, 6.8, 0, 0).topLeft())
    elif name == "listening":
        # Headphones
        painter.drawArc(QRectF(2.8, 2.6, 12.4, 12.4), 0, 180 * 16)
        painter.drawRoundedRect(QRectF(2.2, 8.5, 3.5, 5.8), 1.4, 1.4)
        painter.drawRoundedRect(QRectF(12.3, 8.5, 3.5, 5.8), 1.4, 1.4)
    elif name == "papers":
        # Stacked exam paper sheets
        painter.drawRoundedRect(QRectF(4.5, 2.2, 10.5, 13), 1.8, 1.8)
        back = QPainterPath()
        back.moveTo(4.5, 5.0)
        back.lineTo(2.8, 5.0)
        back.lineTo(2.8, 15.8)
        back.lineTo(12.2, 15.8)
        painter.drawPath(back)
        painter.drawLine(7, 6.2, 12.5, 6.2)
        painter.drawLine(7, 9.2, 12.5, 9.2)
        painter.drawLine(7, 12.2, 10.5, 12.2)
    elif name == "review":
        # Bookmark ribbon
        bookmark = QPainterPath()
        bookmark.moveTo(4.5, 2.6)
        bookmark.lineTo(13.5, 2.6)
        bookmark.lineTo(13.5, 15.4)
        bookmark.lineTo(9.0, 12.2)
        bookmark.lineTo(4.5, 15.4)
        bookmark.closeSubpath()
        painter.drawPath(bookmark)
    elif name == "study":
        # Bar chart
        painter.drawLine(QRectF(2.5, 15.2, 13, 0).topLeft(), QRectF(15.5, 15.2, 0, 0).topLeft())
        for x, top in ((4.8, 10.2), (9.0, 6.5), (13.2, 3.5)):
            painter.drawLine(QRectF(x, 14.5, 0, 0).topLeft(), QRectF(x, top, 0, 0).topLeft())
    elif name == "report":
        # Clipboard with check lines
        painter.drawRoundedRect(QRectF(3.2, 3.2, 11.6, 12.6), 1.8, 1.8)
        painter.drawRoundedRect(QRectF(6.5, 1.8, 5, 2.6), 1.0, 1.0)
        painter.drawLine(6.2, 8.2, 11.8, 8.2)
        painter.drawLine(6.2, 11.4, 10.2, 11.4)
    elif name == "assistant":
        # Curved 4-point sparkle
        spark = QPainterPath()
        spark.moveTo(9, 2.0)
        spark.quadTo(9.5, 8.5, 16.0, 9.0)
        spark.quadTo(9.5, 9.5, 9.0, 16.0)
        spark.quadTo(8.5, 9.5, 2.0, 9.0)
        spark.quadTo(8.5, 8.5, 9.0, 2.0)
        painter.drawPath(spark)
    elif name == "settings":
        # Clean slider controls
        for y, knob_x in ((5.2, 6.5), (9.0, 11.5), (12.8, 7.8)):
            painter.drawLine(QRectF(2.6, y, 0, 0).topLeft(), QRectF(15.4, y, 0, 0).topLeft())
            painter.setBrush(QColor(colors["nav"]))
            painter.drawEllipse(QRectF(knob_x - 1.8, y - 1.8, 3.6, 3.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
    else:
        painter.drawRoundedRect(QRectF(3, 2, 12, 14), 1.8, 1.8)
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


THEME_PRESETS = {
    "oxford": {
        "label": "牛津研习 · 纸感靛蓝（方案 A）",
        "fonts": {
            "ui": "plex_noto",
            "display": "newsreader_serif",
            "reading": "newsreader_kai",
            "mono": "plex_mono",
        },
        "light": dict(
            bg="#F6F4EE",
            nav="#EFECE4",
            sheet="#FFFFFF",
            faint="#F3F0E8",
            border="#E3DDD1",
            border_strong="#CFC7B8",
            ink="#1F232C",
            ink_soft="#363D4B",
            mute="#6B717E",
            disabled="#9AA0AC",
            accent="#254D8E",
            accent_hover="#1E427C",
            press="#183666",
            on="#FFFFFF",
            selected="#E8EFFA",
            selected_border="#B7CBEB",
            hover="#EBE6DB",
            hover_card="#FAF8F4",
            focus="#3B6CB7",
            weak="#C27816",
            success="#237A57",
            success_bg="#E9F5EF",
            danger="#B83B3B",
            danger_bg="#FCEEEE",
            mark_bg="#F7E5A8",
            mark_ink="#26231B",
            code_bg="#EAE6DC",
        ),
        "dark": dict(
            bg="#16181D",
            nav="#1B1E25",
            sheet="#20242C",
            faint="#272C36",
            border="#323846",
            border_strong="#434B5D",
            ink="#ECEEF3",
            ink_soft="#D5D9E2",
            mute="#939BAD",
            disabled="#677084",
            accent="#7BA5EC",
            accent_hover="#90B5F2",
            press="#6492E3",
            on="#111827",
            selected="#26354E",
            selected_border="#3D5580",
            hover="#2A303C",
            hover_card="#282D38",
            focus="#7BA5EC",
            weak="#E0A54B",
            success="#52B788",
            success_bg="#1D352B",
            danger="#E07070",
            danger_bg="#3B2226",
            mark_bg="#5E4E1F",
            mark_ink="#FAF3D7",
            code_bg="#2E3442",
        ),
    },
    "modern": {
        "label": "现代书房 · 青瓷素雪（方案 B）",
        "fonts": {
            "ui": "inter_noto",
            "display": "inter_noto",
            "reading": "literata_noto",
            "mono": "jetbrains_mono",
        },
        "light": dict(
            bg="#F5F7F9",
            nav="#EBF0F4",
            sheet="#FFFFFF",
            faint="#EFF3F6",
            border="#DCE3E8",
            border_strong="#C5D0D8",
            ink="#1A2228",
            ink_soft="#33414A",
            mute="#60707C",
            disabled="#93A0AA",
            accent="#1B5E63",
            accent_hover="#154C50",
            press="#103D40",
            on="#FFFFFF",
            selected="#E3F2F3",
            selected_border="#A8D4D7",
            hover="#E4ECF0",
            hover_card="#F7FAFC",
            focus="#257B81",
            weak="#C07419",
            success="#1E7B58",
            success_bg="#E7F5EE",
            danger="#B83B3B",
            danger_bg="#FCEEEE",
            mark_bg="#F6E5A7",
            mark_ink="#1D221C",
            code_bg="#E6EDF1",
        ),
        "dark": dict(
            bg="#12171B",
            nav="#171D22",
            sheet="#1C232A",
            faint="#232C34",
            border="#2B3640",
            border_strong="#3C4B57",
            ink="#EAEFF2",
            ink_soft="#CBD5DC",
            mute="#8899A6",
            disabled="#5E6E7A",
            accent="#5CC6BD",
            accent_hover="#74D3CB",
            press="#46B3AA",
            on="#0D1717",
            selected="#1B3538",
            selected_border="#2E595E",
            hover="#243038",
            hover_card="#222B33",
            focus="#5CC6BD",
            weak="#E0A54B",
            success="#52B788",
            success_bg="#1B352A",
            danger="#E07070",
            danger_bg="#3B2226",
            mark_bg="#5E4E1F",
            mark_ink="#FAF3D7",
            code_bg="#26313A",
        ),
    },
    "notebook": {
        "label": "温润手账 · 杏宣苔青（方案 C）",
        "fonts": {
            "ui": "inter_noto",
            "display": "lora_kai",
            "reading": "sourceserif_kai",
            "mono": "jetbrains_mono",
        },
        "light": dict(
            bg="#FAF5EC",
            nav="#F2E9DB",
            sheet="#FFFDF9",
            faint="#F5EDE0",
            border="#E5DAC9",
            border_strong="#D1C2AC",
            ink="#26211B",
            ink_soft="#423A31",
            mute="#756A5D",
            disabled="#A69B8E",
            accent="#3B6248",
            accent_hover="#2F513B",
            press="#24402E",
            on="#FFFFFF",
            selected="#E8F1EB",
            selected_border="#B5CEBE",
            hover="#ECE2D2",
            hover_card="#FCF9F2",
            focus="#4D7C5D",
            weak="#BE7318",
            success="#2E744C",
            success_bg="#E8F3EC",
            danger="#B43E38",
            danger_bg="#FCEEEB",
            mark_bg="#F5E1A4",
            mark_ink="#26211B",
            code_bg="#EFE6D8",
        ),
        "dark": dict(
            bg="#191614",
            nav="#201C19",
            sheet="#26211E",
            faint="#2F2925",
            border="#3A332D",
            border_strong="#4E453D",
            ink="#F2ECE4",
            ink_soft="#D8CFC4",
            mute="#9E9386",
            disabled="#70665B",
            accent="#8FC09A",
            accent_hover="#A4CEAD",
            press="#79AF85",
            on="#131E16",
            selected="#25362B",
            selected_border="#3B5744",
            hover="#332C27",
            hover_card="#2E2823",
            focus="#8FC09A",
            weak="#E0A54B",
            success="#6BBF8A",
            success_bg="#1D3326",
            danger="#DF736D",
            danger_bg="#3B2322",
            mark_bg="#5E4D1F",
            mark_ink="#FAF3D7",
            code_bg="#332D28",
        ),
    },
}

FONT_OPTIONS = {
    "ui": {
        "plex_noto": ("IBM Plex Sans + 微软雅黑（推荐）", '"IBM Plex Sans","Microsoft YaHei UI","CET Study Sans",sans-serif', ["IBM Plex Sans", "Microsoft YaHei UI", "CET Study Sans"]),
        "inter_noto": ("Inter + 微软雅黑", '"Inter","Microsoft YaHei UI","CET Study Sans",sans-serif', ["Inter", "Microsoft YaHei UI", "CET Study Sans"]),
        "plex_source": ("IBM Plex Sans + 思源黑体（增强）", '"IBM Plex Sans","CET Study Sans","Microsoft YaHei UI",sans-serif', ["IBM Plex Sans", "CET Study Sans", "Microsoft YaHei UI"]),
        "kai_ui": ("Inter + 霞鹜文楷", '"Inter","CET Study Kai","Microsoft YaHei UI","CET Study Sans",sans-serif', ["Inter", "CET Study Kai", "Microsoft YaHei UI", "CET Study Sans"]),
        "system_ui": ("系统默认（微软雅黑）", '"Segoe UI","Microsoft YaHei UI",sans-serif', ["Segoe UI", "Microsoft YaHei UI"]),
    },
    "display": {
        "newsreader_serif": ("Newsreader + 思源宋体", '"Newsreader","CET Study Serif","CET Study Sans","Microsoft YaHei UI",serif', ["Newsreader", "CET Study Serif", "CET Study Sans", "Microsoft YaHei UI"]),
        "inter_noto": ("Inter + 思源黑体（现代无衬线）", '"Inter","CET Study Sans","Microsoft YaHei UI",sans-serif', ["Inter", "CET Study Sans", "Microsoft YaHei UI"]),
        "lora_kai": ("Lora + 霞鹜文楷（轻雅手账）", '"Lora","CET Study Kai","CET Study Serif","Microsoft YaHei UI",serif', ["Lora", "CET Study Kai", "CET Study Serif", "Microsoft YaHei UI"]),
        "sourceserif_serif": ("Source Serif 4 + 思源宋体", '"Source Serif 4","CET Study Serif","CET Study Sans","Microsoft YaHei UI",serif', ["Source Serif 4", "CET Study Serif", "CET Study Sans", "Microsoft YaHei UI"]),
        "literata_serif": ("Literata + 思源宋体", '"Literata","CET Study Serif","CET Study Sans","Microsoft YaHei UI",serif', ["Literata", "CET Study Serif", "CET Study Sans", "Microsoft YaHei UI"]),
    },
    "reading": {
        "newsreader_kai": ("Newsreader + 霞鹜文楷", '"Newsreader","CET Study Kai","CET Study Serif","Microsoft YaHei UI",serif', ["Newsreader", "CET Study Kai", "CET Study Serif", "Microsoft YaHei UI"]),
        "literata_noto": ("Literata + 思源黑体（电子书）", '"Literata","CET Study Sans","Microsoft YaHei UI",serif', ["Literata", "CET Study Sans", "Microsoft YaHei UI"]),
        "sourceserif_kai": ("Source Serif 4 + 霞鹜文楷", '"Source Serif 4","CET Study Kai","CET Study Serif","Microsoft YaHei UI",serif', ["Source Serif 4", "CET Study Kai", "CET Study Serif", "Microsoft YaHei UI"]),
        "lora_kai": ("Lora + 霞鹜文楷", '"Lora","CET Study Kai","CET Study Serif","Microsoft YaHei UI",serif', ["Lora", "CET Study Kai", "CET Study Serif", "Microsoft YaHei UI"]),
        "plex_noto": ("IBM Plex Sans + 思源黑体（无衬线）", '"IBM Plex Sans","CET Study Sans","Microsoft YaHei UI",sans-serif', ["IBM Plex Sans", "CET Study Sans", "Microsoft YaHei UI"]),
    },
    "mono": {
        "plex_mono": ("IBM Plex Mono", '"IBM Plex Mono","CET Study Sans","Consolas",monospace', ["IBM Plex Mono", "CET Study Sans", "Consolas"]),
        "jetbrains_mono": ("JetBrains Mono", '"JetBrains Mono","CET Study Sans","Consolas",monospace', ["JetBrains Mono", "CET Study Sans", "Consolas"]),
        "system_mono": ("Consolas（系统等宽）", '"Consolas","CET Study Sans",monospace', ["Consolas", "CET Study Sans"]),
    },
}


def active_preset(preset=None):
    if preset and preset in THEME_PRESETS:
        return preset
    app = QApplication.instance()
    stored = app.property("cetThemePreset") if app is not None else None
    return stored if stored in THEME_PRESETS else "oxford"


def theme_colors(dark=None, preset=None):
    app = QApplication.instance()
    if dark is None:
        dark = bool(app.property("cetDarkTheme")) if app is not None else False
    scheme = THEME_PRESETS[active_preset(preset)]
    return dict(scheme["dark" if dark else "light"])


def resolved_fonts(preset=None, overrides=None):
    scheme = THEME_PRESETS[active_preset(preset)]
    if overrides is None:
        app = QApplication.instance()
        raw = app.property("cetFontConfig") if app is not None else None
        overrides = raw if isinstance(raw, dict) else {}
    out = {}
    for role, default_key in scheme["fonts"].items():
        choices = FONT_OPTIONS[role]
        selected_key = overrides.get(role) or default_key
        if selected_key not in choices:
            selected_key = default_key
        _, css_stack, families = choices[selected_key]
        out[role] = css_stack
        out[f"{role}_families"] = list(families)
    return out


def stylesheet(dark, preset=None, fonts=None):
    font_map = resolved_fonts(preset, fonts)
    return """
    QWidget {{ background:{bg}; color:{ink}; font-family:{font_ui}; font-size:14px; }}
    QMainWindow, QDialog, QScrollArea {{ background:{bg}; }}
    QFrame#Sidebar {{ background:{nav}; border:0; border-right:1px solid {border}; }}
    QFrame#Flat {{ background:transparent; border:0; }}
    QFrame#Card, QFrame#Panel, QFrame#SidePanel, QFrame#FocusPanel, QFrame#Flashcard {{
        background:{sheet}; border:1px solid {border}; border-radius:16px;
    }}
    QFrame#AudioShelf {{
        background:{faint}; border:1px solid {border}; border-radius:14px;
    }}
    QFrame#ComposerCard {{
        background:{sheet}; border:1px solid {border_strong}; border-radius:18px;
    }}
    QFrame#SegmentTrack {{
        background:{faint}; border:1px solid {border}; border-radius:14px;
    }}
    QFrame#Divider {{ background:{border}; border:0; }}
    QLabel {{ background:transparent; }}
    QLabel#Brand {{ font-family:{font_display}; font-size:20px; font-weight:700; color:{ink}; }}
    QLabel#BrandSub {{ font-family:{font_mono}; font-size:11.5px; color:{mute}; }}
    QLabel#Title {{ font-family:{font_display}; font-size:28px; font-weight:700; color:{ink}; }}
    QLabel#FocusTitle {{ font-family:{font_display}; font-size:21px; font-weight:700; color:{ink}; }}
    QLabel#Heading {{ font-family:{font_display}; font-size:17px; font-weight:700; color:{ink}; }}
    QLabel#RowTitle {{ font-size:15px; font-weight:700; color:{ink}; }}
    QLabel#Display {{ font-family:{font_display}; font-size:36px; font-weight:700; color:{ink}; }}
    QLabel#VocabularyWord {{ font-family:{font_display}; font-size:48px; font-weight:700; color:{ink}; }}
    QLabel#Metric {{ font-family:{font_mono}; font-size:26px; font-weight:700; color:{ink}; }}
    QLabel#QuestionStem {{ font-family:{font_reading}; font-size:16px; font-weight:700; color:{ink}; }}
    QLabel#NavGroup {{ color:{mute}; font-size:11px; font-weight:700; padding-left:10px; }}
    QLabel#Muted {{ color:{mute}; font-size:13px; }}
    QLabel#Kicker {{ color:{accent}; font-size:13px; font-weight:700; }}
    QLabel#PillBadge {{
        color:{accent}; background:{selected}; border:1px solid {selected_border};
        border-radius:11px; padding:3px 10px; font-size:12px; font-weight:600;
    }}
    QLabel#ContextQuote {{
        font-family:{font_reading}; background:{faint}; border:1px solid {border}; border-radius:12px;
        padding:10px 14px; color:{ink_soft}; font-size:14px;
    }}
    QLabel#MonoLabel {{
        font-family:{font_mono}; font-size:13px; color:{mute};
    }}

    QPushButton {{
        border:1px solid {border_strong}; background:{sheet}; color:{ink};
        border-radius:11px; padding:7px 15px; min-height:20px; font-weight:400;
    }}
    QPushButton:hover {{ background:{hover_card}; border-color:{border_strong}; }}
    QPushButton:focus {{ border-color:{focus}; }}
    QPushButton:pressed {{ background:{hover}; border-color:{focus}; }}
    QPushButton:disabled {{ color:{disabled}; background:{faint}; border-color:{border}; }}

    QPushButton#Primary {{
        color:{on}; background:{accent}; border-color:{accent}; font-weight:700;
    }}
    QPushButton#Primary:hover {{ background:{accent_hover}; border-color:{accent_hover}; }}
    QPushButton#Primary:pressed {{ background:{press}; border-color:{press}; }}
    QPushButton#Primary:focus {{ border-color:{focus}; }}
    QPushButton#Primary:disabled {{ color:{disabled}; background:{faint}; border-color:{border}; }}

    QPushButton#Segment {{
        background:transparent; border:1px solid transparent; border-radius:11px;
        padding:5px 14px; min-height:18px; color:{mute}; font-weight:400;
    }}
    QPushButton#Segment:hover {{ color:{ink}; background:{hover}; }}
    QPushButton#Segment:checked {{
        color:{ink}; background:{sheet}; border-color:{border}; font-weight:700;
    }}
    QPushButton#Segment:focus {{ border-color:{focus}; }}

    QPushButton#AccentSoft {{
        color:{accent}; background:{selected}; border:1px solid {selected_border}; font-weight:700;
    }}
    QPushButton#AccentSoft:hover {{ background:{hover}; border-color:{accent}; }}
    QPushButton#AccentSoft:disabled {{ color:{disabled}; background:{faint}; border-color:{border}; }}

    QPushButton#MiniAction {{
        color:{accent}; background:{sheet}; border:1px solid {selected_border};
        border-radius:11px; padding:6px 12px; min-height:20px; font-size:13px; font-weight:600;
    }}
    QPushButton#MiniAction:hover {{ background:{selected}; border-color:{accent}; }}
    QPushButton#MiniAction:pressed {{ background:{hover}; border-color:{focus}; }}
    QPushButton#MiniAction:disabled {{ color:{disabled}; background:{faint}; border-color:{border}; }}

    QPushButton#Quiet {{
        color:{accent}; background:transparent; border-color:transparent; border-radius:11px; font-weight:400;
        padding:6px 12px;
    }}
    QPushButton#Quiet:hover {{ background:{hover}; }}
    QPushButton#Quiet:focus {{ border-color:{focus}; }}
    QPushButton#Quiet:disabled {{ color:{disabled}; background:transparent; }}

    QPushButton#Nav {{
        text-align:left; border:1px solid transparent; border-radius:11px;
        padding:8px 12px; min-height:18px; background:transparent; color:{ink_soft}; font-weight:400;
    }}
    QPushButton#Nav:hover {{ background:{hover}; color:{ink}; }}
    QPushButton#Nav:focus {{ border-color:{focus}; }}
    QPushButton#Nav[active="true"] {{
        color:{accent}; background:{selected}; border-color:{selected_border}; font-weight:700;
    }}
    QPushButton::menu-indicator {{ image:none; width:0; }}

    QMenu {{
        background:{sheet}; border:1px solid {border_strong}; border-radius:14px; padding:6px;
    }}
    QMenu::item {{
        padding:8px 20px 8px 14px; border-radius:9px; color:{ink};
    }}
    QMenu::item:selected {{ background:{selected}; color:{accent}; }}
    QMenu::item:disabled {{ color:{disabled}; }}
    QMenu::separator {{ height:1px; background:{border}; margin:4px 8px; }}

    QLineEdit, QTextEdit, QPlainTextEdit, QListWidget, QTableWidget, QSpinBox {{
        background:{sheet}; border:1px solid {border_strong}; border-radius:12px; padding:7px 11px;
        color:{ink}; selection-background-color:{selected}; selection-color:{ink};
    }}
    QTextEdit#ChatTranscript {{
        background:{sheet}; border:1px solid {border}; border-radius:16px; padding:0;
    }}
    QPlainTextEdit#ChatPrompt {{
        border:0; background:transparent; padding:4px;
    }}
    QTextEdit#CardMeaning {{
        font-family:{font_reading}; background:transparent; border:0; padding:4px; font-size:17px; color:{ink_soft};
    }}
    QFrame#ChoicePopupContainer {{ background:transparent; border:0; }}
    QListView#ChoicePopupList {{
        background:{sheet}; border:1px solid {border_strong}; border-radius:14px; padding:6px; outline:0;
    }}
    QScrollArea#AnswerOptions, QWidget#AnswerContent, QRadioButton {{ background:{sheet}; }}
    QFrame#AnswerChoice {{
        background:{sheet}; border:1px solid {border}; border-radius:13px;
    }}
    QFrame#AnswerChoice:hover {{ background:{hover_card}; border-color:{border_strong}; }}
    QFrame#AnswerChoice[chosen="true"] {{
        background:{selected}; border-color:{accent};
    }}
    QRadioButton#OptionLetter {{
        font-family:{font_mono}; background:transparent; padding:3px 6px; font-weight:700; color:{accent};
    }}
    QRadioButton#OptionLetter::indicator {{ image:none; width:0; height:0; border:0; }}
    QRadioButton#OptionLetter:focus {{ color:{accent}; }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus {{ border-color:{accent}; }}
    QPlainTextEdit#ChatPrompt:focus {{ border:0; }}

    QCheckBox {{ background:transparent; spacing:8px; color:{ink}; }}
    QCheckBox:disabled {{ color:{disabled}; }}

    QTableWidget {{ gridline-color:{border}; border-radius:14px; padding:0; }}
    QTableWidget::item {{ border-bottom:1px solid {border}; padding:5px 10px; }}
    QTableWidget::item:selected {{ background:{selected}; color:{ink}; }}
    QHeaderView::section {{
        background:{faint}; color:{mute}; font-weight:700; font-size:12.5px;
        padding:10px; border:0; border-bottom:1px solid {border};
    }}

    QTabWidget::pane {{ border:0; border-top:1px solid {border}; background:{bg}; }}
    QTabBar::tab {{
        background:transparent; color:{mute}; border:0; border-bottom:2px solid transparent;
        padding:10px 16px; font-weight:400;
    }}
    QTabBar::tab:hover {{ color:{ink}; background:{hover}; }}
    QTabBar::tab:focus {{ border-bottom-color:{focus}; }}
    QTabBar::tab:selected {{ border-bottom-color:{accent}; color:{accent}; font-weight:700; }}

    QListWidget::item {{ padding:7px 10px; border-radius:9px; }}
    QListWidget::item:selected {{ background:{selected}; color:{accent}; }}
    QListWidget#AnswerGrid {{ font-family:{font_mono}; border:0; padding:1px; background:{sheet}; }}
    QListWidget#AnswerGrid::item {{
        padding:2px; margin:2px; border:1px solid {border}; border-radius:9px; color:{ink};
    }}
    QListWidget#AnswerGrid::item:selected {{
        color:{accent}; border-color:{accent}; background:{selected}; font-weight:700;
    }}
    QRadioButton {{ padding:9px 5px; }}
    QProgressBar {{ border:0; background:{border}; height:8px; border-radius:4px; color:{ink}; }}
    QProgressBar::chunk {{ background:{accent}; border-radius:4px; }}
    QProgressBar#WeakBar::chunk {{ background:{weak}; }}
    QSlider {{ background:transparent; }}
    QSlider::groove:horizontal {{ border:0; height:5px; background:{border}; border-radius:2px; }}
    QSlider::sub-page:horizontal {{ background:{accent}; border-radius:2px; }}
    QSlider::handle:horizontal {{ margin:-5px 0; width:14px; height:14px; background:{accent}; border-radius:7px; }}
    QScrollBar:vertical {{ background:transparent; width:8px; margin:4px 0; }}
    QScrollBar::handle:vertical {{ background:{border_strong}; min-height:24px; border-radius:4px; }}
    QScrollBar::handle:vertical:hover {{ background:{mute}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; height:0; }}
    QSplitter::handle {{ background:{bg}; width:8px; }}
    """.format(
        **theme_colors(dark, preset),
        font_ui=font_map["ui"],
        font_display=font_map["display"],
        font_reading=font_map["reading"],
        font_mono=font_map["mono"],
    )


def clean_cjk_spaces(text):
    if not isinstance(text, str):
        return ""
    return _CJK_INNER_SPACE_RE.sub(r"\1", text.replace("\r\n", "\n").replace("\r", "\n"))


def join_pdf_lines(text):
    """Reflow PDF-wrapped line endings within a single paragraph block."""
    lines = [line.strip() for line in clean_cjk_spaces(text).split("\n") if line.strip()]
    result = ""
    for line in lines:
        if not result:
            result = line
            continue
        prev = result[-1]
        nxt = line[0]
        if prev == "-":
            result += line
        elif _CJK_CHAR_RE.search(prev) and _CJK_CHAR_RE.search(nxt):
            result += line
        else:
            result += " " + line
    return re.sub(r"[ \t]{2,}", " ", _CJK_INNER_SPACE_RE.sub(r"\1", result))


def reflow_prose(text):
    """Reflow paragraphs separated by blank lines while preserving paragraph labels."""
    if not isinstance(text, str):
        return ""
    normalized = clean_cjk_spaces(text)
    paragraphs = []
    for raw_block in re.split(r"\n\s*\n", normalized):
        stripped = raw_block.strip()
        if not stripped:
            continue
        lines = stripped.splitlines()
        # Keep short standalone paragraph labels (e.g. "[A]", "P1") on their own line if present
        if len(lines) >= 2 and re.match(r"^(?:\[[A-Za-z0-9]+\]|P\d+)$", lines[0].strip()):
            head = lines[0].strip()
            body = join_pdf_lines("\n".join(lines[1:]))
            paragraphs.append(f"{head}\n{body}" if body else head)
        else:
            paragraphs.append(join_pdf_lines(stripped))
    return "\n\n".join(paragraphs)


def format_subjective_prompt(text, section):
    """Split paper source tag, Directions instructions, and body prose cleanly."""
    if not isinstance(text, str):
        return ""
    lines = clean_cjk_spaces(text).split("\n")
    parts = []
    if lines and re.match(r"^\s*真题卷", lines[0]):
        source = lines.pop(0).strip()
        if source:
            parts.append(source)
    if section == "translation":
        body_start = next(
            (idx for idx, line in enumerate(lines) if re.match(r'^[\s“「（(《]*[\u3400-\u9fff]', line)),
            -1,
        )
        if body_start > 0:
            instr = reflow_prose("\n".join(lines[:body_start]))
            body = reflow_prose("\n".join(lines[body_start:]))
            if instr:
                parts.append(instr)
            if body:
                parts.append(body)
            return "\n\n".join(parts)
    rest = reflow_prose("\n".join(lines))
    if rest:
        parts.append(rest)
    return "\n\n".join(parts)


def block_text(value, reflow=False, section=""):
    if value is None:
        return ""
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return ""
        if reflow:
            if section in {"writing", "translation"}:
                return format_subjective_prompt(stripped, section)
            return reflow_prose(stripped)
        return clean_cjk_spaces(stripped)
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        sep = "\n\n" if reflow else "\n"
        return sep.join(filter(None, (block_text(item, reflow=reflow, section=section) for item in value)))
    if isinstance(value, dict):
        if any(k in value for k in ("en", "cn", "text")):
            prefix = " · ".join(str(value[k]) for k in ("speaker", "label") if value.get(k))
            body = "\n".join(
                clean_cjk_spaces(str(value[k]).strip()) if not reflow else reflow_prose(str(value[k]))
                for k in ("text", "en", "cn") if value.get(k)
            )
            return (prefix + "\n" + body).strip() if prefix else body
        return "\n".join(
            block_text(item, reflow=reflow, section=section)
            for item in value.values() if isinstance(item, (str, list, dict))
        )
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
    blocks = [
        block_text(material.get("directions"), reflow=True),
        block_text(content.get("title")),
    ]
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
        prose_fields = ("prompt", "passage", "passage2", "passages", "paragraphs", "texts", "instructions", "prose")
        for name in ("prompt", "passage", "passage2", "passages", "paragraphs", "texts", "sentences",
                     "instructions", "prose", "options"):
            if content.get(name):
                blocks.append(block_text(content[name], reflow=(name in prose_fields), section=section))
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


READING_SCALES = {"compact": ("紧凑", .875, .9), "normal": ("标准", 1, 1), "large": ("舒阔", 1.19, 1.08)}


def reading_scale_choice(value="normal"):
    control = ChoiceBox()
    control.setAccessibleName("阅读字号")
    for key, (name, _, _) in READING_SCALES.items():
        control.addItem(name, key)
    control.setCurrentIndex(control.findData(value))
    return control


def scale_editing_document(editor, scale):
    """Apply paragraph spacing without replacing the draft or moving the insertion point."""
    _, size, line = READING_SCALES[scale]
    editor.setStyleSheet(f"font-size: {round(16 * size)}px;")
    cursor = QTextCursor(editor.document())
    cursor.select(QTextCursor.SelectionType.Document)
    spacing = QTextBlockFormat()
    spacing.setLineHeight(round(135 * line), QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
    cursor.mergeBlockFormat(spacing)


def set_reading_document(editor, text, dark=None, *, scale="normal"):
    """Populate a QTextEdit with editorial reading typography while keeping exact character offsets."""
    if dark is None:
        app = QApplication.instance()
        dark = bool(app.property("cetDarkTheme")) if app is not None else False
    colors = theme_colors(dark)
    _, size, line_scale = READING_SCALES[scale]

    doc = editor.document()
    doc.clear()
    doc.setDocumentMargin(20)
    cursor = QTextCursor(doc)

    fonts = resolved_fonts()
    base_font = QFont(fonts["reading_families"][0], 11)
    base_font.setFamilies(fonts["reading_families"])
    base_font.setPixelSize(round(16 * size))

    body_char = QTextCharFormat()
    body_char.setFont(base_font)
    body_char.setForeground(QColor(colors["ink"]))

    meta_char = QTextCharFormat()
    meta_font = QFont(fonts["ui_families"][0], 10)
    meta_font.setFamilies(fonts["ui_families"])
    meta_font.setPixelSize(round(13 * size))
    meta_char.setFont(meta_font)
    meta_char.setForeground(QColor(colors["mute"]))

    dir_char = QTextCharFormat()
    dir_font = QFont(fonts["reading_families"][0], 10)
    dir_font.setFamilies(fonts["reading_families"])
    dir_font.setPixelSize(round(13.5 * size))
    dir_font.setItalic(True)
    dir_char.setFont(dir_font)
    dir_char.setForeground(QColor(colors["mute"]))

    heading_char = QTextCharFormat()
    heading_font = QFont(fonts["display_families"][0], 11)
    heading_font.setFamilies(fonts["display_families"])
    heading_font.setPixelSize(round(15.5 * size))
    heading_font.setWeight(QFont.Weight.Bold)
    heading_char.setFont(heading_font)
    heading_char.setForeground(QColor(colors["accent"]))

    lines = (text or "").split("\n")
    for idx, line in enumerate(lines):
        stripped = line.strip()
        is_meta = idx == 0 and stripped.startswith("真题卷")
        is_directions = stripped.startswith("Directions:")
        is_heading = (
            stripped in _READING_HEADING_LINES
            or bool(re.match(r"^(?:第\s+\d+\s+段|篇目\s+\d+\s+·\s+)", stripped))
        )

        block_fmt = QTextBlockFormat()
        if not stripped:
            block_fmt.setLineHeight(round(90 * line_scale), QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            block_fmt.setTopMargin(0)
            block_fmt.setBottomMargin(0)
        elif is_meta:
            block_fmt.setLineHeight(round(150 * line_scale), QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            block_fmt.setTopMargin(0)
            block_fmt.setBottomMargin(2)
        elif is_directions:
            block_fmt.setLineHeight(round(155 * line_scale), QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            block_fmt.setTopMargin(0)
            block_fmt.setBottomMargin(4)
        elif is_heading:
            block_fmt.setLineHeight(round(150 * line_scale), QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            block_fmt.setTopMargin(8 if idx > 0 else 0)
            block_fmt.setBottomMargin(3)
        else:
            block_fmt.setLineHeight(round(172 * line_scale), QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            block_fmt.setTopMargin(0)
            block_fmt.setBottomMargin(4)

        if idx == 0:
            cursor.setBlockFormat(block_fmt)
        else:
            cursor.insertBlock(block_fmt)

        fmt = meta_char if is_meta else dir_char if is_directions else heading_char if is_heading else body_char
        if line:
            cursor.insertText(line, fmt)

    cursor.movePosition(QTextCursor.MoveOperation.Start)
    editor.setTextCursor(cursor)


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
