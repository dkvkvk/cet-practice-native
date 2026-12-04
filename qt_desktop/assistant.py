"""Local chat history, shared storage, full panel, and compact non-modal mini popup."""
import base64
import ctypes
from ctypes import wintypes
import os
import time
from PySide6.QtCore import QObject, QPoint, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPlainTextEdit, QTextEdit, QVBoxLayout, QWidget)

from assistant_client import TASKS, ask_model, chat_endpoint
from markdown_view import render_chat_document
from prompts import TASK_GROUPS, VISIBLE_TASKS
from runtime import read_json, write_json
from ui import ChoiceBox, Job, box, button, choose, label, reader, rounded_menu, theme_colors, toolbar

GENERAL_THREAD = "general"
GENERAL_TITLE = "总对话（随时询问）"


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
    tool = Signal(object)
    words = Signal(object)


class ChatStore:
    """Shared local persistence for general chat and per-paper threads."""

    def __init__(self, profile):
        self.profile = profile
        self.config = profile / "assistant-config.json"
        self.history = profile / "assistant-chat.json"
        self.threads_path = profile / "assistant-threads.json"

    def load_threads(self):
        raw = read_json(self.threads_path, {})
        if not isinstance(raw, dict):
            return {"order": [], "threads": {}}
        raw_threads = raw.get("threads")
        threads = dict(raw_threads) if isinstance(raw_threads, dict) else {}
        order = [tid for tid in (raw.get("order") or []) if tid in threads]
        for tid in threads:
            if tid not in order:
                order.append(tid)
        return {"order": order, "threads": threads}

    def save_threads(self, data):
        write_json(self.threads_path, data)

    def thread_messages(self, tid, cache=None):
        if tid == GENERAL_THREAD:
            return read_json(self.history, [])
        data = cache if cache is not None else self.load_threads()
        entry = data["threads"].get(tid) or {}
        return list(entry.get("messages") or [])

    def save_messages(self, tid, msgs, cache=None):
        if tid == GENERAL_THREAD:
            write_json(self.history, list(msgs))
            return cache if cache is not None else self.load_threads()
        data = cache if cache is not None else self.load_threads()
        entry = data["threads"].setdefault(
            tid,
            {"title": tid, "paper_key": tid, "updated_at": time.time(), "messages": []},
        )
        entry["messages"] = list(msgs)
        entry["updated_at"] = time.time()
        order = [existing for existing in data["order"] if existing != tid]
        data["order"] = [tid, *order]
        self.save_threads(data)
        return data

    def ensure_thread(self, thread_id, title="", cache=None):
        tid = (thread_id or "").strip()
        if not tid or tid == GENERAL_THREAD:
            return GENERAL_THREAD, (cache if cache is not None else self.load_threads())
        data = cache if cache is not None else self.load_threads()
        threads = data["threads"]
        entry = threads.get(tid)
        if entry is None:
            threads[tid] = {
                "title": title.strip() or tid,
                "paper_key": tid,
                "updated_at": time.time(),
                "messages": [],
            }
            order = [existing for existing in data["order"] if existing != tid]
            data["order"] = [tid, *order]
            self.save_threads(data)
        elif title.strip() and entry.get("title") != title.strip():
            entry["title"] = title.strip()
            self.save_threads(data)
        return tid, data

    def delete_thread(self, tid, cache=None):
        data = cache if cache is not None else self.load_threads()
        data["threads"].pop(tid, None)
        data["order"] = [existing for existing in data["order"] if existing != tid]
        self.save_threads(data)
        return data


class ModelSettings(QDialog):
    def __init__(self, path, parent):
        super().__init__(parent)
        self.path = path
        self.probe_job = None
        self.setWindowTitle("配置模型")
        self.resize(560, 340)
        current = read_json(path, {})
        layout = QFormLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(11)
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
        self.controls.button(QDialogButtonBox.StandardButton.Save).setObjectName("Primary")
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


