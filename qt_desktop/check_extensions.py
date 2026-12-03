"""Exercise imported exams, model chat, encrypted LAN exchange and the updater."""
import base64
from dataclasses import replace
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import wave
from zipfile import ZipFile

import httpx
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from assistant import ModelSettings, protect
from check_flows import until
from cloud_sync import (apply_remote_payload, build_sync_payload, pull_remote, push_remote, verify_token)
from desktop_main import Window, create_application
from esq import ESQPackage
from lan import FORMAT, Pairing, Share, current_snapshot, exchange, merge_snapshot
from markdown_view import render_chat_document, render_markdown_html
from practice import Practice, QuestionDetail, question_listening_references
from prompts import build_question_prompt, build_system_prompt, clean_material_excerpt
from runtime import read_json, write_json
from tools_dialogs import CloudSyncDialog, LanDialog, UpdateDialog
from ui import theme_colors
from updater import API_URL, LATEST_URL, RELEASES, VERSION, check_update, fetch_installer, release_update


def wav_data():
    stream = BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\0" * 48000)
    return stream.getvalue()


def fixture(path, image_data, schema, with_audio):
    paper = "cet-demo." + schema
    media = {"sample.png": ("image/png", image_data)}
    blocks = [{"type": "paragraph", "text": "Students practice their listening and reading after class."},
              {"type": "image", "assetId": "sample.png", "alt": "A diagram"}]
    if with_audio:
        media["sample.wav"] = ("audio/wav", wav_data())
        blocks.append({"type": "audio", "assetId": "sample.wav", "transcript": "They practice after class."})
    unit = {"unitKey": paper + ".unit1", "type": "listening" if with_audio else "reading", "title": "Study group",
            "passage": {"blocks": blocks}, "questions": [
                {"questionKey": paper + ".question1", "number": 1, "type": "single_choice",
                 "stem": "When do the students practice?",
                 "options": [{"key": "A", "content": "Before class."}, {"key": "B", "content": "After class."}]},
            ]}
    with ZipFile(path, "w") as archive:
        records = {
            "manifest.json": {"format": "esq", "schemaVersion": schema, "title": "Study group", "packageId": paper,
                "contentVersion": "1.0.0", "papers": [{"paperKey": paper, "year": 2026, "path": "papers/2026.json",
                                                        "answerPath": "answers/2026.json"}]},
            "papers/2026.json": {"paperKey": paper, "year": 2026, "title": "Practice " + schema,
                                "examType": "cet4" if with_audio else "kaoyan", "units": [unit]},
            "answers/2026.json": {"paperKey": paper, "answers": {paper + ".question1":
                {"correctOption": "B", "explanation": "The text says they practice after class."}}},
            "assets/index.json": {"assets": [{"assetId": name, "path": "assets/" + name, "size": len(value),
                "sha256": hashlib.sha256(value).hexdigest(), "mediaType": media_type}
                for name, (media_type, value) in media.items()]},
        }
        for filename, value in records.items():
            archive.writestr(filename, json.dumps(value))
        for name, (_, value) in media.items():
            archive.writestr("assets/" + name, value)


