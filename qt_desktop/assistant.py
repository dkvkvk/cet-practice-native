"""Local chat history and an explicit, OpenAI-compatible learning assistant."""
import base64
import ctypes
from ctypes import wintypes
import os
from PySide6.QtCore import QObject, QThreadPool, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QLineEdit, QMessageBox, QPlainTextEdit, QVBoxLayout)

from assistant_client import TASKS, ask_model, chat_endpoint
from runtime import read_json, write_json
from ui import button, choose, label, toolbar, Job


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


class AssistantDialog(QDialog):
    def __init__(self, profile, parent, draft="", task="general"):
        super().__init__(parent)
        self.setWindowTitle("AI 学习助手")
        self.resize(790, 660)
        self.config = profile / "assistant-config.json"
        self.history = profile / "assistant-chat.json"
        self.messages = read_json(self.history, [])
        self.job = None
        self.last_reply = ""
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        layout = QVBoxLayout(self)
        layout.addWidget(label("AI 学习助手", "Title"))
        self.model = label("", "Muted")
        self.settings = button("配置模型", self.configure)
        self.reset = button("清空对话", self.clear)
        layout.addLayout(toolbar(self.model, None, self.settings, self.reset))
        self.task = QComboBox()
        self.task.setAccessibleName("学习任务")
        for key, (name, _) in TASKS.items():
            self.task.addItem(name, key)
        self.task.setCurrentIndex(max(0, self.task.findData(task)))
        self.context = QCheckBox("带上近期对话")
        self.context.setChecked(not bool(draft))
        layout.addLayout(toolbar(self.task, self.context, None))
        self.chat = QPlainTextEdit(readOnly=True)
        self.chat.setAccessibleName("学习对话")
        layout.addWidget(self.chat, 1)
        self.prompt = QPlainTextEdit()
        self.prompt.setMaximumHeight(145)
        self.prompt.setPlaceholderText("输入词义、语法或真题问题。发送前可编辑准备好的题目文本。")
        self.prompt.setPlainText(draft)
        layout.addWidget(self.prompt)
        self.status = label("发送时会把输入交给所选模型。勾选后会一并发送近期对话。", "Muted")
        self.submit = button("发送", self.send, "Primary")
        self.stop = button("停止生成", self.cancel_reply)
        self.copy_reply = button("复制回复", self.copy_latest)
        layout.addWidget(self.status)
        layout.addLayout(toolbar(self.copy_reply, None, self.stop, self.submit))
        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut.activated.connect(self.send)
        self.refresh()
        self.set_busy(False)

    def refresh(self):
        settings = read_json(self.config, {})
        self.model.setText(settings.get("model") or "尚未设置模型")
        self.chat.setPlainText("\n\n".join(("我\n" if item["role"] == "user" else "助手\n") + item["content"]
                                          for item in self.messages))
        self.last_reply = next((item["content"] for item in reversed(self.messages) if item["role"] == "assistant"), "")
        vertical = self.chat.verticalScrollBar()
        vertical.setValue(vertical.maximum())

    def configure(self):
        if ModelSettings(self.config, self).exec():
            self.refresh()

    def clear(self):
        if self.messages and choose(self, "清空本机保存的助手对话？"):
            write_json(self.history, [])
            self.messages.clear()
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
        task = self.task.currentData()
        progress = ReplySignals()
        self.refresh()
        self.chat.appendPlainText(f"\n我 · {TASKS[task][0]}\n{user_text}\n\n助手")
        self.status.setText("正在等待模型回复…")
        seen = []
        job = self.job = Job(lambda _, stop: ask_model(settings["base"], settings["model"], key, outbound, stop,
                                                       task=task, stream=settings.get("stream", True), emit=progress.fragment.emit))
        self.set_busy(True)

        def append(text):
            if self.job is not job or job.stop.is_set():
                return
            cursor = self.chat.textCursor()
            follow = self.chat.verticalScrollBar().value() >= self.chat.verticalScrollBar().maximum() - 2
            end = QTextCursor(self.chat.document())
            end.movePosition(QTextCursor.MoveOperation.End)
            end.insertText(("" if seen else "\n") + text)
            seen.append(text)
            if follow:
                self.chat.setTextCursor(end)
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
                self.chat.appendPlainText("\n〔回复未完成，未写入历史。〕")
            else:
                self.refresh()
            self.status.setText(("已停止生成。" if job.stop.is_set() else message) + " 原问题保留在输入框，可再次发送。")
            self.set_busy(False)

        progress.fragment.connect(append, Qt.ConnectionType.QueuedConnection)
        job.signals.succeeded.connect(done, Qt.ConnectionType.QueuedConnection)
        job.signals.failed.connect(failed, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def set_busy(self, busy):
        for control in (self.submit, self.reset, self.settings, self.task, self.context):
            control.setEnabled(not busy)
        self.stop.setEnabled(busy)
        self.copy_reply.setEnabled(bool(self.last_reply) and not busy)
        self.prompt.setReadOnly(busy)
        if not busy:
            self.job = None

    def reject(self):
        self.cancel_reply()
        super().reject()