class _ChatViewMixin:
    """Shared streaming, persistence, context-retention, and rendering engine for AI chat views."""

    def _init_chat_core(self, store, snapshot_provider=None, on_words_added=None, exam_provider=None):
        self.store = store
        self.config = store.config
        self.history = store.history
        self.threads_path = store.threads_path
        self._threads = store.load_threads()
        self.snapshot_provider = snapshot_provider
        self.on_words_added = on_words_added
        self.exam_provider = exam_provider
        self.snapshot = None
        self.current_thread = GENERAL_THREAD
        self.messages = list(store.thread_messages(GENERAL_THREAD, self._threads))
        self.job = None
        self.last_reply = ""
        self._turns = []
        self._ephemeral_turns = {}
        self._live_text = None
        self._live_tools = []
        self._committed_words = []
        self._context_one_shot = False
        self._shutting_down = False
        self._active_task = "general"
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(60)
        self._render_timer.timeout.connect(self._flush_stream_render)

    def task_key(self):
        return self._active_task or "general"

    def set_active_task(self, task):
        key = task if task in TASKS else "general"
        self._active_task = key
        if hasattr(self, "task"):
            shown = key if key in VISIBLE_TASKS else TASK_GROUPS.get(key, "general")
            idx = self.task.findData(shown)
            if idx >= 0:
                self.task.blockSignals(True)
                self.task.setCurrentIndex(idx)
                self.task.blockSignals(False)
        if hasattr(self, "mode_badge"):
            self.mode_badge.setText(TASKS[key][0])
        if hasattr(self, "update_coach_controls"):
            self.update_coach_controls()

    def _render_chat(self, scroll_bottom=False, keep_scroll=False):
        colors = theme_colors(bool(QApplication.instance().property("cetDarkTheme")))
        scrollbar = self.chat.verticalScrollBar()
        old_val = scrollbar.value()
        at_bottom = old_val >= scrollbar.maximum() - 4
        if not self._turns and self._live_text is None:
            self.chat.clear()
            return
        streaming = ("AI 学习助手", self._live_text, list(self._live_tools)) if self._live_text is not None else None
        self.chat.setHtml(render_chat_document(self._turns, colors, streaming=streaming))
        if scroll_bottom or (not keep_scroll and at_bottom):
            scrollbar.setValue(scrollbar.maximum())
        elif keep_scroll:
            scrollbar.setValue(min(old_val, scrollbar.maximum()))

    def _flush_stream_render(self):
        if self._live_text is not None:
            self._render_chat()

    def _rebuild_turns(self):
        self._live_text = None
        self._live_tools = []
        ephem = (self._ephemeral_turns.get(self.current_thread) or {}).get("turns") or []
        self._turns = [
            {
                "role": item["role"],
                "title": "我" if item["role"] == "user" else "AI 学习助手",
                "content": item["content"],
                "tools": item.get("tools") or [],
            }
            for item in self.messages
        ] + list(ephem)
        self._render_chat(scroll_bottom=True)
        self.last_reply = next((item["content"] for item in reversed(self.messages) if item["role"] == "assistant"), "")

    def add_turn(self, title, text="", user=False):
        if user:
            self._turns.append({"role": "user", "title": title, "content": text})
            self._render_chat(scroll_bottom=True)
            return None
        if text:
            self._turns.append({"role": "assistant", "title": title, "content": text})
            self._render_chat(scroll_bottom=True)
        else:
            self._live_text = ""
            self._live_tools = []
            self._render_chat(scroll_bottom=True)
        return None

    def recolor(self):
        self._render_chat(keep_scroll=True)

    def copy_latest(self):
        if self.last_reply:
            QApplication.clipboard().setText(self.last_reply)
            self.status.setText("已复制模型回复。")

    def cancel_reply(self):
        if self.job:
            self.job.stop.set()
            self.stop.setEnabled(False)
            self.status.setText("正在停止生成…")

    def configure(self):
        if ModelSettings(self.config, self).exec():
            self.refresh()

    def _run_send(self, user_text, *, snapshot=None, allow_write=False, on_complete=None, on_reply=None, exam_name=None):
        if self.job is not None:
            return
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
        target_thread = self.current_thread
        self._threads = self.store.load_threads()
        if target_thread == self.current_thread:
            self.messages = list(self.store.thread_messages(target_thread, self._threads))
        pending_ephem = self._ephemeral_turns.pop(target_thread, None)
        if pending_ephem and pending_ephem.get("has_reply") and user_text != pending_ephem.get("user_text"):
            self.messages = (self.messages + [pending_ephem["user_entry"], pending_ephem["assistant_entry"]])[-100:]
            try:
                self._threads = self.store.save_messages(target_thread, self.messages, self._threads)
            except OSError:
                pass
        entry = {"role": "user", "content": user_text}
        outbound = [*self.messages[-12:], entry] if self.context.isChecked() else [entry]
        task = self.task_key()
        if exam_name is None:
            exam_name = self.exam_provider() if self.exam_provider else ""
        progress = ReplySignals()
        self.refresh()
        self.add_turn(f"我 · {TASKS[task][0]}", user_text, user=True)
        self.add_turn("AI 学习助手")
        self.sources.hide()
        self._committed_words = []
        self.status.setText("正在准备学习工具并连接模型…" if (snapshot or allow_write) else "正在等待模型回复…")
        seen = []
        job = self.job = Job(
            lambda _, stop: ask_model(
                settings["base"],
                settings["model"],
                key,
                outbound,
                stop,
                task=task,
                stream=settings.get("stream", True),
                emit=progress.fragment.emit,
                study_tools=snapshot,
                report=progress.source.emit,
                allow_write=allow_write,
                on_tool=progress.tool.emit,
                on_words=progress.words.emit,
                exam_name=exam_name,
            )
        )
        self.set_busy(True)

        def show_source(names):
            if not self._shutting_down and self.job is job and not job.stop.is_set():
                self.sources.setText(f"本次使用 · {names}")
                self.sources.show()

        def handle_tool(event):
            if self._shutting_down or self.job is not job or job.stop.is_set():
                return
            stage = event.get("stage")
            tool_name = event.get("tool", "")
            tool_label = event.get("label", tool_name)
            detail = event.get("detail", "")
            if stage == "call":
                self._live_tools.append(
                    {"tool": tool_name, "label": tool_label, "status": "running", "detail": detail}
                )
                self.status.setText(f"正在调用工具：{tool_label}…")
                names = "、".join(dict.fromkeys(item["label"] for item in self._live_tools))
                self.sources.setText(f"本次使用 · {names}")
                self.sources.show()
            elif stage == "result":
                for item in reversed(self._live_tools):
                    if item["tool"] == tool_name and item["status"] == "running":
                        item["status"] = "done"
                        break
                self.status.setText("工具结果已返回，正在生成回复…")
            self._render_chat()

        def capture_words(entries):
            if not self._shutting_down and self.job is job and not job.stop.is_set() and entries:
                self._committed_words = list(entries)

        def append(text):
            if self._shutting_down or self.job is not job or job.stop.is_set():
                return
            seen.append(text)
            self._live_text = "".join(seen)
            if len(seen) == 1:
                self._render_timer.stop()
                self._flush_stream_render()
            elif not self._render_timer.isActive():
                self._render_timer.start()
            self.status.setText("正在生成回复…")

        def done(reply):
            self._render_timer.stop()
            if self._shutting_down:
                self.job = None
                return
            added_count = 0
            if self._committed_words and self.on_words_added:
                try:
                    added_count = int(self.on_words_added(self._committed_words) or 0)
                except (OSError, RuntimeError, ValueError):
                    added_count = 0
            tools_saved = [
                {"tool": t["tool"], "label": t["label"], "status": "done", "detail": t["detail"]}
                for t in self._live_tools
            ]
            assistant_entry = {"role": "assistant", "content": reply}
            if tools_saved:
                assistant_entry["tools"] = tools_saved
            self._ephemeral_turns.pop(target_thread, None)
            try:
                self._threads = self.store.load_threads()
                existing_msgs = list(self.store.thread_messages(target_thread, self._threads))
                updated_msgs = (existing_msgs + [entry, assistant_entry])[-100:]
                self._threads = self.store.save_messages(target_thread, updated_msgs, self._threads)
                if target_thread == self.current_thread:
                    self.messages = updated_msgs
                if self._committed_words:
                    self.status.setText(
                        f"已收到回复 · 已加入 {added_count} 张新词卡"
                        if added_count
                        else "已收到回复 · 词卡已更新"
                    )
                else:
                    self.status.setText("已收到回复")
            except OSError:
                self.status.setText("已收到回复，本机对话保存失败。")
            if self._context_one_shot:
                self._context_one_shot = False
                if self.task_key() != "coach":
                    self.context.setChecked(True)
            self.prompt.clear()
            if on_complete:
                on_complete()
            if on_reply:
                try:
                    on_reply(reply)
                except (OSError, ValueError) as error:
                    self.status.setText(f"已收到回复，习作精批保存失败。{error}")
            self.refresh()
            self._after_chat_update()
            self.set_busy(False)

        def failed(message):
            self._render_timer.stop()
            if self._shutting_down:
                self.job = None
                return
            shown = "".join(seen).strip()
            tools_saved = [
                {"tool": t["tool"], "label": t["label"], "status": "done" if t["status"] == "done" else "running", "detail": t["detail"]}
                for t in self._live_tools
            ]
            user_turn = {"role": "user", "title": f"我 · {TASKS[task][0]}", "content": user_text}
            if shown:
                self.last_reply = shown
                note = "〔已停止生成，可继续追问或修改原问题重发。〕" if job.stop.is_set() else f"〔回复中断：{message}〕"
                full = f"{shown}\n\n{note}"
                asst_turn = {"role": "assistant", "title": "AI 学习助手", "content": full, "tools": tools_saved}
                assistant_entry = {"role": "assistant", "content": full}
                if tools_saved:
                    assistant_entry["tools"] = tools_saved
                self._ephemeral_turns[target_thread] = {
                    "has_reply": True,
                    "user_text": user_text,
                    "user_entry": entry,
                    "assistant_entry": assistant_entry,
                    "turns": [user_turn, asst_turn],
                }
            else:
                reason = "已停止生成" if job.stop.is_set() else message
                asst_turn = {"role": "assistant", "title": "AI 学习助手", "content": f"〔未能完成回复：{reason}〕", "tools": tools_saved}
                self._ephemeral_turns[target_thread] = {
                    "has_reply": False,
                    "user_text": user_text,
                    "turns": [user_turn, asst_turn],
                }
            self.refresh()
            self.status.setText(("已停止生成。" if job.stop.is_set() else message) + " 原问题保留在输入框，可再次发送。")
            self.set_busy(False)

        progress.fragment.connect(append, Qt.ConnectionType.QueuedConnection)
        progress.source.connect(show_source, Qt.ConnectionType.QueuedConnection)
        progress.tool.connect(handle_tool, Qt.ConnectionType.QueuedConnection)
        progress.words.connect(capture_words, Qt.ConnectionType.QueuedConnection)
        job.signals.succeeded.connect(done, Qt.ConnectionType.QueuedConnection)
        job.signals.failed.connect(failed, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def _after_chat_update(self):
        pass


class AssistantPanel(_ChatViewMixin, QWidget):
    def __init__(self, profile, snapshot_provider=None, on_words_added=None, exam_provider=None, store=None):
        super().__init__()
        self._init_chat_core(store or ChatStore(profile), snapshot_provider, on_words_added, exam_provider)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 18)
        layout.setSpacing(10)
        layout.addWidget(label("AI 研习助教", "Title"))
        layout.addWidget(label("按试卷号自动归档对话，也可切到「总对话」随时提问；Agent 支持按需查询本机学习数据。", "Muted"))
        self.task = ChoiceBox()
        self.task.setAccessibleName("辅导方式")
        for key in VISIBLE_TASKS:
            self.task.addItem(TASKS[key][0], key)
        self.task.activated.connect(lambda idx: self.set_active_task(self.task.itemData(idx)))
        self.task.setMinimumWidth(148)
        self.quick_actions = button("快捷模板 ▾", style="MiniAction")
        self.quick_actions.setAccessibleName("更多 AI 快捷功能")
        self.quick_actions.setToolTip("一键填充常用学习模板")
        self.quick_menu = self._build_quick_menu()
        self.quick_actions.setMenu(self.quick_menu)
        self.model = label("", "Muted")
        self.model.setWordWrap(False)
        self.model.setAccessibleName("已选模型")
        self.settings = button("模型配置", self.configure)
        self.reset = button("清空对话", self.clear, "Quiet")
        layout.addLayout(toolbar(self.task, self.quick_actions, None, self.model, self.settings))

        self.general_btn = button("总对话", lambda: self.select_thread(GENERAL_THREAD), "AccentSoft")
        self.general_btn.setAccessibleName("总对话")
        self.general_btn.setToolTip("切换到单独的总对话，随时自由提问")
        self.thread_selector = ChoiceBox()
        self.thread_selector.setAccessibleName("当前对话")
        self.thread_selector.setMinimumWidth(220)
        self.thread_selector.activated.connect(self._on_thread_combo)
        self.drawer_toggle = button("按卷查询", self.toggle_drawer, "MiniAction")
        self.drawer_toggle.setAccessibleName("按试卷查询对话")
        self.drawer_toggle.setToolTip("展开或收起按试卷号分类的对话列表")
        thread_bar = toolbar(self.general_btn, self.thread_selector, self.drawer_toggle)
        thread_bar.setStretch(1, 1)
        layout.addLayout(thread_bar)

        self.copy_reply = button("复制回复", self.copy_latest, "Quiet")
        self.context = QCheckBox("带上近期对话")
        self.context.setChecked(True)
        self.context.clicked.connect(lambda _: setattr(self, "_context_one_shot", False))
        self.use_records = QCheckBox("读取学习数据")
        self.preview_records = button("预览汇总", self.show_snapshot, "Quiet")
        self.allow_write = QCheckBox("允许添加词卡")
        self.use_records.toggled.connect(self.load_snapshot)
        self.task.currentIndexChanged.connect(self.update_coach_controls)
        self.sources = label("", "Kicker")
        self.sources.hide()

        self.thread_drawer, drawer_layout = box("Panel", 10, 8)
        self.thread_drawer.setFixedWidth(236)
        self.delete_thread_btn = button("删除", self.delete_current_thread, "Quiet")
        drawer_layout.addLayout(toolbar(label("对话列表", "RowTitle"), None, self.delete_thread_btn))
        self.thread_search = QLineEdit(placeholderText="搜索试卷号、年份或内容…")
        self.thread_search.setAccessibleName("搜索试卷对话")
        self.thread_search.textChanged.connect(lambda _: self._refresh_thread_list())
        drawer_layout.addWidget(self.thread_search)
        self.thread_list = QListWidget()
        self.thread_list.setAccessibleName("按试卷分类的对话列表")
        self.thread_list.itemClicked.connect(self._on_thread_item_clicked)
        drawer_layout.addWidget(self.thread_list, 1)
        self.thread_drawer.hide()

        self.chat = QTextEdit(readOnly=True)
        self.chat.setAcceptRichText(True)
        self.chat.setObjectName("ChatTranscript")
        self.chat.setAccessibleName("学习对话")
        self.chat.document().setDocumentMargin(16)
        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(10)
        body_row.addWidget(self.thread_drawer)
        body_row.addWidget(self.chat, 1)
        layout.addLayout(body_row, 1)
        layout.addWidget(self.sources)
        self.records_area, records = box("Flat", 0, 0)
        records.addLayout(toolbar(self.use_records, self.preview_records, self.allow_write))
        layout.addLayout(toolbar(self.context, self.records_area, None, self.copy_reply, self.reset))
        self.prompt = QPlainTextEdit()
        self.prompt.setObjectName("ChatPrompt")
        self.prompt.setMaximumHeight(86)
        self.prompt.setMinimumHeight(54)
        self.prompt.setAccessibleName("提问内容")
        self.prompt.setPlaceholderText("输入问题，或编辑从题目带入的内容。")
        self.status = label("输入和勾选的数据会发送给所选模型。", "Muted")
        self.submit = button("发送", self.send, "Primary")
        self.submit.setMinimumWidth(90)
        self.submit.setToolTip("发送 · Ctrl+Enter")
        self.stop = button("停止生成", self.cancel_reply)
        composer, compose = box("ComposerCard", 10, 4)
        submit_row = toolbar(self.prompt, self.stop, self.submit)
        submit_row.setStretch(0, 1)
        submit_row.setAlignment(self.stop, Qt.AlignmentFlag.AlignBottom)
        submit_row.setAlignment(self.submit, Qt.AlignmentFlag.AlignBottom)
        compose.addLayout(submit_row)
        layout.addWidget(composer)
        layout.addWidget(self.status)
        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.send)
        self._last_template = ""
        self.update_coach_controls()
        self._sync_thread_controls()
        self.refresh()
        self.set_busy(False)

    def _after_chat_update(self):
        self._sync_thread_controls()

    def reload_current_thread(self):
        if self.job is not None:
            return
        self._threads = self.store.load_threads()
        self.messages = list(self.store.thread_messages(self.current_thread, self._threads))
        self.refresh()
        self._sync_thread_controls()

    def _sync_thread_controls(self):
        is_general = self.current_thread == GENERAL_THREAD
        self.general_btn.setObjectName("AccentSoft" if is_general else "MiniAction")
        self.general_btn.style().unpolish(self.general_btn)
        self.general_btn.style().polish(self.general_btn)

        general_count = len(self.messages) if is_general else len(self.store.thread_messages(GENERAL_THREAD, self._threads))
        self.thread_selector.blockSignals(True)
        self.thread_selector.clear()
        self.thread_selector.addItem(f"{GENERAL_TITLE}（{general_count}）", GENERAL_THREAD)
        for tid in self._threads["order"]:
            entry = self._threads["threads"].get(tid) or {}
            msgs = self.messages if tid == self.current_thread else (entry.get("messages") or [])
            label_title = entry.get("title") or tid
            self.thread_selector.addItem(f"{label_title}（{len(msgs)}）", tid)
        idx = self.thread_selector.findData(self.current_thread)
        self.thread_selector.setCurrentIndex(idx if idx >= 0 else 0)
        self.thread_selector.blockSignals(False)
        self.delete_thread_btn.setEnabled(not is_general and self.job is None)
        self._refresh_thread_list()

    def _refresh_thread_list(self):
        query = self.thread_search.text().strip().casefold()
        self.thread_list.blockSignals(True)
        self.thread_list.clear()

        def add_row(tid, caption, tooltip=""):
            item = QListWidgetItem(caption)
            item.setData(Qt.ItemDataRole.UserRole, tid)
            if tooltip:
                item.setToolTip(tooltip)
            self.thread_list.addItem(item)
            if tid == self.current_thread:
                self.thread_list.setCurrentItem(item)

        gen_msgs = self.messages if self.current_thread == GENERAL_THREAD else self.store.thread_messages(GENERAL_THREAD, self._threads)
        gen_blob = f"{GENERAL_TITLE} " + " ".join(m.get("content", "") for m in gen_msgs[-6:])
        if not query or query in gen_blob.casefold():
            add_row(GENERAL_THREAD, f"★ {GENERAL_TITLE}（{len(gen_msgs)}）", "随时询问 · 独立总对话")

        for tid in self._threads["order"]:
            entry = self._threads["threads"].get(tid) or {}
            title = entry.get("title") or tid
            paper_key = entry.get("paper_key") or tid
            msgs = self.messages if tid == self.current_thread else (entry.get("messages") or [])
            blob = f"{title} {paper_key} " + " ".join(m.get("content", "") for m in msgs[-6:])
            if query and query not in blob.casefold():
                continue
            add_row(tid, f"{title}（{len(msgs)}）", f"试卷号：{paper_key}")
        self.thread_list.blockSignals(False)

    def _on_thread_combo(self, index):
        tid = self.thread_selector.itemData(index)
        if tid:
            self.select_thread(tid)

    def _on_thread_item_clicked(self, item):
        tid = item.data(Qt.ItemDataRole.UserRole)
        if tid:
            self.select_thread(tid)

    def select_thread(self, thread_id, title=""):
        if self.job is not None:
            self.status.setText("当前回复还在生成，请先等待结束或停止后再切换对话。")
            idx = self.thread_selector.findData(self.current_thread)
            if idx >= 0:
                self.thread_selector.blockSignals(True)
                self.thread_selector.setCurrentIndex(idx)
                self.thread_selector.blockSignals(False)
            return False
        self._threads = self.store.load_threads()
        tid, self._threads = self.store.ensure_thread(thread_id, title, self._threads)
        self.current_thread = tid
        self.messages = list(self.store.thread_messages(tid, self._threads))
        self.sources.hide()
        self.refresh()
        self._sync_thread_controls()
        self.set_busy(False)
        return True

    def toggle_drawer(self):
        opening = not self.thread_drawer.isVisible()
        self.thread_drawer.setVisible(opening)
        self.drawer_toggle.setText("收起列表" if opening else "按卷查询")
        if opening:
            self._refresh_thread_list()
            self.thread_search.setFocus()

    def delete_current_thread(self):
        if self.current_thread == GENERAL_THREAD or self.job is not None:
            return
        entry = self._threads["threads"].get(self.current_thread) or {}
        title = entry.get("title") or self.current_thread
        if not choose(self, f"删除「{title}」的对话记录？（总对话不会受影响）"):
            return
        try:
            self._threads = self.store.delete_thread(self.current_thread, self._threads)
        except OSError:
            self.status.setText("删除对话记录失败。")
            return
        self._ephemeral_turns.pop(self.current_thread, None)
        self.select_thread(GENERAL_THREAD)
        self.status.setText("已删除该试卷对话并切回总对话。")

    def _build_quick_menu(self):
        menu = rounded_menu(self.quick_actions)
        items = (
            (
                "错题归因诊断",
                "diagnosis",
                "请读取我近期的作答统计与待复盘错题：\n1. 按题型归纳主要薄弱点与重复出错原因；\n2. 给出未来 3 天的针对性练习量与复盘纠错清单。",
                True,
                False,
                False,
            ),
            (
                "今日复习计划",
                "coach",
                "请读取我当前的到期词卡与近期各题型正确率，为我安排一份今日 30 分钟按优先级排序的复习计划（精确到分钟与具体任务）。",
                True,
                False,
                False,
            ),
            None,
            (
                "作文 / 翻译润色",
                "polish",
                "【提问目标】\n请按对应考试评分标准为我的写作/翻译估分、逐句批改并给出两档高分润色范文。\n\n【题目要求】\n（在这里粘贴题目要求）\n\n【我的草稿】\n",
                False,
                False,
                True,
            ),
            (
                "提炼高频词入词本",
                "keywords",
                "【提问目标】\n请从下面材料中提炼 5-8 个高频核心词与常考同义替换，并调用工具将最值得复习的重点词直接加入我的单词本。\n\n【原文材料】\n",
                False,
                True,
                True,
            ),
        )
        for spec in items:
            if spec is None:
                menu.addSeparator()
                continue
            caption, task, template, read_records, allow_write, wrap_existing = spec
            action = menu.addAction(caption)
            action.triggered.connect(
                lambda _=False, t=task, p=template, r=read_records, w=allow_write, we=wrap_existing:
                self.apply_quick_action(t, p, read_records=r, allow_write=w, wrap_existing=we)
            )
        return menu

    def apply_quick_action(self, task, template, *, read_records=False, allow_write=False, wrap_existing=False):
        if self.job is not None:
            return
        self.set_active_task(task)
        self.context.setChecked(False)
        self._context_one_shot = True
        can_read = self.snapshot_provider is not None
        can_write = self.on_words_added is not None or can_read
        self.use_records.setChecked(bool(read_records and can_read))
        self.allow_write.setChecked(bool(allow_write and can_write))
        self.sources.hide()
        existing = self.prompt.toPlainText().strip()
        if wrap_existing and existing and existing != self._last_template.strip():
            new_text = f"{template.rstrip()}\n\n{existing}"
        else:
            new_text = template
        self._last_template = new_text
        self.prompt.setPlainText(new_text)
        cursor = self.prompt.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.prompt.setTextCursor(cursor)
        self.prompt.setFocus()
        flags = []
        if self.use_records.isChecked():
            flags.append("读取学习数据")
        if self.allow_write.isChecked():
            flags.append("允许添加词卡")
        mode_name = TASKS.get(self.task_key(), ("学习助手",))[0]
        extra = f"，已开启{'与'.join(flags)}" if flags else ""
        self.status.setText(f"已套用「{mode_name}」模板{extra}，确认或补充内容后点击发送。")

    def prepare(self, draft, task, *, read_records=False, allow_write=False, thread_id=None, thread_title=""):
        if not draft:
            return
        if self.job is not None:
            self.status.setText("当前回复还在生成，结束后可重新打开题目或词卡发起提问。")
            return
        self.select_thread(thread_id or GENERAL_THREAD, thread_title)
        previous = self.prompt.toPlainText().strip()
        if previous and previous != draft.strip() and not choose(self, "用这次的内容替换未发送的问题？", "AI 学习助手"):
            return
        self.set_active_task(task)
        self.context.setChecked(False)
        self._context_one_shot = True
        can_read = self.snapshot_provider is not None
        can_write = self.on_words_added is not None or can_read
        self.use_records.setChecked(bool(read_records and can_read))
        self.allow_write.setChecked(bool(allow_write and can_write))
        self.sources.hide()
        self._last_template = draft.strip()
        self.prompt.setPlainText(draft)
        self.prompt.setFocus()
        if self.use_records.isChecked() or self.allow_write.isChecked():
            flags = []
            if self.use_records.isChecked():
                flags.append("读取学习数据")
            if self.allow_write.isChecked():
                flags.append("允许添加词卡")
            self.status.setText(f"已带入题目内容并勾选{'与'.join(flags)}，确认后点击发送。")

    def refresh(self):
        settings = read_json(self.config, {})
        model = settings.get("model")
        name = model or "尚未配置模型"
        self.model.setText(self.model.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 187))
        self.model.setToolTip(model or "")
        self.chat.setPlaceholderText("输入一个问题开始学习。" if model else "先配置模型，再发送你的问题。")
        self._rebuild_turns()

    def update_coach_controls(self):
        if self.task_key() == "coach":
            self.context.setChecked(False)
        has_provider = self.snapshot_provider is not None
        self.records_area.setVisible(has_provider)
        self.allow_write.setVisible(self.on_words_added is not None or has_provider)
        if not has_provider:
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
        data.resize(500, 340)
        layout = QVBoxLayout(data)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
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

    def clear(self):
        has_ephem = bool(self._ephemeral_turns.get(self.current_thread))
        if (self.messages or has_ephem) and choose(self, "清空当前对话的本机记录？"):
            previous = list(self.messages)
            prev_ephem = self._ephemeral_turns.pop(self.current_thread, None)
            self.messages.clear()
            try:
                self._threads = self.store.save_messages(self.current_thread, self.messages, self._threads)
            except OSError:
                self.messages = previous
                if prev_ephem is not None:
                    self._ephemeral_turns[self.current_thread] = prev_ephem
                self.status.setText("本机对话清空失败。")
                return
            self.sources.hide()
            self.refresh()
            self._sync_thread_controls()
            self.set_busy(False)

    def send(self):
        user_text = self.prompt.toPlainText().strip()
        snapshot = self.snapshot if self.use_records.isChecked() else None
        allow_write = self.allow_write.isChecked()
        self._run_send(user_text, snapshot=snapshot, allow_write=allow_write)

    def set_busy(self, busy):
        for control in (
            self.submit,
            self.settings,
            self.task,
            self.quick_actions,
            self.general_btn,
            self.thread_selector,
            self.drawer_toggle,
            self.thread_search,
            self.thread_list,
            self.context,
            self.use_records,
            self.allow_write,
        ):
            control.setEnabled(not busy)
        self.delete_thread_btn.setEnabled(self.current_thread != GENERAL_THREAD and not busy)
        self.reset.setEnabled((bool(self.messages) or bool(self._ephemeral_turns.get(self.current_thread))) and not busy)
        self.preview_records.setEnabled(not busy and bool(self.snapshot))
        self.stop.setVisible(busy)
        self.stop.setEnabled(busy)
        self.copy_reply.setEnabled(bool(self.last_reply) and not busy)
        self.prompt.setReadOnly(busy)
        if not busy:
            self.job = None


