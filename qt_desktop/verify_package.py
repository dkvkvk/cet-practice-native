"""Lightweight installed-program check. It uses a disposable profile and no network."""
from pathlib import Path
import os
import tempfile
import time


def verify_ai_transport():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json
    import threading
    from assistant_client import ask_model

    class Endpoint(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            model = body.get("model", "test-model")
            last = body["messages"][-1]
            if body.get("tools") and last.get("role") != "tool":
                tools = {tool["function"]["name"] for tool in body["tools"]}
                assert "get_word_stats" in tools
                if body.get("stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    chunks = [
                        {"id": "c1", "object": "chat.completion.chunk", "created": 1700000000, "model": model,
                         "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [
                             {"index": 0, "id": "ready", "type": "function",
                              "function": {"name": "get_word_stats", "arguments": "{}"}}
                         ]}, "finish_reason": None}]},
                        {"id": "c1", "object": "chat.completion.chunk", "created": 1700000000, "model": model,
                         "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                    ]
                    for item in chunks:
                        self.wfile.write(b"data: " + json.dumps(item).encode() + b"\r\n\r\n")
                    self.wfile.write(b"data: [DONE]\r\n\r\n")
                    self.wfile.flush()
                    return
                message = {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "ready", "type": "function", "function": {"name": "get_word_stats", "arguments": "{}"}}
                ]}
                data = json.dumps({"id": "c1", "object": "chat.completion", "created": 1700000000, "model": model,
                                   "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if last.get("role") == "tool":
                assert last["tool_call_id"] == "ready"
                assert json.loads(last["content"])["当前到期"] == 3
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk in (
                {"id": "c2", "object": "chat.completion.chunk", "created": 1700000000, "model": model,
                 "choices": [{"index": 0, "delta": {"role": "assistant", "content": "AI ready"}, "finish_reason": None}]},
                {"id": "c2", "object": "chat.completion.chunk", "created": 1700000000, "model": model,
                 "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            ):
                self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\r\n\r\n")
            self.wfile.write(b"data: [DONE]\r\n\r\n")
            self.wfile.flush()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    chunks = []
    try:
        base = f"http://127.0.0.1:{server.server_port}/v1"
        messages = [{"role": "user", "content": "Test chat"}]
        for task, tools in (("general", None), ("coach", {"word_stats": {"词卡总数": 10, "当前到期": 3}})):
            chunks.clear()
            result = ask_model(base, "test-model", "", messages, threading.Event(), task=task,
                               study_tools=tools, emit=chunks.append)
            assert result == "AI ready" and chunks == ["AI ready"]
    finally:
        server.shutdown()
        server.server_close()


def verify(application, output):
    from desktop_main import Window
    from runtime import ASSETS, write_json
    from vocab_dicts import CHAPTER_SIZE, catalog
    from PySide6.QtCore import QEvent, QPoint, QRect, Qt
    from PySide6.QtGui import QFontDatabase, QKeyEvent, QRawFont

    output = Path(output)
    application.setQuitOnLastWindowClosed(False)
    ui_font = QRawFont.fromFont(application.font())
    assert ui_font.isValid() and ui_font.supportsCharacter(ord("研")), application.font().family()
    loaded_fonts = set(QFontDatabase.families())
    for expected_font in (
        "CET Study Sans",
        "CET Study Serif",
        "CET Study Kai",
        "IBM Plex Sans",
        "IBM Plex Mono",
        "Newsreader",
        "Inter",
        "Literata",
        "Lora",
        "Source Serif 4",
        "JetBrains Mono",
    ):
        assert expected_font in loaded_fonts, f"Missing bundled font: {expected_font} (loaded={sorted(loaded_fonts)})"
    output.mkdir(parents=True, exist_ok=True)
    verify_ai_transport()
    with tempfile.TemporaryDirectory(prefix="cet-installed-check-") as temporary:
        window = Window(Path(temporary))
        window.resize(1280, 808)
        window.show()
        application.processEvents()
        def visible_inside(control):
            return control.isVisible() and window.rect().contains(QRect(control.mapTo(window, QPoint()), control.size()))
        assert not window.content.bank_ready() and window.api.client is None
        assert len(window.book.items) >= 60 and window.papers.download.isEnabled()
        assert window.current == "today" and window.today.priority == 0 and visible_inside(window.today.primary)
        for key, exam in ((Qt.Key.Key_Up, "cet4"), (Qt.Key.Key_Down, "cet6")):
            application.sendEvent(window.selector, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
            assert window.selector.currentData() == window.exam == exam
        assert 20 * 1024**2 <= window.content.bank_download_bytes() <= 26 * 1024**2
        assert all(item["id"] > 0 for item in window.content.manifest["archives"].values())
        assert all(window.content.upstream[group].keys() == window.content.manifest[group].keys()
                   for group in ("bank", "audio"))
        assert not any(path.suffix.lower() in {".db", ".mp3", ".m4a"} for path in ASSETS.rglob("*"))
        assert window.grab().save(str(output / "installed-home.png"))
        window.go("words")
        application.processEvents()
        assert window.words.reveal.isEnabled() and visible_inside(window.words.reveal)
        assert window.grab().save(str(output / "installed-vocabulary.png"))
        window.words.show_meaning()
        assert window.words.known.isEnabled()
        assert len(catalog()) >= 12
        window.words.study_mode.setCurrentIndex(window.words.study_mode.findData("spelling"))
        application.processEvents()
        assert len(window.words.round.cards) == CHAPTER_SIZE and visible_inside(window.words.workout.input)
        window.words.toggle_dictation()
        assert window.words.practice_mode == "dictation" and visible_inside(window.words.mask)
        assert window.grab().save(str(output / "installed-vocabulary-spelling.png"))
        window.resize(1000, 650)
        window.show_assistant("我今天只有十分钟，怎样安排？", task="coach")
        application.processEvents()
        panel = window.assistant
        assert panel.task_key() == "coach" and panel.current_thread == "general" and not panel.use_records.isChecked()
        assert (visible_inside(panel.submit) and visible_inside(panel.preview_records)
                and visible_inside(panel.quick_actions) and visible_inside(panel.general_btn)
                and visible_inside(panel.thread_selector) and visible_inside(panel.drawer_toggle))
        assert len([a for a in panel.quick_menu.actions() if not a.isSeparator()]) >= 6
        assert window.grab().save(str(output / "installed-assistant.png"))
        window.close()
        application.processEvents()
    fixture = os.environ.get("CET_QT_VERIFY_PROFILE")
    if fixture:
        from practice import Audio
        native = Window(Path(fixture))
        native.show()
        native.go("papers")
        def wait_for(ready, wait_seconds=20):
            deadline = time.monotonic() + wait_seconds
            while time.monotonic() < deadline:
                application.processEvents()
                if ready():
                    return
                time.sleep(.04)
            raise AssertionError("Packaged runtime or Qt audio was not ready")
        try:
            wait_for(lambda: native.api.client is not None and len(native.papers.source) == 76)
            native.go("listening")
            application.processEvents()
            assert native.papers.visible_rows and native.papers.row_actions[0].isEnabled()
            assert native.papers.table.isColumnHidden(5)
            assert native.grab().save(str(output / "installed-listening-library.png"))
            row = next(row for row in native.papers.source if native.content.audio_path(row.get("audio_path")))
            player = Audio(native.content)
            try:
                player.output.setMuted(True)
                player.select(row["paper_key"], row["audio_path"])
                assert player.toggle.text() == "播放"
                player.play()
                wait_for(lambda: player.player.duration() > 0 and player.passages.count() > 1)
            finally:
                player.close_media()
        finally:
            native.close()
            application.processEvents()
    write_json(output / "installed-check.json", {"native": "PySide6 Qt Widgets", "offline_words": True,
        "exam_bank_inside_installer": False, "audio_inside_installer": False, "minimal_workspace": True,
        "installed_backend_and_player": bool(fixture), "chinese_font": application.font().family(),
        "font_scheme": "3 Presets (Oxford / Modern / Notebook) + Custom Fonts",
        "installed_ai_stream": True, "installed_study_agent": True, "installed_choice_keyboard": True,
        "installed_study_workspace": True, "compact_assistant_page": True})
    return 0
