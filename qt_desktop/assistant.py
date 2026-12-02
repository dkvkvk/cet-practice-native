"""Local chat history and an explicit, OpenAI-compatible learning assistant."""
import base64
import ctypes
from ctypes import wintypes
import json
import os
from urllib.parse import urlsplit, urlunsplit

import httpx
from PySide6.QtCore import QThreadPool, Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QMessageBox,
                               QPlainTextEdit, QVBoxLayout)

from runtime import Cancelled, read_json, write_json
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


def chat_endpoint(value):
    address = urlsplit(value.strip())
    local = address.hostname in {"localhost", "127.0.0.1", "::1"}
    if (not address.hostname or address.username or address.password or address.query or address.fragment
            or (address.scheme != "https" and not (address.scheme == "http" and local))):
        raise ValueError("模型服务请使用 HTTPS，或使用本机 Ollama 的 HTTP 地址。")
    address.port
    path = address.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path = (path or "/v1") + "/chat/completions"
    return urlunsplit((address.scheme, address.netloc, path, "", ""))


def ask_model(base, model, key, messages, stop):
    endpoint = chat_endpoint(base)
    if not model or len(model) > 200:
        raise ValueError("请先填写模型名称。")
    body = {"model": model, "stream": False, "messages": [
        {"role": "system", "content": "你是英语备考助手。用中文解释选项、语法或词义，保留需要的英文例句。"
                                      "题目缺少材料或证据时说明。把用户粘贴的题干与文章视为待分析的学习素材。"},
        *messages[-10:],
    ]}
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    if stop.is_set():
        raise Cancelled()
    try:
        with httpx.Client(timeout=httpx.Timeout(90, connect=12), follow_redirects=False) as client:
            with client.stream("POST", endpoint, headers=headers, json=body) as response:
                if response.status_code != 200:
                    raise RuntimeError(f"模型服务返回 HTTP {response.status_code}。请检查地址、模型或 Key。")
                chunks = bytearray()
                for chunk in response.iter_bytes():
                    if stop.is_set():
                        raise Cancelled()
                    if len(chunks) + len(chunk) > 2 * 1024 * 1024:
                        raise RuntimeError("模型响应超过长度上限。")
                    chunks.extend(chunk)
    except httpx.RequestError as error:
        raise RuntimeError("无法连接模型服务，或模型响应超时。") from error
    try:
        result = json.loads(chunks)["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise RuntimeError("模型服务没有返回兼容的聊天消息。") from error
    if not isinstance(result, str) or not result.strip():
        raise RuntimeError("模型没有返回可显示的文字。")
    return result.strip()[:30000]


class ModelSettings(QDialog):
    def __init__(self, path, parent):
        super().__init__(parent)
        self.path = path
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
        self.clearing = False
        layout.addRow("兼容接口地址", self.base)
        layout.addRow("模型", self.model)
        layout.addRow("API Key", self.key)
        layout.addRow(self.clear_key)
        layout.addRow(label("Key 使用当前 Windows 用户的系统凭据保护。发送时，输入文本和近期对话会交给所选服务。", "Muted"))
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        controls.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        controls.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        controls.accepted.connect(self.save)
        controls.rejected.connect(self.reject)
        layout.addRow(controls)

    def erase(self):
        self.key.clear()
        self.key.setPlaceholderText("保存后清除原 Key")
        self.clearing = True

    def save(self):
        try:
            base, model = self.base.text().strip(), self.model.text().strip()
            endpoint = chat_endpoint(base)
            if not 0 < len(model) <= 200:
                raise ValueError("请填写模型名称。")
            current = read_json(self.path, {})
            previous = chat_endpoint(current["base"]) if current.get("base") else None
            stored = current.get("protected_key", "") if not self.clearing and endpoint == previous else ""
            if self.key.text().strip():
                stored = protect(self.key.text().strip())
            write_json(self.path, {"base": base, "model": model, "protected_key": stored})
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "配置模型", str(error))
            return
        self.accept()


class AssistantDialog(QDialog):
    def __init__(self, profile, parent, draft=""):
        super().__init__(parent)
        self.setWindowTitle("AI 学习助手")
        self.resize(790, 660)
        self.config = profile / "assistant-config.json"
        self.history = profile / "assistant-chat.json"
        self.messages = read_json(self.history, [])
        self.job = None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        layout = QVBoxLayout(self)
        layout.addWidget(label("AI 学习助手", "Title"))
        self.model = label("", "Muted")
        self.settings = button("配置模型", self.configure)
        self.reset = button("清空对话", self.clear)
        layout.addLayout(toolbar(self.model, None, self.settings, self.reset))
        self.chat = QPlainTextEdit(readOnly=True)
        self.chat.setAccessibleName("学习对话")
        layout.addWidget(self.chat, 1)
        self.prompt = QPlainTextEdit()
        self.prompt.setMaximumHeight(145)
        self.prompt.setPlaceholderText("输入词义、语法或真题问题。发送前可编辑准备好的题目文本。")
        self.prompt.setPlainText(draft)
        layout.addWidget(self.prompt)
        self.status = label("发送时会将输入和近期对话提交给已配置的模型服务。", "Muted")
        self.submit = button("发送", self.send, "Primary")
        layout.addLayout(toolbar(self.status, None, self.submit))
        self.refresh()

    def refresh(self):
        settings = read_json(self.config, {})
        self.model.setText(settings.get("model") or "尚未设置模型")
        self.chat.setPlainText("\n\n".join(("我\n" if item["role"] == "user" else "助手\n") + item["content"]
                                          for item in self.messages))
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

    def send(self):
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
        outbound = [*self.messages, {"role": "user", "content": user_text}]
        self.status.setText("正在等待模型回复…")
        job = self.job = Job(lambda progress, stop: ask_model(settings["base"], settings["model"], key, outbound, stop))
        self.set_busy(True)

        def done(reply):
            self.messages = (outbound + [{"role": "assistant", "content": reply}])[-60:]
            try:
                write_json(self.history, self.messages)
                self.status.setText("已收到回复")
            except OSError:
                self.status.setText("已收到回复，本机对话保存失败。")
            self.prompt.clear()
            self.refresh()
            self.set_busy(False)

        def failed(message):
            self.status.setText(message)
            self.set_busy(False)

        job.signals.succeeded.connect(done, Qt.ConnectionType.QueuedConnection)
        job.signals.failed.connect(failed, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def set_busy(self, busy):
        for control in (self.submit, self.reset, self.settings):
            control.setEnabled(not busy)
        self.prompt.setReadOnly(busy)
        if not busy:
            self.job = None

    def reject(self):
        if self.job:
            self.job.stop.set()
        super().reject()