class AssistantMiniPopup(_ChatViewMixin, QDialog):
    """Compact, non-modal floating assistant anchored beside the question without blocking content."""

    def __init__(self, store, parent, snapshot_provider=None, on_words_added=None, exam_provider=None, on_updated=None):
        super().__init__(parent)
        self._init_chat_core(store, snapshot_provider, on_words_added, exam_provider)
        self.on_updated = on_updated
        self._attached_draft = ""
        self._reply_handler = None
        self._request_exam = None
        self._pending_read_records = False
        self._pending_allow_write = False
        self._collapsed = False
        self._expanded_size = (448, 550)
        self._placing = False
        self._user_moved = False
        self._shutting_down = False
        self.setModal(False)
        self.setWindowTitle("AI 伴学")
        self.setMinimumSize(340, 120)
        self.resize(*self._expanded_size)
        if parent is not None and hasattr(parent, "finished"):
            parent.finished.connect(self.shutdown)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(9)

        self.header_title = label("AI 伴学", "RowTitle")
        self.header_title.setWordWrap(False)
        self.mode_badge = label(TASKS["general"][0], "PillBadge")
        self.mode_badge.setWordWrap(False)
        self.copy_reply = button("复制", self.copy_latest, "Quiet")
        self.reset = button("清空", self.clear, "Quiet")
        self.settings_btn = button("配置模型", self.configure, "Quiet")
        self.collapse_btn = button("收起", self.toggle_collapse, "Quiet")
        head = toolbar(self.header_title, self.mode_badge, None, self.copy_reply, self.reset,
                       self.settings_btn, self.collapse_btn)
        head.setSpacing(4)
        outer.addLayout(head)

        self.body_widget, body = box("Flat", 0, 8)
        outer.addWidget(self.body_widget, 1)

        self.context = QCheckBox(self)
        self.context.setChecked(True)
        self.context.hide()

        self.chat = QTextEdit(readOnly=True)
        self.chat.setAcceptRichText(True)
        self.chat.setObjectName("ChatTranscript")
        self.chat.setAccessibleName("伴学小窗对话")
        self.chat.document().setDocumentMargin(12)
        body.addWidget(self.chat, 1)

        self.sources = label("", "Kicker")
        self.sources.hide()
        body.addWidget(self.sources)

        self.attachment_bar, attach_layout = box("AudioShelf", 8, 2)
        self.attachment_label = label("", "Muted")
        attach_layout.addLayout(toolbar(
            self.attachment_label, None,
            button("查看", self.preview_attachment, "Quiet"),
            button("清除", self.clear_attachment, "Quiet"),
        ))
        self.attachment_bar.hide()
        body.addWidget(self.attachment_bar)

        self.prompt = QPlainTextEdit()
        self.prompt.setObjectName("ChatPrompt")
        self.prompt.setMaximumHeight(74)
        self.prompt.setMinimumHeight(48)
        self.prompt.setAccessibleName("小窗提问输入")
        self.prompt.setPlaceholderText("输入追问，或直接点发送…")
        self.submit = button("发送", self.send, "Primary")
        self.submit.setMinimumWidth(70)
        self.submit.setToolTip("发送 · Ctrl+Enter")
        self.stop = button("停止", self.cancel_reply)
        composer, compose = box("ComposerCard", 8, 4)
        row = toolbar(self.prompt, self.stop, self.submit)
        row.setStretch(0, 1)
        row.setAlignment(self.stop, Qt.AlignmentFlag.AlignBottom)
        row.setAlignment(self.submit, Qt.AlignmentFlag.AlignBottom)
        compose.addLayout(row)
        body.addWidget(composer)

        self.status = label("不遮挡原题，可随时切回页面滚动或作答。", "Muted")
        body.addWidget(self.status)

        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.send)
        self.refresh()
        self.set_busy(False)

    def _after_chat_update(self):
        if self.on_updated:
            self.on_updated()

    def _is_structured_draft(self, text):
        return ("【原文材料】" in text or "【题目信息】" in text) and len(text) > 280

    def effective_prompt(self):
        typed = self.prompt.toPlainText().strip()
        if self._attached_draft:
            return f"【补充提问】{typed}\n\n{self._attached_draft}" if typed else self._attached_draft
        return typed

    def prepare(self, draft, task, *, read_records=False, allow_write=False, thread_id=None, thread_title="",
                on_reply=None, exam_name=None):
        if self.job is not None:
            self.status.setText("上一条回复仍在生成中，请稍候。")
            return False
        if self._collapsed:
            self.toggle_collapse()
        self._threads = self.store.load_threads()
        tid, self._threads = self.store.ensure_thread(thread_id or GENERAL_THREAD, thread_title, self._threads)
        self.current_thread = tid
        self.messages = list(self.store.thread_messages(tid, self._threads))
        short_title = thread_title.strip() or ("总对话" if tid == GENERAL_THREAD else tid)
        self.setWindowTitle(f"AI 伴学 · {short_title}")

        self._reply_handler = on_reply
        self._request_exam = exam_name
        self.set_active_task(task)
        self.context.setChecked(False)
        self._context_one_shot = True
        self._pending_read_records = bool(read_records and self.snapshot_provider)
        self._pending_allow_write = bool(allow_write and (self.on_words_added or self.snapshot_provider))

        if draft:
            if self._is_structured_draft(draft):
                if on_reply:
                    self.prompt.clear()
                self._attached_draft = draft.strip()
                self.attachment_label.setText(f"已附本题与原文（共 {len(self._attached_draft)} 字）")
                self.attachment_bar.show()
                self.prompt.setPlaceholderText("直接点「发送」立即解答，或输入具体追问（如：为什么选B？）")
            else:
                self._attached_draft = ""
                self.attachment_bar.hide()
                self.prompt.setPlainText(draft)
        notes = []
        if self._pending_read_records:
            notes.append("将读取本机错题与词卡汇总")
        if self._pending_allow_write:
            notes.append("可自动加入单词本")
        if notes:
            self.sources.setText("准备就绪 · " + "，".join(notes))
            self.sources.show()
        else:
            self.sources.hide()
        self.refresh()
        self.set_busy(False)
        return True

    def preview_attachment(self):
        if not self._attached_draft:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("所附题目与原文内容")
        dlg.resize(560, 420)
        lay = QVBoxLayout(dlg)
        view = reader()
        view.setPlainText(self._attached_draft)
        lay.addWidget(view, 1)
        lay.addLayout(toolbar(None, button("关闭", dlg.accept)))
        dlg.exec()

    def clear_attachment(self):
        self._reply_handler = None
        self._request_exam = None
        self._attached_draft = ""
        self.attachment_bar.hide()
        self.prompt.setPlaceholderText("输入问题，Ctrl+Enter 发送…")

    def toggle_collapse(self):
        self._collapsed = not self._collapsed
        if self._collapsed:
            self._expanded_size = (self.width(), self.height())
            self.body_widget.hide()
            self.collapse_btn.setText("展开")
            self.setMinimumHeight(52)
            self.resize(max(360, min(self.width(), 448)), 56)
        else:
            self.body_widget.show()
            self.collapse_btn.setText("收起")
            self.setMinimumHeight(340)
            self.resize(*self._expanded_size)

    def show_near_parent(self):
        parent = self.parentWidget()
        if parent is not None and not self._user_moved:
            screen = parent.screen() or QApplication.primaryScreen()
            avail = screen.availableGeometry()
            geo = parent.frameGeometry()
            w, h = self.width(), self.height()
            if avail.right() - geo.right() >= w + 14:
                x = geo.right() + 10
                y = max(avail.top() + 12, min(geo.bottom() - h, avail.bottom() - h - 12))
            elif geo.left() - avail.left() >= w + 14:
                x = geo.left() - w - 10
                y = max(avail.top() + 12, min(geo.bottom() - h, avail.bottom() - h - 12))
            else:
                x = max(avail.left() + 12, min(geo.right(), avail.right()) - w - 18)
                y = max(avail.top() + 12, min(geo.bottom(), avail.bottom()) - h - 64)
            self._placing = True
            self.move(QPoint(x, y))
            self._placing = False
        self.show()
        self.raise_()
        self.prompt.setFocus()

    def moveEvent(self, event):
        if self.isVisible() and not self._placing:
            self._user_moved = True
        super().moveEvent(event)

    def refresh(self):
        settings = read_json(self.config, {})
        model = settings.get("model")
        self.settings_btn.setText("配置模型" if not model else "模型")
        self.settings_btn.setToolTip(model or "尚未配置模型，点击填写")
        self.chat.setPlaceholderText("不遮挡原题，提问结果会保留在当前试卷对话。" if model else "请先点右上角「配置模型」。")
        self._rebuild_turns()

    def clear(self):
        has_ephem = bool(self._ephemeral_turns.get(self.current_thread))
        if (self.messages or has_ephem) and choose(self, "清空当前试卷的 AI 对话记录？"):
            self._ephemeral_turns.pop(self.current_thread, None)
            self.messages.clear()
            try:
                self._threads = self.store.save_messages(self.current_thread, self.messages, self._threads)
            except OSError:
                self.status.setText("清空失败。")
                return
            self.sources.hide()
            self.refresh()
            self._after_chat_update()
            self.set_busy(False)

    def send(self):
        if self.job is not None:
            return
        user_text = self.effective_prompt()
        if not 0 < len(user_text) <= 24000:
            self.status.setText("请输入 1 至 24000 个字。")
            return
        snapshot = None
        if self._pending_read_records and self.snapshot_provider:
            try:
                snapshot = self.snapshot_provider()
            except (OSError, RuntimeError, ValueError):
                snapshot = None
        allow_write = self._pending_allow_write

        reply_handler = self._reply_handler if self.task_key() == "composition" else None
        request_exam = self._request_exam

        def cleared():
            self._reply_handler = None
            self._request_exam = None
            self._attached_draft = ""
            self.attachment_bar.hide()
            self.prompt.setPlaceholderText("继续追问，Ctrl+Enter 发送…")
            self._pending_read_records = False
            self._pending_allow_write = False

        self._run_send(user_text, snapshot=snapshot, allow_write=allow_write, on_complete=cleared,
                       on_reply=reply_handler, exam_name=request_exam)

    def set_busy(self, busy):
        for control in (self.submit, self.settings_btn):
            control.setEnabled(not busy)
        self.reset.setEnabled((bool(self.messages) or bool(self._ephemeral_turns.get(self.current_thread))) and not busy)
        self.stop.setVisible(busy)
        self.stop.setEnabled(busy)
        self.copy_reply.setEnabled(bool(self.last_reply) and not busy)
        self.prompt.setReadOnly(busy)
        if not busy:
            self.job = None

    def closeEvent(self, event):
        if not self._shutting_down:
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)

    def shutdown(self, *_):
        self._shutting_down = True
        if self.job:
            self.job.stop.set()
        self.close()