def verify_esq(window, app, temporary, report):
    start = threading.Event()
    path = temporary / "art.png"
    image = QImage(24, 24, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    assert image.save(str(path))
    assert not window.content.bank_ready()
    for schema, audio in (("1.0", False), ("1.1", True)):
        package_file = temporary / f"study-{schema}.esq"
        fixture(package_file, path.read_bytes(), schema, audio)
        package = ESQPackage.read(package_file)
        assert package.question_count == 1
        assert window.api.import_esq(package, start) == (1, 0)
        assert window.api.import_esq(package, start) == (0, 1)
    window.finish_esq((2, 0))
    assert window.exam == "esq" and len(window.papers.rows) == 2
    assert not window.api.public_ready and not window.content.bank_ready()
    assert not window.api.request("papers", params={"exam": "cet4"})["papers"]
    row = next(row for row in window.papers.rows if row["audio_path"])
    sid = window.api.request("sessions", "POST", params={"paper_key": row["paper_key"]})["session_id"]
    practice = Practice(window, sid)
    practice.show()
    app.processEvents()
    assert practice.ask.isVisible() and practice.ask.isEnabled() and practice.ask.text() == "AI 预读选项"
    assert not practice.ask_more.isVisible()
    practice._populate_ai_menu()
    assert not practice.ask_menu.actions()
    with patch.object(window, "show_assistant") as assistant:
        practice.ask.click()
        practice.ask_assistant_mode("options")
        assistant.assert_called_once()
        prompt = assistant.call_args.args[0]
        assert assistant.call_args.kwargs["task"] == "listening_preview"
        assert "Before class." in prompt and "After class." in prompt
        assert "They practice after class." not in prompt and "【参考答案】" not in prompt
        assert "【原文材料】" not in prompt and "【本篇听力原文】" not in prompt
    assert practice.image_key() and window.content.esq_asset(practice.image_key()).is_file()
    assert "They practice after class." not in practice.material.toPlainText()
    practice.audio.output.setMuted(True)
    practice.audio.play()
    until(app, lambda: practice.audio.player.duration() > 0)
    practice.group.buttons()[1].click()
    practice.submit_now()
    assert practice.session["result"]["correct"] == 1
    assert "They practice after class." in practice.material.toPlainText()
    assert practice.ask.text() == "AI 听力复盘" and practice.ask_more.isVisible()
    practice._populate_ai_menu()
    menu_labels = [a.text() for a in practice.ask_menu.actions() if not a.isSeparator()]
    assert any("高频词" in title for title in menu_labels) and any("错题" in title for title in menu_labels)
    assert all("解题思路" not in title for title in menu_labels)
    practice.translation.setChecked(False)
    assert "They practice after class." not in practice.material.toPlainText()
    with patch.object(window, "show_assistant") as assistant:
        practice.ask.click()
        prompt = assistant.call_args.args[0]
        assert assistant.call_args.kwargs["task"] == "listening_review"
        assert "【本篇听力原文】\nThey practice after class." in prompt
        assert "【本题解析】\nThe text says they practice after class." in prompt and "【参考答案】\nB" in prompt
        item = window.api.request(f"questions/{practice.current['uid']}", params={"session": sid})
        detail = QuestionDetail(practice, window.api, item, assistant=assistant)
        assert detail.help_button.text() == "AI 听力复盘"
        detail.help_button.click()
        assert "【本篇听力原文】\nThey practice after class." in assistant.call_args.args[0]
        detail.close()
    with patch.object(practice, "listening_references", return_value=("", "")):
        practice.render_question()
        assert practice.ask.text() == "AI 解读选项" and not practice.ask_more.isVisible()
    practice.render_question()
    practice.translation.setChecked(True)
    assert practice.grab().save(str(report / "esq-practice.png"))
    practice.close()
    QTest.qWait(300)
    return sid


def verify_listening_prompt_scope():
    question = {"group_key": "g7", "q_no": 25, "analysis_text": "The explanation for question 25."}
    materials = {"main": {"content": {"groups": [
        {"key": "g1", "from": 1, "to": 2, "lines": [{"en": "A different recording. " * 700}]},
        {"key": "g7", "from": 22, "to": 25, "lines": [{"speaker": "W", "en": "This is the final recording."}]},
    ]}}}
    transcript, analysis = question_listening_references(question, materials)
    assert "This is the final recording." in transcript and "different recording" not in transcript
    assert question_listening_references({**question, "q_no": 26}, materials) == ("", analysis)
    assert question_listening_references(question, {"g1": {"content": {"transcript": "Other recording."}}}) == ("", analysis)
    preview = build_question_prompt(mode="listening_review", options=[("B", "One option")], material=transcript,
                                    reference_analysis=analysis, reference_answer="B", reviewing=False)
    assert "One option" in preview and transcript not in preview and analysis not in preview and "【参考答案】" not in preview
    review = build_question_prompt(mode="listening_review", reference_analysis=analysis, reviewing=True)
    assert "【本题解析】" in review and "【本篇听力原文】" not in review


class ModelServer(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.path == "/v1/chat/completions"
        assert body["model"] == "fixture-english"
        expected_key = "test-model-key" if sys.platform == "win32" else "no-key"
        assert self.headers["Authorization"] == f"Bearer {expected_key}"
        last = body["messages"][-1]
        prompt = last.get("content", "")
        system_text = " ".join(
            m.get("content") or "" for m in body.get("messages", []) if m.get("role") in ("system", "developer")
        )
        if "按优先级" in system_text or "add_word_to_book" in {
            t["function"]["name"] for t in body.get("tools", [])
        }:
            if prompt not in ("Explain the sentence.", "Please recheck."):
                self.coach(body)
                return
        if prompt == "你好":
            assert not body.get("stream")
            self.send_json("OK")
            return
        if prompt == "Please recheck." and not body.get("stream"):
            self.send_json("The request completed without streaming.")
            return
        expected_len = 2 if prompt == "Explain the sentence." else 4
        assert body.get("stream") is True and len(body["messages"]) == expected_len
        assert "两到三条" in body["messages"][0]["content"]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            self.event({"delta": {"role": "assistant", "reasoning_content": "internal text"}})
            if prompt == "Explain the sentence.":
                self.event({"delta": {"content": "The sentence "}})
                self.server.continue_reply.wait(12)
                self.event({"delta": {"content": "describes a time."}, "finish_reason": None})
                self.event({"delta": {}, "finish_reason": "stop"})
            else:
                assert prompt == "Please recheck."
                self.event({"delta": {"content": "Partial reply"}})
                self.server.end_cancellation.wait(12)
                self.event({"delta": {}, "finish_reason": "stop"})
            self.wfile.write(b"data: [DONE]\r\n\r\n")
            self.wfile.flush()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass

    def event(self, choice):
        payload = {
            "id": "chatcmpl-test",
            "object": "chat.completion.chunk",
            "created": 1700000000,
            "model": "fixture-english",
            "choices": [{"index": 0, **choice}],
        }
        self.wfile.write(b"data: " + json.dumps(payload).encode("utf-8") + b"\r\n\r\n")
        self.wfile.flush()

    def send_json(self, message, finish="stop"):
        reply = {"role": "assistant", "content": message} if isinstance(message, str) else {"role": "assistant", **message}
        response = json.dumps({
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 1700000000,
            "model": "fixture-english",
            "choices": [{"index": 0, "message": reply, "finish_reason": finish}],
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def send_sse_text(self, text):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.event({"delta": {"role": "assistant", "content": text}, "finish_reason": None})
        self.event({"delta": {}, "finish_reason": "stop"})
        self.wfile.write(b"data: [DONE]\r\n\r\n")
        self.wfile.flush()

    def send_tool_call(self, name, args, stream):
        if stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.event({
                "delta": {"role": "assistant", "tool_calls": [
                    {"index": 0, "id": "call_review", "type": "function",
                     "function": {"name": name, "arguments": json.dumps(args)}}
                ]},
                "finish_reason": None,
            })
            self.event({"delta": {}, "finish_reason": "tool_calls"})
            self.wfile.write(b"data: [DONE]\r\n\r\n")
            self.wfile.flush()
        else:
            self.send_json({"content": None, "tool_calls": [
                {"id": "call_review", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(args)}}
            ]}, finish="tool_calls")

    def coach(self, body):
        messages = body["messages"]
        last = messages[-1]
        prompt = last.get("content", "")
        stream = bool(body.get("stream"))
        if prompt == "只给通用复习建议。":
            assert "tools" not in body and len(messages) == 2
            self.send_json("可以先做两道阅读，再复习词卡。")
        elif last.get("role") == "tool":
            assert last["tool_call_id"] == "call_review"
            payload = json.loads(prompt)
            if payload.get("status") == "added":
                assert payload["term"] == "persevere"
                self.send_sse_text("已将 persevere 加入你的单词本。")
            else:
                assert payload["天数"] == 7 and payload["交卷次数"] == 1
                self.send_sse_text("你近 7 天交卷 1 次。今天先做一组听力，再记录易错点。")
        elif "tools" in body:
            tool_names = {tool["function"]["name"] for tool in body["tools"]}
            if prompt == "兼容不支持工具的服务。":
                self.send_error(400)
                return
            if prompt == "帮我把 persevere 加入单词本":
                assert "add_word_to_book" in tool_names
                self.send_tool_call("add_word_to_book", {"term": "persevere", "meaning": "坚持不懈"}, stream)
                return
            assert {"get_word_stats", "get_study_stats"}.issubset(tool_names)
            if prompt == "测试未授权工具。":
                self.send_tool_call("read_file", {}, stream)
            else:
                self.send_tool_call("get_study_stats", {"days": 7}, stream)
        else:
            assert "兼容不支持工具的服务。" in prompt
            assert "词卡总数" in prompt and "交卷次数" in prompt
            self.send_json("已结合本机汇总安排复习。")


def verify_assistant(window, app, report):
    server = ThreadingHTTPServer(("127.0.0.1", 0), ModelServer)
    server.continue_reply = threading.Event()
    server.end_cancellation = threading.Event()
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        dialog = window.assistant_panel()
        key = ""
        if sys.platform == "win32":
            key = protect("test-model-key")
            assert "test-model-key" not in key and protect(key, decrypt=True) == "test-model-key"
        else:
            # A loopback model needs no key. The non-Windows credential path must still reject saving one.
            try:
                protect("test-model-key")
            except OSError:
                pass
            else:
                raise AssertionError("Windows credential storage unexpectedly accepted a key")
        write_json(dialog.config, {"base": f"http://127.0.0.1:{server.server_port}/v1", "model": "fixture-english",
                                  "protected_key": key})
        dialog.refresh()
        window.show_assistant("Explain the sentence.", task="hint")
        assert window.current == "assistant" and dialog.isVisible()
        assert dialog.task_key() == "hint" and not dialog.context.isChecked()
        dialog.send()
        until(app, lambda: "The sentence " in dialog.chat.toPlainText())
        assert dialog.job is not None and dialog.stop.isEnabled()
        assert "internal text" not in dialog.chat.toPlainText()
        running = dialog.job
        window.go("words")
        assert not dialog.isVisible()
        window.navigation["assistant"].click()
        assert dialog.job is running and dialog.isVisible()
        server.continue_reply.set()
        until(app, lambda: dialog.job is None)
        assert read_json(dialog.history, [])[-1]["content"] == "The sentence describes a time."

        dialog.prompt.setPlainText("Please recheck.")
        dialog.send()
        until(app, lambda: "Partial reply" in dialog.chat.toPlainText())
        before = time.monotonic()
        dialog.cancel_reply()
        until(app, lambda: dialog.job is None, 2.0)
        assert time.monotonic() - before < 2.0 and "已停止" in dialog.status.text()
        assert dialog.prompt.toPlainText() == "Please recheck."
        assert len(read_json(dialog.history, [])) == 2
        server.end_cancellation.set()
        config = read_json(dialog.config, {})
        write_json(dialog.config, {**config, "stream": False})
        dialog.send()
        until(app, lambda: dialog.job is None)
        assert read_json(dialog.history, [])[-1]["content"] == "The request completed without streaming."
        assert dialog.copy_reply.isEnabled()
        app.processEvents()
        assert window.grab().save(str(report / "assistant.png"))
        window.show_assistant("只给通用复习建议。", task="coach")
        coach = window.assistant
        assert coach is dialog and coach.task_key() == "coach"
        assert not coach.use_records.isChecked() and not coach.preview_records.isEnabled()
        coach.send()
        until(app, lambda: coach.job is None)
        assert "先做两道阅读" in coach.chat.toPlainText() and not coach.sources.isVisible()
        coach.use_records.setChecked(True)
        assert coach.preview_records.isEnabled() and coach.snapshot["review_stats"]["天数"] == 7
        write_json(coach.config, {**config, "stream": True})
        coach.prompt.setPlainText("我今天只有十分钟，可以怎么安排？")
        coach.send()
        until(app, lambda: coach.job is None)
        diag = lambda: f"status={coach.status.text()!r}, sources={coach.sources.text()!r}, chat={coach.chat.toPlainText()!r}"
        assert "近 7 天交卷 1 次" in coach.chat.toPlainText(), diag()
        assert "近期作答" in coach.sources.text() and "词卡进度" not in coach.sources.text(), diag()
        assert window.grab().save(str(report / "assistant-coach.png"))
        window.set_theme(True, save=False)
        app.processEvents()
        assert window.grab().save(str(report / "assistant-coach-dark.png"))
        window.set_theme(False, save=False)
        coach.prompt.setPlainText("测试未授权工具。")
        coach.send()
        until(app, lambda: coach.job is None)
        assert "无法读取" in coach.status.text() and not coach.sources.isVisible(), diag()
        coach.use_records.setChecked(False)
        coach.allow_write.setChecked(True)
        coach.prompt.setPlainText("帮我把 persevere 加入单词本")
        coach.send()
        until(app, lambda: coach.job is None)
        assert "persevere" in window.book.items and "加入单词本" in coach.sources.text(), diag()
        coach.allow_write.setChecked(False)
        coach.use_records.setChecked(True)
        coach.prompt.setPlainText("兼容不支持工具的服务。")
        write_json(coach.config, {**config, "stream": False})
        coach.send()
        until(app, lambda: coach.job is None)
        assert "已结合本机汇总" in coach.chat.toPlainText() and "词卡进度" in coach.sources.text(), diag()
        assert coach.quick_actions.isVisible() and len([a for a in coach.quick_menu.actions() if not a.isSeparator()]) >= 4
        window.apply_appearance(dark=False, preset="modern", fonts={"reading": "literata_noto"}, save=False)
        window.go("today")
        app.processEvents()
        assert window.grab().save(str(report / "theme-modern.png"))
        window.apply_appearance(dark=False, preset="notebook", fonts={}, save=False)
        window.go("words")
        app.processEvents()
        assert window.grab().save(str(report / "theme-notebook.png"))
        window.apply_appearance(dark=False, preset="oxford", fonts={}, save=False)
        window.go("assistant")
        app.processEvents()
        diagnosis_action = next(a for a in coach.quick_menu.actions() if "错题归因诊断" in a.text())
        diagnosis_action.trigger()
        assert coach.task_key() == "diagnosis" and coach.use_records.isChecked() and "待复盘错题" in coach.prompt.toPlainText()
        coach.prompt.clear()
        coach.use_records.setChecked(False)
        ordered_html = render_markdown_html("1. 第一点\n\n2. 第二点\n\n3. 第三点", theme_colors(False))
        assert all(marker in ordered_html for marker in ("1.", "2.", "3.")), ordered_html
        hint_sys = build_system_prompt("hint", exam_name="大学英语六级")
        assert "两到三条" in hint_sys and "严禁" in hint_sys and "六级" in hint_sys
        assert "按优先级" in build_system_prompt("coach", has_read=True)
        assert "add_word_to_book" in build_system_prompt("keywords", allow_write=True)
        cleaned_mat = clean_material_excerpt("Paragraph body.\n\nQuestions 51 to 55 are based on the following passage.\n")
        assert cleaned_mat == "Paragraph body.", repr(cleaned_mat)
        sample_prompt = build_question_prompt(
            mode="hint",
            exam_name="大学英语六级",
            paper_name="2026 年 6 月 · 第 1 套",
            section_name="仔细阅读",
            q_no="52",
            stem="What does the author say?",
            options=[("A", "One"), ("B", "Two")],
            material="Long passage " * 50,
        )
        assert all(tag in sample_prompt for tag in ("【提问目标】", "【题目信息】", "【原文材料】"))
        bubble_html = render_chat_document([{"role": "user", "title": "我", "content": sample_prompt}], theme_colors(False))
        assert "已附完整原文" in bubble_html
        window.show_assistant(
            "这道题怎么定位？",
            task="hint",
            thread_id="2026-06-1",
            thread_title="六级 · 2026 年 6 月 · 第 1 套",
        )
        assert dialog.current_thread == "2026-06-1" and dialog.threads_path.is_file()
        assert "The sentence describes a time." not in dialog.chat.toPlainText()
        dialog.toggle_drawer()
        assert dialog.thread_drawer.isVisible()
        dialog.thread_search.setText("2026-06")
        assert any(
            dialog.thread_list.item(i).data(Qt.ItemDataRole.UserRole) == "2026-06-1"
            for i in range(dialog.thread_list.count())
        )
        dialog.prompt.clear()
        dialog.general_btn.click()
        assert dialog.current_thread == "general" and "The sentence describes a time." in dialog.chat.toPlainText()
        dialog.thread_search.clear()
        dialog.toggle_drawer()
        assert not dialog.thread_drawer.isVisible()
        window.go("review")
        owner = QDialog(window)
        owner.resize(840, 620)
        owner.show()
        popup = window.show_assistant("请解释这道题。", owner, "options")
        app.processEvents()
        assert popup is not None and not popup.isModal() and popup.isVisible()
        assert popup.task_key() == "options" and popup.effective_prompt() == "请解释这道题。"
        assert window.current == "review" and dialog.parentWidget() is window.assistant_page
        owner.accept()
        app.processEvents()
        settings = ModelSettings(dialog.config, window)
        settings.show()
        settings.probe()
        until(app, lambda: settings.probe_job is None)
        assert "连接正常" in settings.probe_status.text() and not settings.streaming.isChecked()
        settings.base.setText("http://localhost:11434/v1")
        settings.save()
        assert not read_json(dialog.config, {})["protected_key"]
    finally:
        server.continue_reply.set()
        server.end_cancellation.set()
        server.shutdown()
        server.server_close()


def verify_lan(window, sid, report):
    original = current_snapshot(window)
    remote = {"format": FORMAT, "study": current_snapshot(window)["study"],
              "vocabulary": [{"term": "evening practice", "meaning": "晚上练习", "stage": 2, "due": 0, "updated_at": time.time()}]}
    entry = next(s for s in remote["study"]["sessions"] if s["id"] == sid)
    entry["shuffle_choices"] = 1
    entry["state_revision"] += 1
    host = Share("127.0.0.1", original)
    try:
        code = Pairing.read(host.pairing.code())
        try:
            exchange(replace(code, fingerprint="0" * 64), remote)
        except RuntimeError as error:
            assert "证书" in str(error)
        else:
            raise AssertionError("A mismatched peer certificate was accepted")
        returned = exchange(code, remote)
        assert returned == original
        for _ in range(50):
            received = host.received()
            if received:
                break
            time.sleep(.02)
        assert received and received["vocabulary"] == remote["vocabulary"]
        dialog = LanDialog(window)
        dialog.show()
        dialog.received(received)
        assert dialog.apply.isEnabled()
        dialog.apply_records()
        assert "1 次练习" in dialog.status.text()
        assert window.book.items["evening practice"]["stage"] == 2
        assert window.api.request(f"sessions/{sid}")["session"]["shuffle_choices"]
        assert merge_snapshot(window, received) == (0, 0)
        assert dialog.grab().save(str(report / "lan.png"))
        dialog.close()
    finally:
        host.close()
        host.thread.join(1)


def verify_updater(window, app, report):
    major, minor, patch_number = VERSION.split(".")
    newer = f"{major}.{minor}.{int(patch_number) + 1}"
    filename = f"CET-Practice-Setup-{newer}-win-x64.exe"
    payload = b"MZFake updater test file, never executed"
    url = f"{RELEASES}/download/v{newer}/{filename}"
    metadata = {"tag_name": f"v{newer}", "assets": [{"name": filename, "size": len(payload), "state": "uploaded",
        "digest": "sha256:" + hashlib.sha256(payload).hexdigest(), "browser_download_url": url}]}
    assert release_update(metadata, current=newer) is None

    def response(request):
        if str(request.url) == API_URL:
            return httpx.Response(200, json=metadata)
        if str(request.url) == url:
            return httpx.Response(302, headers={"Location": "https://release-assets.githubusercontent.com/demo"})
        return httpx.Response(200, content=payload)

    transport = httpx.MockTransport(response)
    dialog = UpdateDialog(window)
    with patch("tools_dialogs.check_update", lambda stop: check_update(stop, transport)), patch(
            "tools_dialogs.fetch_installer", lambda entry, dest, progress, stop: fetch_installer(entry, dest, progress, stop, transport)):
        dialog.show()
        dialog.lookup()
        until(app, lambda: dialog.job is None)
        assert dialog.download.isEnabled() and dialog.update.version == newer
        dialog.fetch()
        until(app, lambda: dialog.job is None)
        assert dialog.install.isEnabled() and dialog.path.read_bytes() == payload
        assert dialog.grab().save(str(report / "updater.png"))
    with tempfile.TemporaryDirectory() as rejected:
        try:
            fetch_installer(replace(dialog.update, digest="0" * 64), Path(rejected), lambda _: None, threading.Event(), transport)
        except RuntimeError as error:
            assert "SHA-256" in str(error) and not list(Path(rejected).iterdir())
        else:
            raise AssertionError("Updater accepted an invalid checksum")
    dialog.close()

    verify_update_fallback(release_update(metadata), payload)


def verify_update_fallback(expected, payload):
    manifest_url = f"{RELEASES}/download/v{expected.version}/SHA256SUMS.txt"
    checksum = f"{expected.digest}  {expected.filename}\r\n".encode("ascii")
    latest = f"{RELEASES}/tag/v{expected.version}"
    cdn = "https://release-assets.githubusercontent.com/demo"
    calls = []

    def transport(status=403, tag=latest, manifest=checksum, length=str(len(payload))):
        def respond(request):
            url = str(request.url)
            calls.append((request.method, url))
            if url == API_URL:
                if status is None:
                    raise httpx.ConnectError("API unavailable", request=request)
                return httpx.Response(status)
            if url == LATEST_URL:
                return httpx.Response(302, headers={"Location": tag})
            if url == manifest_url:
                return httpx.Response(200, content=manifest)
            if url == expected.url:
                return httpx.Response(302, headers={"Location": cdn})
            if url == cdn and request.method == "HEAD":
                return httpx.Response(200, headers={"Content-Length": length})
            if url == cdn:
                return httpx.Response(200, content=payload)
            raise AssertionError(f"Unexpected update URL: {url}")
        return httpx.MockTransport(respond)

    for status in (403, 429, None):
        calls.clear()
        assert check_update(threading.Event(), transport(status)) == expected
        assert calls == [("GET", API_URL), ("GET", LATEST_URL), ("GET", manifest_url),
                         ("HEAD", expected.url), ("HEAD", cdn)]

    calls.clear()
    assert check_update(threading.Event(), transport(), current=expected.version) is None
    assert calls == [("GET", API_URL), ("GET", LATEST_URL)]

    for mocked, message in ((transport(tag="https://example.com/releases/tag/v999.0.0"), "正式版"),
                            (transport(manifest=b"missing checksum"), "SHA-256"),
                            (transport(length="0"), "大小")):
        try:
            check_update(threading.Event(), mocked)
        except RuntimeError as error:
            assert message in str(error)
        else:
            raise AssertionError("Updater accepted invalid fallback metadata")

    with tempfile.TemporaryDirectory() as folder:
        update = check_update(threading.Event(), transport())
        path = fetch_installer(update, Path(folder), lambda _: None, threading.Event(), transport())
        assert path.read_bytes() == payload


def verify_cloud_sync(window, report):
    class GitHubMockHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, code, data):
            body = json.dumps(data).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Authorization") != "Bearer ghp_test_token":
                return self._json(401, {"message": "Bad credentials"})
            if self.path == "/user":
                return self._json(200, {"login": "alice", "name": "Alice", "html_url": "https://github.com/alice"})
            if self.path.startswith("/gists?"):
                return self._json(200, list(self.server.gists.values()))
            if self.path.startswith("/gists/"):
                gid = self.path.split("/gists/")[1].split("?")[0]
                if gid in self.server.gists:
                    return self._json(200, self.server.gists[gid])
                return self._json(404, {"message": "Not Found"})
            if self.path.startswith("/repos/alice/study-sync/contents/verba-folio-sync.json"):
                if not self.server.repo_file:
                    return self._json(404, {"message": "Not Found"})
                return self._json(200, self.server.repo_file)
            return self._json(404, {"message": "Unknown route"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if self.path == "/gists":
                gid = "gist-abc-123"
                entry = {"id": gid, "html_url": f"https://gist.github.com/{gid}", "description": body.get("description", ""), "files": body["files"]}
                self.server.gists[gid] = entry
                return self._json(201, entry)
            return self._json(404, {"message": "Unknown route"})

        def do_PATCH(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            gid = self.path.split("/gists/")[1]
            self.server.gists[gid]["files"].update(body["files"])
            return self._json(200, self.server.gists[gid])

        def do_PUT(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            sha = hashlib.sha1(body["content"].encode("ascii")).hexdigest()
            self.server.repo_file = {
                "sha": sha,
                "content": body["content"],
                "html_url": "https://github.com/alice/study-sync/blob/main/verba-folio-sync.json",
            }
            return self._json(201, {"content": {"sha": sha, "html_url": self.server.repo_file["html_url"]}})

    class MockServer(ThreadingHTTPServer):
        gists = {}
        repo_file = None

    server = MockServer(("127.0.0.1", 0), GitHubMockHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        user = verify_token("ghp_test_token", api_base=base)
        assert user["login"] == "alice"

        payload = build_sync_payload(window, user_login="alice")
        payload["snapshot"]["vocabulary"].append(
            {"term": "cloud word", "meaning": "云端生词", "stage": 1, "due": 0, "updated_at": time.time(), "reviewed_at": 0}
        )
        gist_res = push_remote({"mode": "gist", "gist_id": ""}, "ghp_test_token", payload, api_base=base)
        assert gist_res["gist_id"] == "gist-abc-123"
        pulled_gist = pull_remote({"mode": "gist", "gist_id": ""}, "ghp_test_token", api_base=base)
        assert pulled_gist["gist_id"] == "gist-abc-123"
        stats = apply_remote_payload(window, pulled_gist["payload"])
        assert stats["merged"] and window.book.items["cloud word"]["meaning"] == "云端生词"

        repo_cfg = {"mode": "repo", "repo": "alice/study-sync", "branch": "main"}
        repo_res = push_remote(repo_cfg, "ghp_test_token", payload, api_base=base)
        assert repo_res["sha"]
        pulled_repo = pull_remote(repo_cfg, "ghp_test_token", api_base=base)
        assert pulled_repo["sha"] == repo_res["sha"] and pulled_repo["payload"]["format"] == "verba-folio-sync-1"

        dialog = CloudSyncDialog(window)
        dialog.show()
        assert dialog.grab().save(str(report / "cloud-sync.png"))
        dialog.close()
    finally:
        server.shutdown()
        server.server_close()


def main():
    report = Path(sys.argv[1])
    report.mkdir(parents=True, exist_ok=True)
    app = create_application()
    with tempfile.TemporaryDirectory(prefix="cet-extensions-") as path:
        temporary = Path(path)
        window = Window(temporary / "profile")
        window.show()
        app.processEvents()
        verify_listening_prompt_scope()
        sid = verify_esq(window, app, temporary, report)
        verify_assistant(window, app, report)
        verify_lan(window, sid, report)
        verify_updater(window, app, report)
        verify_cloud_sync(window, report)
        if len(sys.argv) > 2:
            fixture_profile = Path(sys.argv[2])
            shutil.copytree(fixture_profile / "content-v1.5.0" / "seed", window.content.cache / "seed")
            window.prepare()
            until(app, lambda: window.job is None, 60)
            assert window.api.public_ready and window.content.bank_ready()
            assert len(window.api.request("papers", params={"exam": "cet6"})["papers"]) == 76
            assert len(window.api.request("papers", params={"exam": "esq"})["papers"]) == 2
            assert window.api.request(f"sessions/{sid}")["session"]["shuffle_choices"]
        window.close()
        QTest.qWait(450)
    write_json(report / "extensions-check.json", {"esq_1_0": True, "esq_1_1": True, "ai_chat": True,
        "dpapi": sys.platform == "win32", "pinned_lan_exchange": True, "record_merge": True, "verified_installer_download": True,
        "cloud_sync": True,
        "official_bank_plus_esq": len(sys.argv) > 2, "streamed_chat": True, "cancelled_chat": True,
        "non_streaming_reply": True, "model_connectivity": True,
        "coach_consent": True, "coach_tool_call": True, "coach_tool_allowlist": True, "coach_compatibility": True})


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main()
    else:
        with tempfile.TemporaryDirectory(prefix="verba-extensions-report-") as directory:
            sys.argv.append(directory)
            main()
            print((Path(directory) / "extensions-check.json").read_text(encoding="utf-8"))
