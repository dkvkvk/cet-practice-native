"""Local chat history and an explicit, OpenAI-compatible learning assistant."""
import base64
import ctypes
from ctypes import wintypes
import os
from PySide6.QtCore import QObject, QThreadPool, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QShortcut, QTextCharFormat, QTextCursor, QTextLength, QTextTableFormat
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFormLayout,
                               QLineEdit, QMessageBox, QPlainTextEdit, QTextEdit, QVBoxLayout,
                               QWidget)

from assistant_client import TASKS, ask_model, chat_endpoint
from runtime import read_json, write_json
from ui import ChoiceBox, Job, box, button, choose, label, reader, theme_colors, toolbar


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect(value, decrypt=False):
    if not value:
        return ""
    if os.name != "nt":
        raise OSError("当前系统不支持 Windows 凭据保护。")
    source = base64.b64decode(value, validate=True) if decrypt else value.encode("utf-8")
    buffer = (ctypes.c_ubyte * len(source)).from_buffer_copy(source)
    incoming = DataBlob(len(source), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    outgoing = DataBlob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    action = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    action.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    action.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not action(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise OSError("无法读取此 Windows 用户保存的 API Key，请重新设置。")
    try:
        result = ctypes.string_at(outgoing.data, outgoing.size)
        return result.decode("utf-8") if decrypt else base64.b64encode(result).decode("ascii")
    finally:
        kernel.LocalFree(outgoing.data)


class ReplySignals(QObject):
    fragment = Signal(str)
    source = Signal(str)


class ModelSettings(QDialog):
    def __init__(self, path, parent):
        super().__init__(parent)
        self.path = path
        self.probe_job = None
        self.setWindowTitle("配置模型")
        self.resize(550, 300)
        current = read_json(path, {})
        layout = QFormLayout(self)
        self.base = QLineEdit(current.get("base", ""))
        self.base.setPlaceholderText("https://api.openai.com/v1 或 http://localhost:11434/v1")
        self.model = QLineEdit(current.get("model", ""))
        self.model.setPlaceholderText("服务商提供的模型名称")
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("同一服务地址可留空沿用，换地址需重新填写")
        self.clear_key = button("清除已保存的 Key", self.erase)
        self.streaming = QCheckBox("边生成边显示")
        self.streaming.setChecked(current.get("stream", True))
        self.probe_status = label("", "Muted")
        self.test_connection = button("测试连接", self.probe)
        self.clearing = False
        layout.addRow("兼容接口地址", self.base)
        layout.addRow("模型", self.model)
        layout.addRow("API Key", self.key)
        layout.addRow(self.clear_key)
        layout.addRow("回复方式", self.streaming)
        layout.addRow(self.test_connection, self.probe_status)
        layout.addRow(label("Key 使用当前 Windows 用户的系统凭据保护。发送时，输入文本和近期对话会交给所选服务。", "Muted"))
        self.controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.controls.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        self.controls.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.controls.accepted.connect(self.save)
        self.controls.rejected.connect(self.reject)
        layout.addRow(self.controls)

    def erase(self):
        self.key.clear()
        self.key.setPlaceholderText("保存后清除原 Key")
        self.clearing = True

    def values(self):
        base, model = self.base.text().strip(), self.model.text().strip()
        endpoint = chat_endpoint(base)
        if not 0 < len(model) <= 200:
            raise ValueError("请填写模型名称。")
        current = read_json(self.path, {})
        previous = chat_endpoint(current["base"]) if current.get("base") else None
        stored = current.get("protected_key", "") if not self.clearing and endpoint == previous else ""
        return base, model, stored

    def probe(self):
        if self.probe_job:
            self.probe_job.stop.set()
            self.probe_status.setText("正在停止测试…")
            return
        try:
            base, model, stored = self.values()
            key = self.key.text().strip() or protect(stored, decrypt=True)
        except (OSError, ValueError) as error:
            self.probe_status.setText(str(error))
            return
        self.probe_status.setText("正在发送简短测试消息…")
        self.test_connection.setText("停止测试")
        controls = (self.base, self.model, self.key, self.clear_key, self.streaming,
                    self.controls.button(QDialogButtonBox.StandardButton.Save))
        for control in controls:
            control.setEnabled(False)
        job = self.probe_job = Job(lambda _, stop: ask_model(base, model, key, [{"role": "user", "content": "你好"}],
                                                            stop, stream=False, probe=True))
        def finished(message):
            self.probe_job = None
            self.probe_status.setText("已停止连接测试。" if job.stop.is_set() else message)
            self.test_connection.setText("测试连接")
            for control in controls:
                control.setEnabled(True)

        job.signals.succeeded.connect(lambda _: finished("连接正常，模型已返回回复。"), Qt.ConnectionType.QueuedConnection)
        job.signals.failed.connect(finished, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def save(self):
        try:
            base, model, stored = self.values()
            if self.key.text().strip():
                stored = protect(self.key.text().strip())
            write_json(self.path, {"base": base, "model": model, "protected_key": stored, "stream": self.streaming.isChecked()})
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "配置模型", str(error))
            return
        self.accept()

    def reject(self):
        if self.probe_job:
            self.probe_job.stop.set()
        super().reject()


class AssistantPanel(QWidget):
    def __init__(self, profile, snapshot_provider=None):
        super().__init__()
        self.snapshot_provider = snapshot_provider
        self.snapshot = None
        self.config = profile / "assistant-config.json"
        self.history = profile / "assistant-chat.json"
        self.messages = read_json(self.history, [])
        self.job = None
        self.last_reply = ""
        self.bubbles = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 26)
        layout.setSpacing(12)
        layout.addWidget(label("AI 学习助手", "Title"))
        layout.addWidget(label("选择辅导方式，围绕当前学习内容提问。", "Muted"))
        self.task = ChoiceBox()
        self.task.setAccessibleName("辅导方式")
        for key, (name, _) in TASKS.items():
            self.task.addItem(name, key)
        self.task.setMinimumWidth(166)
        self.model = label("", "Muted")
        self.model.setAccessibleName("已选模型")
        self.settings = button("模型配置", self.configure)
        self.reset = button("清空对话", self.clear, "Quiet")
        layout.addLayout(toolbar(self.task, None, self.model, self.settings))

        self.copy_reply = button("复制回复", self.copy_latest, "Quiet")
        self.context = QCheckBox("带上近期对话")
        self.context.setChecked(True)
        self.use_records = QCheckBox("允许使用本机学习汇总")
        self.preview_records = button("预览汇总", self.show_snapshot, "Quiet")
        self.use_records.toggled.connect(self.load_snapshot)
        self.task.currentIndexChanged.connect(self.update_coach_controls)
        self.sources = label("", "Kicker")
        self.sources.hide()
        self.chat = QTextEdit(readOnly=True)
        self.chat.setAcceptRichText(False)
        self.chat.setObjectName("ChatTranscript")
        self.chat.setAccessibleName("学习对话")
        self.chat.document().setDocumentMargin(17)
        layout.addWidget(self.chat, 1)
        layout.addWidget(self.sources)
        self.records_area, records = box("Flat", 0, 0)
        records.addLayout(toolbar(self.use_records, self.preview_records))
        layout.addLayout(toolbar(self.context, self.records_area, None, self.copy_reply, self.reset))
        self.prompt = QPlainTextEdit()
        self.prompt.setObjectName("ChatPrompt")
        self.prompt.setMaximumHeight(92)
        self.prompt.setMinimumHeight(64)
        self.prompt.setAccessibleName("提问内容")
        self.prompt.setPlaceholderText("输入问题，或编辑从题目带入的内容。")
        self.status = label("输入和勾选的数据会发送给所选模型。", "Muted")
        self.submit = button("发送", self.send, "Primary")
        self.submit.setMinimumWidth(92)
        self.submit.setToolTip("发送 · Ctrl+Enter")
        self.stop = button("停止生成", self.cancel_reply)
        composer, compose = box("Card", 10, 4)
        submit_row = toolbar(self.prompt, self.stop, self.submit)
        submit_row.setStretch(0, 1)
        compose.addLayout(submit_row)
        layout.addWidget(composer)
        layout.addWidget(self.status)
        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.send)
        self.update_coach_controls()
        self.refresh()
        self.set_busy(False)

    def prepare(self, draft, task):
        if not draft:
            return
        if self.job is not None:
            self.status.setText("当前回复还在生成，结束后可重新打开题目或词卡发起提问。")
            return
        previous = self.prompt.toPlainText().strip()
        if previous and previous != draft.strip() and not choose(self, "用这次的内容替换未发送的问题？", "AI 学习助手"):
            return
        self.task.setCurrentIndex(self.task.findData(task))
        self.context.setChecked(False)
        self.use_records.setChecked(False)
        self.sources.hide()
        self.prompt.setPlainText(draft)
        self.prompt.setFocus()

    def task_key(self):
        return self.task.currentData() or "general"

    def refresh(self):
        settings = read_json(self.config, {})
        model = settings.get("model")
        name = model or "尚未配置模型"
        self.model.setText(self.model.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 187))
        self.model.setToolTip(model or "")
        self.chat.setPlaceholderText("输入一个问题开始学习。" if model else "先配置模型，再发送你的问题。")
        self.bubbles.clear()
        self.chat.clear()
        for item in self.messages:
            user = item["role"] == "user"
            self.add_turn("我" if user else "AI 学习助手", item["content"], user)
        self.last_reply = next((item["content"] for item in reversed(self.messages) if item["role"] == "assistant"), "")
        vertical = self.chat.verticalScrollBar()
        vertical.setValue(vertical.maximum())

    def add_turn(self, title, text="", user=False):
        end = QTextCursor(self.chat.document())
        end.movePosition(QTextCursor.MoveOperation.End)
        if end.position():
            end.insertBlock()
        formatting = QTextTableFormat()
        formatting.setWidth(QTextLength(QTextLength.Type.PercentageLength, 72 if user else 83))
        formatting.setBorder(0)
        formatting.setCellPadding(12)
        formatting.setBorderCollapse(False)
        formatting.setCellSpacing(5)
        formatting.setTopMargin(5)
        formatting.setBottomMargin(5)
        formatting.setAlignment(Qt.AlignmentFlag.AlignRight if user else Qt.AlignmentFlag.AlignLeft)
        table = end.insertTable(1, 1, formatting)
        self.bubbles.append((table, user))
        self.color_bubble(table, user)
        end = table.cellAt(0, 0).firstCursorPosition()
        heading = QTextCharFormat()
        heading.setFontWeight(QFont.Weight.DemiBold)
        end.insertText(title, heading)
        end.insertText("\n" + text, QTextCharFormat())
        self.chat.setTextCursor(end)
        self.chat.ensureCursorVisible()
        return end

    @staticmethod
    def color_bubble(table, user):
        colors = theme_colors(bool(QApplication.instance().property("cetDarkTheme")))
        cell = table.cellAt(0, 0)
        formatting = cell.format()
        formatting.setBackground(QColor(colors["selected" if user else "faint"]))
        cell.setFormat(formatting)

    def recolor(self):
        for table, user in self.bubbles:
            self.color_bubble(table, user)

    def update_coach_controls(self):
        in_coach = self.task_key() == "coach"
        is_coach = in_coach and self.snapshot_provider is not None
        if in_coach:
            self.context.setChecked(False)
        self.records_area.setVisible(is_coach)
        if not is_coach:
            self.use_records.setChecked(False)
            self.sources.hide()

    def load_snapshot(self, checked):
        self.snapshot = None
        if checked and self.snapshot_provider:
            try:
                self.snapshot = self.snapshot_provider()
            except (OSError, RuntimeError, ValueError):
                self.use_records.setChecked(False)
                self.status.setText("读取本机学习汇总失败。仍可向教练请求通用建议。")
        self.preview_records.setEnabled(bool(self.snapshot))

    def show_snapshot(self):
        if not self.snapshot:
            return
        data = QDialog(self)
        data.setWindowTitle("可供教练使用的本机汇总")
        data.resize(490, 320)
        layout = QVBoxLayout(data)
        layout.addWidget(label("这些汇总仅在点击发送后，按本次提问发送给所选模型。", "Muted"))
        text = reader()
        words = self.snapshot["word_stats"]
        lines = [f"词卡共 {words['词卡总数']} 张，当前到期 {words['当前到期']} 张。"]
        review = self.snapshot.get("review_stats")
        if review:
            lines.append(f"\n{review['考试']} · 近 {review['天数']} 天交卷 {review['交卷次数']} 次")
            lines.append(f"待复盘错题 {review['待复盘错题总数（不限日期）']} 道（不限日期）")
            lines.extend(f"{row['名称']}：答对 {row['正确']} / {row['可判分']} 道，重复错题 {row['重复错题']} 道"
                         for row in review["题型"])
        text.setPlainText("\n".join(lines))
        layout.addWidget(text, 1)
        layout.addLayout(toolbar(None, button("关闭", data.accept)))
        data.exec()

    def configure(self):
        if ModelSettings(self.config, self).exec():
            self.refresh()

    def clear(self):
        if self.messages and choose(self, "清空本机保存的助手对话？"):
            try:
                write_json(self.history, [])
            except OSError:
                self.status.setText("本机对话清空失败。")
                return
            self.messages.clear()
            self.sources.hide()
            self.refresh()
            self.set_busy(False)

    def copy_latest(self):
        if self.last_reply:
            QApplication.clipboard().setText(self.last_reply)
            self.status.setText("已复制模型回复。")

    def cancel_reply(self):
        if self.job:
            self.job.stop.set()
            self.stop.setEnabled(False)
            self.status.setText("正在停止生成…")

    def send(self):
        if self.job is not None:
            return
        user_text = self.prompt.toPlainText().strip()
        if not 0 < len(user_text) <= 24000:
            self.status.setText("请输入 1 至 24000 个字。")
            return
        settings = read_json(self.config, {})
        if not settings.get("model"):
            self.configure()
            return
        try:
            key = protect(settings.get("protected_key", ""), decrypt=True)
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return
        entry = {"role": "user", "content": user_text}
        outbound = [*self.messages[-8:], entry] if self.context.isChecked() else [entry]
        task = self.task_key()
        snapshot = self.snapshot if task == "coach" and self.use_records.isChecked() else None
        progress = ReplySignals()
        self.refresh()
        self.add_turn(f"我 · {TASKS[task][0]}", user_text, user=True)
        reply_cursor = self.add_turn("AI 学习助手")
        self.sources.hide()
        self.status.setText("正在判断需要哪些学习数据…" if snapshot else "正在等待模型回复…")
        seen = []
        job = self.job = Job(lambda _, stop: ask_model(settings["base"], settings["model"], key, outbound, stop,
                                                       task=task, stream=settings.get("stream", True), emit=progress.fragment.emit,
                                                       study_tools=snapshot, report=progress.source.emit))
        self.set_busy(True)

        def show_source(names):
            if self.job is job and not job.stop.is_set():
                self.sources.setText(f"本次使用 · {names}")
                self.sources.show()
                self.status.setText("已准备学习汇总，正在生成复习安排…")

        def append(text):
            if self.job is not job or job.stop.is_set():
                return
            cursor = self.chat.textCursor()
            follow = self.chat.verticalScrollBar().value() >= self.chat.verticalScrollBar().maximum() - 2
            reply_cursor.insertText(text, QTextCharFormat())
            seen.append(text)
            if follow:
                self.chat.setTextCursor(reply_cursor)
                self.chat.ensureCursorVisible()
            else:
                self.chat.setTextCursor(cursor)
            self.status.setText("正在生成回复…")

        def done(reply):
            if job.stop.is_set():
                failed("已停止生成。")
                return
            self.messages = (self.messages + [entry, {"role": "assistant", "content": reply}])[-60:]
            try:
                write_json(self.history, self.messages)
                self.status.setText("已收到回复")
            except OSError:
                self.status.setText("已收到回复，本机对话保存失败。")
            self.prompt.clear()
            self.refresh()
            self.set_busy(False)

        def failed(message):
            shown = "".join(seen).strip()
            if shown:
                self.last_reply = shown
                reply_cursor.insertText("\n〔回复未完成，未写入历史。〕", QTextCharFormat())
            else:
                self.refresh()
            self.status.setText(("已停止生成。" if job.stop.is_set() else message) + " 原问题保留在输入框，可再次发送。")
            self.set_busy(False)

        progress.fragment.connect(append, Qt.ConnectionType.QueuedConnection)
        progress.source.connect(show_source, Qt.ConnectionType.QueuedConnection)
        job.signals.succeeded.connect(done, Qt.ConnectionType.QueuedConnection)
        job.signals.failed.connect(failed, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def set_busy(self, busy):
        for control in (self.submit, self.settings, self.task, self.context, self.use_records):
            control.setEnabled(not busy)
        self.reset.setEnabled(bool(self.messages) and not busy)
        self.preview_records.setEnabled(not busy and bool(self.snapshot))
        self.stop.setVisible(busy)
        self.stop.setEnabled(busy)
        self.copy_reply.setEnabled(bool(self.last_reply) and not busy)
        self.prompt.setReadOnly(busy)
        if not busy:
            self.job = None

