"""Regression checks for dictionary, spelling, audio and the Web/Desktop vocabulary protocol."""
import base64
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlparse
import wave

import httpx
from PySide6.QtCore import QCoreApplication, QEvent, QLocale, QObject, Signal, Qt, QUrl
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ambient_audio import AmbientAudio, synthesize
from command_palette import Command, search_commands
from cloud_sync import (apply_remote_payload, build_sync_payload, cloud_profile, decrypt_payload, encrypt_payload, export_local_backup, import_local_backup,
                        is_encrypted_backup, loaded_web_records, merge_web_records, normalize_web_records, pull_remote, push_remote, read_local_backup,
                        review_mastery, set_review_mastery, sync_digest, cloud_profile, remote_endpoint, verify_remote, diff_sync_preview, SyncGate)
from desktop_main import Window
from lan import FORMAT, current_snapshot, merge_snapshot, pack, unpack
from esq import JsonPaperPackage
from practice import Audio, Practice
from prompts import VISIBLE_TASKS, build_system_prompt
from runtime import read_json, write_json
from study_plans import StudyReport, completed_practice, daily_checklist, exam_countdown, readiness
from study_tools import composition_export, mistake_export, normalize_paper, parse_paper_text, period_report_markdown, word_counts, word_export
from tools_dialogs import CloudSyncDialog
from vocab_audio import AudioCache, KeySoundPlayer, Pronunciation
from vocab_dicts import (DictionaryCache, catalog, chapter_count, chapter_words, delimited_words, dictionary_words, similar_words,
                         local_book_id, normalize_tags, parse_mirror, source_urls, tags_from_input, tags_to_input)
from vocab_practice import (CORRECT_DELAY, SRS_INTERVALS, WRONG_DELAY, SpellingRound, cloze_parts, cloze_sentence, masked_letters, pronunciation_url,
                            score, speech_term, spelling_answer, srs_forecast)
from vocab_study import (MAX_REPLICAS, PERSONAL_BOOK, VocabStudy, all_missed_letters, daily_summary, error_words,
                         goal_calendar, merge_study, normalize_study, period_report, spelling_days, study_streak, top_missed_letters, word_mistakes)
from vocab_widgets import ErrorBookDialog, VocabularyDirectory, WordListDialog
from vocabulary import VocabularyPage, WordBook


ROOT = Path(__file__).resolve().parent.parent
APP = None


class VocabChecks(TestCase):
    @classmethod
    def setUpClass(cls):
        global APP
        APP = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = TemporaryDirectory(prefix="verba-vocab-check-")
        self.addCleanup(folder.cleanup)
        self.profile = Path(folder.name)

    def run_web(self, script, values):
        result = subprocess.run(["node", "-e", script], input=json.dumps(values, ensure_ascii=False), cwd=ROOT,
                                text=True, encoding="utf-8", check=True, capture_output=True)
        return json.loads(result.stdout)

    def test_visual_paper_export_and_utf8_text_import(self):
        raw = "\ufeffPassage: A busy office.\r\nTranscript: A bell rang.\nQuestions\n(1) What?\nA) A bell\nB、A clock\nAnswer: a.\nExplanation: Listen.\n2. Where?\nA. Office\nB) Library\n答案：A\n解析：原文。"
        meta = {"id": "bridge", "title": "双端试卷", "level": "cet4",
                "tasks": [{"q_no": 3, "type": "translation", "prompt": "请翻译。"}]}
        web_paper, doc = self.run_web("""
require("./web/vocab-core.js"); require("./web/study-tools.js"); require("./web/paper-builder.js");
const [raw, meta] = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const paper = VerbaPaperBuilder.parsePaperText(raw, meta);
console.log(JSON.stringify([paper, VerbaPaperBuilder.paperDocument(paper)]));
""", [raw, meta])
        self.assertEqual(parse_paper_text(raw, meta), web_paper)
        self.assertEqual(normalize_paper(doc), web_paper)
        long = normalize_paper({**doc, "questions": [{**doc["questions"][0], "options": ["x" * 3000, "B"]}]})
        self.assertEqual(normalize_paper(long), long)
        document = self.profile / "bridge.json"
        document.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(JsonPaperPackage.read(document).question_count, 3)
        source = self.profile / "文本卷.txt"
        source.write_text(raw, encoding="utf-8")
        package = JsonPaperPackage.read(source, level="kaoyan")
        self.assertEqual(package.question_count, 2)
        self.assertIn("KAOYAN", package.title)
        with self.assertRaisesRegex(ValueError, "选项"):
            parse_paper_text(raw.replace("B、A clock", "C、A clock"), meta)

    def test_similar_words_native_panel_uses_offline_cache_and_ai_group(self):
        rows = [{"term": "form", "meaning": "形态"}, {"term": "foam", "meaning": "泡沫"}, {"term": "FORM"}, {"term": "from"},
                *({"term": "zz" + "".join(chr(97 + n) for n in (i % 26, i // 26 % 26, i // 676))} for i in range(4300))]
        web = self.run_web("""
require("./web/vocab-core.js");
const rows = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(VerbaVocabCore.similarWords("from", rows)));
""", rows)
        self.assertEqual(similar_words("from", rows), web)
        self.assertEqual([row["term"] for row in web], ["form", "foam"])
        book = WordBook(self.profile)
        book.merge([{"term": "from", "meaning": "来自"}])
        calls = Mock()
        page = VocabularyPage(book, assistant=calls)
        self.addCleanup(page.deleteLater)
        cached = self.profile / "shapes.json"
        cached.write_text(json.dumps(rows[:2]), encoding="utf-8")
        page.cache.import_file(cached)
        page.editor_similarity.update(book.items["from"])
        self.assertFalse(page.editor_similarity.widget.isHidden())
        page.editor_similarity.words.setCurrentIndex(1)
        self.assertIn("形态", page.editor_similarity.detail.text())
        page.editor_similarity.ask_group()
        self.assertIn("form · 形态", calls.call_args.args[0])
        self.assertEqual(calls.call_args.kwargs["task"], "vocabulary")

    def test_period_report_and_missed_letters_match_web_and_export(self):
        book = VocabStudy(self.profile)
        book.record(PERSONAL_BOOK, {"term": "form"}, pair="f>d",
                    delta={"words": 3, "reviews": 2, "keystrokes": 1, "errors": 1, "focus_minutes": 25})
        self.assertEqual(book.data["daily_stats"][date.today().isoformat()][book.device]["missed_F"], 1)
        row = book.data["daily_stats"][date.today().isoformat()]
        past = {"past": {"missed_F": 2, "words": 1}}
        study = normalize_study({"settings": {"daily_goal": {"value": 5, "at": 1}},
                                "daily_stats": {"2025-01-01": row, "2024-12-29": past}}, strict=True)
        first = merge_study(merge_study({}, study), study)
        stamp = datetime(2025, 1, 2, 11).timestamp()
        mastery = [{"uid": "done", "resolved": True, "updated_at": stamp}]
        compositions = [{"paper_key": "p", "uid": "q", "completed_at": stamp}]
        native = period_report(first, 7, date(2025, 1, 5), mastery=mastery, compositions=compositions)
        web, text = self.run_web(r"""
require("./web/vocab-core.js"); require("./web/study-tools.js"); require("./web/vocab-study.js");
const [study, mastery, compositions] = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const report = VerbaVocabStudy.periodReport(VerbaVocabStudy.normalize(study, true), 7, new Date(2025, 0, 5), {mastery, compositions});
console.log(JSON.stringify([report, VerbaStudyTools.periodReportMarkdown(report, "<标题>\n#章")]));
""", [first, mastery, compositions])
        self.assertEqual(native, web)
        self.assertEqual(period_report_markdown(native, "<标题>\n#章"), text)
        self.assertEqual(native["delta"]["top_letters"], [["F", -1]])
        self.assertEqual(native["current"]["goal_days"], 1)
        self.assertEqual(native["current"]["resolved_questions"], 1)
        self.assertEqual(native["current"]["compositions"], 1)
        self.assertEqual(period_report(study, 30, date(2025, 1, 5))["current"]["words"], 4)
        with self.assertRaises(ValueError):
            normalize_study({"daily_stats": {"2025-01-01": {"one": {"missed_X": -1}}}}, strict=True)

    def test_encrypted_cloud_byte_level_interop_and_backup_isolation(self):
        window = SimpleNamespace(book=WordBook(self.profile), api=SimpleNamespace(client=None))
        window.book.merge([{"term": "folio", "meaning": "线装书 📚"}])
        phrase = "  学习数据🔑é "
        payload = build_sync_payload(window)
        envelope = encrypt_payload(payload, phrase)
        self.assertNotEqual(envelope["salt"], encrypt_payload(payload, phrase)["salt"])
        remote, clear = self.run_web("""
global.window = globalThis;
for (const name of ["vocab-core", "vocab-study", "sync"]) require("./web/" + name + ".js");
const [encrypted, phrase] = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
(async () => {
  const clear = await VerbaSync.decryptPayload(encrypted, phrase);
  console.log(JSON.stringify([await VerbaSync.encryptPayload(clear, phrase), clear]));
})().catch(error => { console.error(error); process.exitCode = 1; });
""", [envelope, phrase])
        self.assertEqual(clear, payload)
        self.assertEqual(decrypt_payload(remote, phrase), payload)
        for invalid in ("", phrase.strip(), "different"):
            with self.assertRaisesRegex(ValueError, "口令"):
                decrypt_payload(remote, invalid)
        with self.assertRaisesRegex(ValueError, "信封"):
            decrypt_payload({**remote, "salt": "AA=="}, phrase)
        with self.assertRaisesRegex(ValueError, "先解密"):
            apply_remote_payload(window, envelope)
        filename = self.profile / "backup.json"
        export_local_backup(window, filename)
        backup = filename.read_text(encoding="utf-8")
        self.assertNotIn("passphrase", backup)
        self.assertIn("线装书", backup)

    def test_sync_passphrase_is_device_only_and_unsuccessful_attempt_keeps_saved_value(self):
        from assistant import protect
        import os

        def fixture_protect(value, decrypt=False):
            return value.removeprefix("protected:")[::-1] if decrypt else "protected:" + value[::-1]

        window = SimpleNamespace(prefs={}, save_prefs=Mock(), refresh_cloud_badge=Mock())
        dialog = SimpleNamespace(window=window)
        config = {"mode": "custom_http", "url": "https://sync.example.test/folio", "passphrase": " 同步口令🌿 "}
        implementation = protect if os.name == "nt" else fixture_protect
        with patch("tools_dialogs.protect", side_effect=implementation):
            CloudSyncDialog._persist(dialog, config, "")
            encrypted = cloud_profile(window.prefs)["passphrase_enc"]
            self.assertNotIn(config["passphrase"], json.dumps(window.prefs, ensure_ascii=False))
            self.assertNotIn("passphrase", window.prefs["cloud_sync"]["profiles"]["custom_http"])
            self.assertEqual(implementation(encrypted, decrypt=True), config["passphrase"])
            CloudSyncDialog._persist(dialog, {**config, "passphrase": "错误"}, "", save_passphrase=False)
            self.assertEqual(cloud_profile(window.prefs)["passphrase_enc"], encrypted)

    def test_sync_preview_matches_web_and_is_read_only(self):
        local = {"snapshot": {"vocabulary": [{"term": "apple", "meaning": "旧", "updated_at": 10}, {"term": "pear"}]},
                 "web_records": {"mastery": [{"uid": "q", "resolved": False, "updated_at": 3}]}}
        remote = {"snapshot": {"vocabulary": [{"term": "apple", "meaning": "新", "updated_at": 20}, {"term": "grape"}]},
                  "web_records": {"mastery": [{"uid": "q", "resolved": True, "updated_at": 4}],
                                  "highlights": [{"paper_key": "p", "id": "h", "target": "passage", "start": 0,
                                                  "end": 1, "text": "A", "color": "yellow", "note": "", "deleted": False, "updated_at": 4}],
                                  "compositions": [{"paper_key": "p", "uid": "d", "type": "writing", "draft": "A draft",
                                                    "rubric_checks": [], "ai_feedback": "", "updated_at": 4}]}}
        before = json.dumps([local, remote], ensure_ascii=False)
        result = diff_sync_preview(local, remote)
        self.assertEqual(diff_sync_preview(local, None)["outgoing"]["vocabulary"]["added"], 2)
        script = """
global.window = globalThis;
for (const part of ["vocab-core", "vocab-study", "sync"]) require("./web/" + part + ".js");
const [local, remote] = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(VerbaSync.diffSyncPreview(local.snapshot, local.web_records, remote)));
"""
        web = subprocess.run(["node", "-e", script], cwd=ROOT, input=before, encoding="utf-8", capture_output=True, check=True)
        self.assertEqual(result, json.loads(web.stdout))
        self.assertEqual(result["incoming"]["vocabulary"], {"added": 1, "updated": 1})
        self.assertEqual(result["outgoing"]["vocabulary"], {"added": 1, "updated": 0})
        self.assertEqual(result["incoming"]["mastery"], {"added": 0, "updated": 1})
        self.assertEqual(before, json.dumps([local, remote], ensure_ascii=False))
        self.assertEqual(list(self.profile.iterdir()), [])

    def test_silent_sync_gate_blocks_concurrency_and_applies_cooldown(self):
        clock = Mock(return_value=0)
        gate = SyncGate(clock)
        self.assertTrue(gate.begin(automatic=True))
        clock.return_value = 31
        self.assertFalse(gate.begin(automatic=True))
        self.assertFalse(gate.begin())
        gate.finish()
        self.assertTrue(gate.begin(automatic=True))
        gate.finish()
        clock.return_value = 32
        self.assertEqual(gate.delay(), 29)
        self.assertFalse(gate.begin(automatic=True))
        self.assertTrue(gate.begin())

    def test_tags_lww_through_web_and_qt_backups_and_anki_exports(self):
        self.assertEqual(normalize_tags([" 高频 ", "two words", "高频"], strict=True), ["two words", "高频"])
        self.assertEqual(tags_from_input(tags_to_input(["with,comma", "with\\slash"])), ["with,comma", "with\\slash"])
        for invalid in ("tags", [False], [""], ["x" * 25], [str(i) for i in range(13)], ["a\tb"]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_tags(invalid, strict=True)
        book = WordBook(self.profile)
        book.edit("tagword", "示例", tags=["two words", "高频"])
        wrapper = SimpleNamespace(book=book, api=SimpleNamespace(client=None), refresh_synced_theme=lambda: None)
        path = self.profile / "archive.json"
        export_local_backup(wrapper, path)
        backup = path.read_text(encoding="utf-8")
        script = """
global.window = globalThis;
for (const part of ["vocab-core", "vocab-study", "sync"]) require("./web/" + part + ".js");
const backup = VerbaSync.parseBackup(require("node:fs").readFileSync(0, "utf8"));
const before = backup.snapshot.vocabulary.find((word) => word.term === "tagword");
const right = VerbaSync.buildPayload({ vocabulary: [{ ...before, tags: ["new phrase"], updated_at: before.updated_at + 1 }] }, {});
const merged = VerbaSync.mergeState(backup.snapshot, backup.web_records, right);
console.log(JSON.stringify(VerbaSync.buildPayload(merged.snapshot, merged.web_records)));
"""
        web = subprocess.run(["node", "-e", script], cwd=ROOT, input=backup, encoding="utf-8", capture_output=True, check=True)
        path.write_text(web.stdout, encoding="utf-8")
        import_local_backup(wrapper, path)
        row = book.items["tagword"]
        self.assertEqual(row["tags"], ["new phrase"])
        self.assertEqual(word_export([row], "tsv").splitlines()[1].split("\t")[-1], "verba-folio new_phrase")
        self.assertIn("标签：new phrase", word_export([row], "md"))
        book.merge([{"term": "tagword", "tags": ["old"], "updated_at": 1}], synchronize=True)
        self.assertEqual(book.items["tagword"]["tags"], ["new phrase"])
        self.assertEqual(book.items["schedule"]["tags"], [])

    def test_large_library_search_paginates_and_batch_actions_cover_filtered_pages(self):
        entries = [{"term": f"example{index:04}", "meaning": "普通词", "tags": ["目标"] if index < 121 else []}
                   for index in range(4200)]
        write_json(self.profile / "vocabulary.json", entries)
        page = VocabularyPage(WordBook(self.profile))
        self.addCleanup(page.close)
        page.show()
        page.tabs.setCurrentIndex(1)
        self.assertEqual(len(page.library_matches), 4200)
        self.assertEqual(page.list.rowCount(), page.LIBRARY_PAGE_SIZE)
        page.move_library(1)
        self.assertEqual(page.rows[0], "example0050")
        page.search.setText("example419")
        self.assertTrue(page.search_timer.isActive())
        self.assertEqual(len(page.library_matches), 4200)
        QTest.qWait(300)
        self.assertEqual(len(page.library_matches), 10)
        self.assertEqual(page.list.rowCount(), 10)
        page.search.clear()
        page.tag_filter.setCurrentIndex(page.tag_filter.findData("目标"))
        self.assertEqual(len(page.library_matches), 121)
        self.assertEqual(page.list.rowCount(), page.LIBRARY_PAGE_SIZE)
        page.select_all_filtered(True)
        self.assertEqual(len(page.selected_words), 121)
        with patch("vocabulary.QInputDialog.getText", return_value=("批量", True)):
            page.batch_tag_words()
        self.assertEqual(page.book.items["example0120"]["tags"], ["批量", "目标"])
        with patch("vocabulary.choose", return_value=False):
            page.batch_delete()
        self.assertEqual(len(page.book.items), 4200)
        with patch("vocabulary.choose", return_value=True):
            page.batch_delete()
        self.assertEqual(len(page.book.items), 4079)
        self.assertNotIn("example0120", page.book.items)
        self.assertEqual(len(page.selected_words), 0)

    def test_storage_backends_roundtrip_with_web_envelope_and_conditional_updates(self):
        files, calls, forced = {}, [], {}

        class Store(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, code, data=None, **headers):
                self.send_response(code)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                if data is not None:
                    self.wfile.write(json.dumps(data, ensure_ascii=False).encode())

            def store(self):
                # Drain the body before early replies so closing the socket does not reset it on Windows.
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                url = urlparse(self.path)
                path = url.path
                kind = "gitee" if path.startswith("/api/v5/") else "dav" if path.startswith("/dav") else "custom"
                calls.append((kind, self.command))
                if kind == "dav" and self.headers.get("Authorization") != "Basic dXNlcjpwdw==":
                    self.reply(401)
                    return
                if kind == "custom" and self.headers.get("Authorization") != "Bearer personal":
                    self.reply(403)
                    return
                if self.command == "OPTIONS":
                    self.reply(405)
                    return
                if self.command == "PROPFIND":
                    self.reply(207)
                    return
                if path == "/api/v5/user":
                    self.reply(200, {"login": "alice"}) if parse_qs(url.query).get("access_token") == ["gitee"] else self.reply(401)
                    return
                if self.command == "GET":
                    if kind == "gitee" and parse_qs(url.query) != {"access_token": ["gitee"], "ref": ["review"]}:
                        self.reply(403)
                        return
                    entry = files.get(path)
                    if entry is None:
                        self.reply(404)
                    elif kind == "gitee":
                        self.reply(200, {"content": entry, "sha": "first-sha"})
                    else:
                        self.reply(200, entry, ETag='"first"')
                    return
                if forced.get(kind):
                    self.reply(forced[kind])
                    return
                body = json.loads(raw)
                if kind == "gitee":
                    if body.get("branch") != "review" or body.get("access_token") != "gitee":
                        self.reply(403)
                        return
                    exists = path in files
                    if (exists and (self.command != "PUT" or body.get("sha") != "first-sha")
                            or not exists and (self.command != "POST" or "sha" in body)):
                        self.reply(409)
                        return
                    files[path] = body["content"]
                    self.reply(201)
                    return
                if path in files and self.headers.get("If-Match") != '"first"':
                    self.reply(412)
                    return
                if self.headers.get("Content-Type") != "application/json; charset=utf-8":
                    self.reply(400)
                    return
                files[path] = body
                self.reply(204)

            do_OPTIONS = do_PROPFIND = do_GET = do_POST = do_PUT = store

        server = ThreadingHTTPServer(("127.0.0.1", 0), Store)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        web = r"""
global.window = globalThis;
for (const file of ["vocab-core","vocab-study","sync"]) require("./web/" + file + ".js");
const study = VerbaVocabStudy.normalize({});
VerbaVocabStudy.setSetting(study, "reading_scale", "large", 900);
console.log(JSON.stringify(VerbaSync.buildPayload({vocabulary: [{term:"landing",meaning:"落地"}],vocab_study:study},{}, "")));
"""
        payload = json.loads(subprocess.check_output(["node", "-e", web], cwd=ROOT, encoding="utf-8"))
        window = SimpleNamespace(book=WordBook(self.profile), api=SimpleNamespace(client=None))
        configs = [
            ("dav", {"mode": "webdav", "url": base + "/dav/", "username": "user"}, "pw", ""),
            ("gitee", {"mode": "gitee_repo", "repo": "alice/private", "branch": "review", "path": "dir/sync.json"}, "gitee", "alice"),
            ("custom", {"mode": "custom_http", "url": base + "/custom"}, "personal", ""),
        ]
        provider = {"gitee_api": base + "/api/v5"}
        for kind, cfg, secret, login in configs:
            with self.subTest(kind=kind):
                self.assertEqual(verify_remote(cfg, secret, **provider), {"login": login})
                empty = pull_remote(cfg, secret, **provider)
                self.assertIsNone(empty["payload"])
                push_remote(cfg, secret, payload, remote=empty, **provider)
                copied = pull_remote(cfg, secret, **provider)
                self.assertEqual(copied["payload"], payload)
                if kind == "gitee":
                    self.assertEqual(copied["sha"], "first-sha")
                else:
                    self.assertEqual(copied["etag"], '"first"')
                apply_remote_payload(window, copied["payload"])
                updated = build_sync_payload(window)
                push_remote(cfg, secret, updated, remote=copied, **provider)
                self.assertEqual(pull_remote(cfg, secret, **provider)["payload"], updated)
                self.assertEqual(window.book.study.setting("reading_scale"), "large")
                for code in (401, 403, 404, 409, 412):
                    forced[kind] = code
                    with self.assertRaisesRegex(RuntimeError, str(code)):
                        push_remote(cfg, secret, payload, remote=copied, **provider)
                forced.clear()
                encrypted = {**cfg, "passphrase": "云端口令🔐"}
                push_remote(encrypted, secret, payload, **provider)
                self.assertEqual(pull_remote(encrypted, secret, **provider)["payload"], payload)
                with self.assertRaisesRegex(ValueError, "填写同步口令"):
                    push_remote(cfg, secret, updated, **provider)
                with self.assertRaisesRegex(ValueError, "口令错误"):
                    push_remote({**encrypted, "passphrase": "错"}, secret, updated, **provider)
                self.assertEqual(pull_remote(encrypted, secret, **provider)["payload"], payload)
        self.assertIn(("dav", "PROPFIND"), calls)
        self.assertIn(("gitee", "POST"), calls)
        self.assertIn(("gitee", "PUT"), calls)
        gitee_value = files["/api/v5/repos/alice/private/contents/dir/sync.json"]
        self.assertEqual(json.loads(base64.b64decode(gitee_value))["format"], "verba-folio-encrypted-1")
        for url in ("http://example.org/", "http://127.1/", "https://u:p@example.org/", "https://example.org/#x"):
            with self.assertRaises(ValueError):
                remote_endpoint({"mode": "custom_http", "url": url})

    def test_reading_scale_strict_lww_and_zen_does_not_make_sync_dirty(self):
        from threading import Event

        window = Window(self.profile)
        self.addCleanup(window.close)
        window.show()
        window.activateWindow()
        APP.processEvents()
        self.assertEqual(window.book.study.setting("reading_scale"), "normal")
        for value in ("", "huge", True, None, []):
            with self.assertRaises(ValueError):
                normalize_study({"settings": {"reading_scale": {"at": 1, "value": value}}}, strict=True)
        old = normalize_study({"settings": {"reading_scale": {"at": 30, "value": "compact"}}}, strict=True)
        new = normalize_study({"settings": {"reading_scale": {"at": 40, "value": "large"}}}, strict=True)
        self.assertEqual(merge_study(new, old)["settings"], new["settings"])

        paper_file = self.profile / "reading.json"
        write_json(paper_file, {"id": "reading-ui", "title": "字号", "level": "cet4",
                               "tasks": [{"uid": "write", "q_no": 1, "type": "writing", "prompt": "Compose an essay."}]})
        window.api.import_esq(JsonPaperPackage.read(paper_file), Event())
        sid = window.api.request("sessions", "POST", params={"paper_key": "custom-reading-ui"})["session_id"]
        window.prefs["cloud_sync"] = {"mode": "custom_http", "profiles": {"custom_http": {"url": "https://example.org/storage"}}}
        window.refresh_cloud_badge()
        self.assertIn("未同步", window.cloud_badge.text())
        cfg = cloud_profile(window.prefs)
        window.mark_cloud_synced(cfg, sync_digest(build_sync_payload(window)))
        window.go("words")
        window.words.zen_button.click()
        self.assertTrue(window.sidebar.isHidden())
        self.assertFalse(window.words.zen_focus.isHidden())
        window.refresh_cloud_badge()
        self.assertEqual(window.cloud_badge.text(), "云端同步完成")
        dialog = Practice(window, sid)
        self.addCleanup(dialog.close)
        self.assertTrue(dialog.nav_panel.isHidden())
        dialog.zen_button.click()
        self.assertFalse(dialog.nav_panel.isHidden())
        self.assertFalse(window.prefs["zen"])
        dialog.draft.setPlainText("My draft stays.")
        dialog.reading_scale.setCurrentIndex(dialog.reading_scale.findData("large"))
        self.assertIn("19px", dialog.stem.text())
        self.assertIn("19px", dialog.draft.styleSheet())
        self.assertEqual(dialog.draft.toPlainText(), "My draft stays.")
        self.assertEqual(window.book.study.setting("reading_scale"), "large")
        window.refresh_cloud_badge()
        self.assertIn("未同步", window.cloud_badge.text())

    def test_quick_and_typing_report_return_routes_and_preserves_editable_focus(self):
        write_json(self.profile / "vocabulary.json", [{"term": "echo", "meaning": "回声"}])
        page = VocabularyPage(WordBook(self.profile))
        self.addCleanup(page.close)
        page.show()
        page.activateWindow()
        APP.processEvents()

        for mode in ("spelling", "dictation", "meaning", "quick-flash"):
            with self.subTest(mode=mode):
                page.mode.setCurrentIndex(page.mode.findData("all"))
                page.switch_mode(mode)
                if mode in ("spelling", "dictation"):
                    page.advance_typing(skip=True)
                elif mode == "meaning":
                    page.grade_quick(0)
                else:
                    page.quick_panel.flip_card()
                    page.grade_quick(2)
                primary = page.report_action()
                self.assertTrue(primary.isVisible())
                if mode == "quick-flash":
                    self.assertEqual(primary.text(), "重练本轮错词")
                page.chapter_number.show()
                page.chapter_number.setFocus()
                APP.processEvents()
                self.assertFalse(page.report_keys[0].isEnabled())
                QTest.keyClick(page.chapter_number, Qt.Key.Key_Return)
                self.assertIsNone(page.active_card())
                primary.setFocus()
                APP.processEvents()
                QTest.keyClick(primary, Qt.Key.Key_Return)
                self.assertEqual(page.active_card()["term"], "echo")

    def test_full_backups_roundtrip_between_web_and_qt_and_reject_malformed(self):
        book = WordBook(self.profile)
        book.merge([{"term": "desktop", "meaning": "桌面"}])
        book.study.set_setting("theme_mode", "dark")
        window = SimpleNamespace(book=book, api=SimpleNamespace(client=None))
        source = self.profile / "desktop.json"
        export_local_backup(window, source)
        bridge = r"""
const fs = require("node:fs");
global.window = globalThis;
for (const part of ["vocab-core", "vocab-study", "sync"]) require("./web/" + part + ".js");
const old = VerbaSync.parseBackup(fs.readFileSync(0, "utf8"));
const other = VerbaSync.buildPayload({vocabulary: [{term:"browser", meaning:"网页"}]}, {
  attempts: [{uid:"q", chosen:"B", is_correct:0, submitted_at:20}],
  mastery: [{uid:"q", resolved:true, updated_at:22}],
}, "");
const merged = VerbaSync.mergeState(old.snapshot, old.web_records, other);
process.stdout.write(JSON.stringify(VerbaSync.buildPayload(merged.snapshot, merged.web_records, "")));
"""
        result = subprocess.run(["node", "-e", bridge], cwd=ROOT, input=source.read_text(encoding="utf-8"),
                                text=True, encoding="utf-8", check=True, capture_output=True)
        receive = self.profile / "web.json"
        receive.write_text(result.stdout, encoding="utf-8")
        self.assertEqual(import_local_backup(window, receive)["web_attempts"], 1)
        self.assertEqual(import_local_backup(window, receive)["vocab_changed"], 0)
        self.assertEqual({"desktop", "browser"} & book.items.keys(), {"desktop", "browser"})
        self.assertEqual(loaded_web_records(window)["mastery"], [{"uid": "q", "resolved": True, "updated_at": 22}])
        before = build_sync_payload(window)["snapshot"]
        for bad in ("{", "{}", json.dumps({**json.loads(result.stdout), "web_records": {"mastery": [1]}})):
            receive.write_text(bad, encoding="utf-8")
            with self.assertRaises(ValueError):
                import_local_backup(window, receive)
            self.assertEqual(build_sync_payload(window)["snapshot"], before)

    def test_anki_markdown_and_paper_schema_match_web_format(self):
        row = {"term": "echo", "meaning": "<语义>*\t出声\n演示", "usphone": "ekoʊ", "wrong_count": 2,
               "contexts": [{"paper_key": "p", "title": "第一套", "sentence": "They hear ECHOES."}]}
        paper = {"paper_key": "sample-A", "exam": "cet4", "title": "样卷", "passage": "An echo.",
                 "questions": [{"q_no": 2, "stem": "What was heard?", "options": ["A. An echo", "B. A bell"], "answer": "A"}]}
        script = r"""
require("./web/vocab-core.js"); require("./web/study-tools.js");
const [row,paper] = JSON.parse(require("node:fs").readFileSync(0,"utf8"));
process.stdout.write(JSON.stringify([VerbaStudyTools.wordExport([row],"tsv","p"),
  VerbaStudyTools.wordExport([row],"md","p"), VerbaStudyTools.normalizePaper(paper)]));
"""
        response = subprocess.run(["node", "-e", script], cwd=ROOT, input=json.dumps([row, paper]), text=True,
                                  encoding="utf-8", check=True, capture_output=True)
        self.assertEqual(json.loads(response.stdout), [word_export([row], "tsv", "p"),
                                                       word_export([row], "md", "p"), normalize_paper(paper)])
        self.assertIn("They hear ________.", word_export([row], "tsv", "p"))
        self.assertIn("&lt;语义&gt;", word_export([row], "md"))
        with self.assertRaisesRegex(ValueError, "audio_url"):
            normalize_paper(dict(paper, audio_url="http://example.net/a.mp3"))
        with self.assertRaisesRegex(ValueError, r"questions\[0\]\.answer"):
            normalize_paper(dict(paper, questions=[dict(paper["questions"][0], answer="X")]))

    def test_composition_schema_counts_and_export_match_web(self):
        paper = {"id": "workshop", "title": "工坊", "level": "cet4", "tasks": [
            {"q_no": 1, "type": "writing", "prompt": "Write about libraries.", "min_words": 120, "max_words": 180,
             "time_limit_minutes": 30},
            {"uid": "translate.library", "q_no": 2, "type": "translation", "prompt": "图书馆", "reference": "Library",
             "rubric": ["切题", "通顺"]},
        ]}
        native = normalize_paper(paper)
        self.assertEqual(native["questions"], [])
        self.assertEqual(normalize_paper(native), native)
        self.assertEqual(native["tasks"][0]["uid"], "custom-workshop:1")
        for changes, field in (
            ({"type": "essay"}, "type"), ({"prompt": ""}, "prompt"), ({"min_words": 190}, "max_words"),
            ({"q_no": 2}, "q_no"), ({"uid": "translate.library"}, "uid"), ({"max_words": True}, "max_words"),
            ({"time_limit_minutes": 181}, "time_limit_minutes"), ({"reference": None}, "reference"),
            ({"rubric": [""]}, "rubric"),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, field):
                normalize_paper(dict(paper, tasks=[{**paper["tasks"][0], **changes}, paper["tasks"][1]]))
        draft = "It's well-known. 中文 😀\n<script>"
        record = {"draft": draft, "rubric_checks": [1], "ai_feedback": "注意衔接"}
        archive = composition_export(native, native["tasks"][1], record)
        self.assertEqual(word_counts("It's well-known. 中文 😀"), {"words": 2, "characters": 18})
        self.assertIn("- [x] 通顺", archive)
        self.assertIn("&lt;script&gt;", archive)
        script = r"""
require("./web/vocab-core.js"); require("./web/study-tools.js");
const [raw, record] = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const paper = VerbaStudyTools.normalizePaper(raw);
process.stdout.write(JSON.stringify([paper, VerbaStudyTools.wordCounts(record.draft),
  VerbaStudyTools.compositionExport(paper, paper.tasks[1], record)]));
"""
        result = subprocess.run(["node", "-e", script], cwd=ROOT, input=json.dumps([paper, record]), text=True,
                                encoding="utf-8", check=True, capture_output=True)
        self.assertEqual(json.loads(result.stdout), [native, word_counts(draft), archive])

    def test_assistant_tasks_and_exam_guidance_match_web(self):
        script = r"""
require("./web/assistant.js");
const modes = Object.keys(VerbaAssistant.MODES);
process.stdout.write(JSON.stringify(modes.flatMap((mode) =>
  ["cet4", "cet6", "kaoyan"].map((exam) => VerbaAssistant.systemPrompt(mode, exam)))));
"""
        result = subprocess.run(["node", "-e", script], cwd=ROOT, text=True,
                                encoding="utf-8", check=True, capture_output=True)
        expected = [build_system_prompt(task, exam_name=exam) for task in VISIBLE_TASKS
                    for exam in ("大学英语四级", "大学英语六级", "考研英语")]
        self.assertEqual(json.loads(result.stdout), expected)

    def test_compositions_backup_web_desktop_lww_and_legacy_roundtrip(self):
        window = SimpleNamespace(book=WordBook(self.profile), api=SimpleNamespace(client=None))
        original = {"uid": "t", "paper_key": "custom-p", "type": "writing", "draft": "初稿",
                    "rubric_checks": [0], "ai_feedback": "", "updated_at": 40.5}
        newest = {**original, "draft": "Final draft 😀", "rubric_checks": [0, 2], "ai_feedback": "结构清楚", "updated_at": 41}
        same_time = {**newest, "ai_feedback": "📝 修改"}
        other_paper = {**original, "paper_key": "custom-q", "type": "translation"}
        snapshot = {"format": FORMAT, "study": None, "vocabulary": [{"term": "echo"}]}
        payload = {"format": build_sync_payload(window)["format"], "snapshot": snapshot,
                   "web_records": {"compositions": [original, other_paper]}}
        legacy_path = self.profile / "legacy.json"
        write_json(legacy_path, snapshot)
        import_local_backup(window, legacy_path)
        self.assertEqual(loaded_web_records(window)["compositions"], [])
        apply_remote_payload(window, payload)
        source = self.profile / "qt.json"
        export_local_backup(window, source)
        script = r"""
const fs = require("node:fs");
global.window = globalThis;
for (const name of ["vocab-core", "vocab-study", "sync"]) require("./web/" + name + ".js");
const [local, newest, tie] = JSON.parse(fs.readFileSync(0, "utf8"));
const sync = VerbaSync;
const old = sync.parseBackup(JSON.stringify(local));
const incoming = sync.buildPayload(old.snapshot, { compositions: [newest, tie] }, "");
const merged = sync.mergeState(old.snapshot, old.web_records, incoming);
process.stdout.write(JSON.stringify(sync.buildPayload(merged.snapshot, merged.web_records, "")));
"""
        response = subprocess.run(["node", "-e", script], cwd=ROOT,
                                  input=json.dumps([read_json(source, {}), newest, same_time]),
                                  text=True, encoding="utf-8", check=True, capture_output=True)
        from_web = self.profile / "web.json"
        from_web.write_text(response.stdout, encoding="utf-8")
        browser = json.loads(response.stdout)
        expected = merge_web_records(payload["web_records"], {"compositions": [newest, same_time]})
        self.assertEqual(browser["web_records"], expected)
        for _ in range(2):
            import_local_backup(window, from_web)
            import_local_backup(window, legacy_path)
            self.assertEqual(loaded_web_records(window)["compositions"], [same_time, other_paper])
            self.assertIn("echo", {row["term"] for row in build_sync_payload(window)["snapshot"]["vocabulary"]})
        for invalid in ({"type": "essay"}, {"rubric_checks": [True]}, {"ai_feedback": None}, {"updated_at": -1}):
            invalid_record = {**newest, **invalid}
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "web_records.compositions"):
                normalize_web_records({"compositions": [invalid_record]}, strict=True)

    def test_qt_subjective_workshop_draft_feedback_archive_and_reload(self):
        from threading import Event
        from PySide6.QtWidgets import QCheckBox
        window = Window(self.profile)
        self.addCleanup(window.close)
        paper_file = self.profile / "workshop.json"
        write_json(paper_file, {"id": "qt-workshop", "title": "工坊", "level": "cet4", "tasks": [
            {"uid": "shared-essay", "q_no": 1, "type": "writing", "prompt": "Write an essay.",
             "min_words": 5, "max_words": 12, "reference": "Sample essay", "rubric": ["主题明确"]},
            {"uid": "shared-translation", "q_no": 2, "type": "translation", "prompt": "城市公共图书馆。"},
        ]})
        self.assertEqual(window.api.import_esq(JsonPaperPackage.read(paper_file), Event()), (1, 0))
        sid = window.api.request("sessions", "POST", params={"paper_key": "custom-qt-workshop"})["session_id"]
        dialog = Practice(window, sid)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.current["qtype"], "essay")
        dialog.draft.setPlainText("Libraries are welcoming.")
        self.assertIn("3 词 · 推荐 5–12 词 · 未达下限", dialog.word_count.text())
        dialog.workshop.findChildren(QCheckBox)[0].setChecked(True)
        with patch.object(window, "show_assistant") as assistant:
            dialog.grade_composition()
            args, kwargs = assistant.call_args
            self.assertIn("Libraries are welcoming.", args[0])
            self.assertIn("主题明确", args[0])
            self.assertEqual(kwargs["task"], "composition")
            self.assertTrue(kwargs["auto_send"])
            kwargs["on_reply"]("润色版本")
        export = self.profile / "workshop.md"
        with patch("practice.QFileDialog.getSaveFileName", return_value=(str(export), "")):
            dialog.export_composition()
        self.assertIn("Sample essay", export.read_text(encoding="utf-8"))
        self.assertIn("润色版本", export.read_text(encoding="utf-8"))
        dialog.flush()
        self.assertEqual(loaded_web_records(window)["compositions"][0]["uid"], "shared-essay")
        dialog.goto(next(i for i, question in enumerate(dialog.questions) if question["qtype"] == "translation"))
        dialog.draft.setPlainText("Public library. 公共")
        self.assertIn("2 词 · 16 字符", dialog.word_count.text())
        dialog.flush()
        dialog.close()
        reopened = Practice(window, sid)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.draft.toPlainText(), "Public library. 公共")
        reopened.goto(next(i for i, question in enumerate(reopened.questions) if question["qtype"] == "essay"))
        self.assertEqual(reopened.draft.toPlainText(), "Libraries are welcoming.")
        self.assertTrue(reopened.rubric_layout.itemAt(0).widget().isChecked())

    def test_sprint_and_ambient_settings_roundtrip_web_and_desktop(self):
        from vocab_study import merge_study

        def settings(values, stamp):
            return {"settings": {key: {"value": value, "at": stamp} for key, value in values.items()}}

        old = {"settings": {"daily_goal": {"value": 25, "at": 2}}}
        defaults = VocabStudy(self.profile)
        self.assertEqual([defaults.setting(key) for key in ("exam_target", "exam_date", "ambient_sound", "ambient_volume")],
                         ["cet6", "", "off", 35])
        left = merge_study(old, settings({"exam_target": "cet4", "exam_date": "2028-02-29",
                                         "ambient_sound": "rain", "ambient_volume": 15}, 3))
        right = settings({"exam_target": "kaoyan2", "exam_date": "", "ambient_sound": "wind", "ambient_volume": 72}, 4)
        expected = merge_study(left, right)
        self.assertEqual(merge_study(right, expected), expected)
        for key, bad in (("exam_target", "kaoyan"), ("exam_date", "2026-02-30"), ("exam_date", "0000-01-01"),
                         ("exam_date", "2028-2-29"), ("ambient_sound", "white"), ("ambient_volume", 101),
                         ("ambient_volume", 25.5), ("ambient_volume", True)):
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                normalize_study(settings({key: bad}, 5), strict=True)
        window = SimpleNamespace(book=WordBook(self.profile), api=SimpleNamespace(client=None))
        window.book.study.commit(left)
        path = self.profile / "part2.json"
        export_local_backup(window, path)
        script = r"""
const fs = require("node:fs");
global.window = globalThis;
for (const module of ["vocab-core", "vocab-study", "sync"]) require("./web/" + module + ".js");
const [raw, incoming] = JSON.parse(fs.readFileSync(0, "utf8"));
const old = VerbaSync.parseBackup(JSON.stringify(raw)), fresh = VerbaSync.buildPayload(
  { vocabulary: [], vocab_study: incoming }, {}, "");
const merged = VerbaSync.mergeState(old.snapshot, old.web_records, fresh);
process.stdout.write(JSON.stringify(VerbaSync.buildPayload(merged.snapshot, merged.web_records, "")));
"""
        bridge = subprocess.run(["node", "-e", script], cwd=ROOT, input=json.dumps([read_json(path, {}), right]),
                                text=True, encoding="utf-8", check=True, capture_output=True)
        path.write_text(bridge.stdout, encoding="utf-8")
        import_local_backup(window, path)
        self.assertEqual(window.book.study.data, expected)
        import_local_backup(window, path)
        self.assertEqual(window.book.study.data, expected)

    def test_sprint_checklist_countdown_and_readiness_use_local_study(self):
        today = date(2028, 2, 29)
        self.assertEqual([exam_countdown(value, today) for value in ("2028-03-01", "2028-02-29", "2028-02-28",
                                                                   "2028-02-30", "")], [1, 0, -1, None, None])
        stamp = datetime(2028, 2, 29, 15).timestamp()
        waiting = {"words": 8, "goal": 20, "due": 4, "cards": 14, "questions": 2, "errors": 0, "practice": False}
        self.assertEqual(daily_checklist(**waiting), (False, False, False))
        self.assertEqual(daily_checklist(**dict(waiting, due=0, questions=0, practice=True)), (True, True, True))
        self.assertEqual(daily_checklist(**dict(waiting, words=20, questions=0, errors=1)), (True, False, False))
        self.assertFalse(completed_practice([{"chosen": "B", "submitted_at": stamp}], [],
                                           [{"draft": "unfinished", "updated_at": stamp}], today))
        self.assertTrue(completed_practice([{"chosen": "B", "submitted_at": stamp, "round_finished": True}], [], [], today))
        self.assertTrue(completed_practice([], [{"submitted_at": "2028-02-29 15:00:00"}], [], today))
        self.assertTrue(completed_practice([], [], [{"completed_at": stamp}], today))
        self.assertEqual(readiness(cards=8, mastered=3, wrong=8, resolved=7, answers=8, correct=5, essays=4), (38, 88, 63, 4))
        self.assertEqual(readiness(), (None, None, None, 0))
        draft = {"uid": "w", "paper_key": "p", "type": "writing", "draft": "submitted", "rubric_checks": [],
                 "ai_feedback": "", "updated_at": stamp, "completed_at": stamp}
        newer = {key: value for key, value in draft.items() if key != "completed_at"}
        newer.update(draft="edited later", updated_at=stamp + 1)
        merged = merge_web_records({"compositions": [draft]}, {"compositions": [newer]})
        self.assertEqual(merged["compositions"], [dict(newer, completed_at=stamp)])
        self.assertEqual(merge_web_records(merged, {"compositions": [draft]}), merged)

    def test_ambient_pcm_is_bounded_continuous_and_switches_safely(self):
        import struct

        tracks = set()
        for preset in ("rain", "brown", "wind", "cafe"):
            data = synthesize(preset, 8000)
            tracks.add(data)
            with wave.open(BytesIO(data), "rb") as wav:
                self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()), (1, 2, 8000, 64000))
                samples = struct.unpack("<64000h", wav.readframes(64000))
            self.assertTrue(300 < max(map(abs, samples)) < 30_000)
            self.assertLess(abs(samples[0] - samples[-1]), 5000)
        self.assertEqual(len(tracks), 4)
        silent = AmbientAudio(devices=lambda: [])
        self.assertFalse(silent.play("rain", 35))
        self.assertIsNone(silent.player)
        self.assertEqual(silent.playing, "off")

        class Output:
            level = 0
            def setVolume(self, level):
                self.level = level
            def volume(self):
                return self.level

        with patch("ambient_audio.QMediaPlayer"), patch("ambient_audio.QAudioOutput", return_value=Output()):
            available = AmbientAudio(devices=lambda: [object()])
            self.addCleanup(available.close)
            self.assertIsNone(available.player)
            self.assertTrue(available.play("rain", 200))
            self.assertEqual((available.playing, available.volume), ("rain", 100))
            for _ in range(20):
                available._step()
            self.assertAlmostEqual(available.output.volume(), 0.32)
            available.play("wind", 40)
            for _ in range(20):
                available._step()
            self.assertEqual(available.playing, "wind")
            available.set_volume(-5)
            for _ in range(15):
                available._step()
            self.assertEqual(available.output.volume(), 0)
            available.stop()
            available._step()
            self.assertEqual(available.playing, "off")

    def test_command_palette_searches_and_routes_pages_words_papers_and_actions(self):
        from threading import Event

        commands = [Command("echo chamber", "词条", lambda: None), Command("An echo", "词条", lambda: None),
                    Command("echo", "词条", lambda: None), Command("备考准备度", "栏目", lambda: None),
                    Command("切换主题", "动作", lambda: None, "theme dark")]
        self.assertEqual([row.title for row in search_commands(commands, "Echo")], ["echo", "echo chamber", "An echo"])
        self.assertEqual(search_commands(commands, "备准")[0].title, "备考准备度")
        self.assertEqual(search_commands(commands, "dark")[0].title, "切换主题")
        self.assertEqual(search_commands(commands, "unavailable"), [])
        window = Window(self.profile)
        self.addCleanup(window.close)
        window.book.merge([{"term": "routefixture", "meaning": "命令定位"}])
        path = self.profile / "target.json"
        write_json(path, {"id": "palette", "title": "冲刺定位卷", "level": "cet6",
                          "questions": [{"stem": "Q", "options": ["A", "B"], "answer": "A"}]})
        window.api.import_esq(JsonPaperPackage.read(path), Event())
        with patch.object(window, "open_command_paper") as paper, patch.object(window, "play_ambient") as play:
            entries = window.command_entries()
            search_commands(entries, "冲刺定位卷")[0].run()
            self.assertEqual(paper.call_args.args[0]["paper_key"], "custom-palette")
            search_commands(entries, "林间微风")[0].run()
            play.assert_called_once_with("wind")
        search_commands(entries, "routefixture")[0].run()
        self.assertEqual(window.current, "words")
        self.assertEqual(window.words.search.text(), "routefixture")
        self.assertEqual(window.words.rows[window.words.list.currentRow()], "routefixture")
        search_commands(entries, "今日日课")[0].run()
        self.assertEqual(window.current, "today")
        search_commands(entries, "切换主题")[0].run()
        self.assertEqual(window.book.study.setting("theme_mode"), "light")

    def test_focus_timer_cross_client_minutes_and_silent_audio(self):
        from focus_timer import FocusChime, FocusDialog, FocusTimer, chime_wave

        window = SimpleNamespace(book=WordBook(self.profile), api=SimpleNamespace(client=None))
        progress = window.book.study
        self.assertEqual([progress.setting(key) for key in ("focus_minutes", "break_minutes", "focus_auto_stop_ambient")],
                         [25, 5, True])
        for key, value in (("focus_minutes", 4), ("focus_minutes", 121), ("break_minutes", 0),
                           ("break_minutes", 31), ("break_minutes", True), ("focus_auto_stop_ambient", 1)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                normalize_study({"settings": {key: {"value": value, "at": 1}}}, strict=True)
        now = [0]
        calls = []

        def finish(phase, minutes):
            calls.append((phase, minutes))
            if phase == "focus":
                progress.record("wordbook", delta={"focus_minutes": minutes})

        timer = FocusTimer(lambda phase: 5 if phase == "focus" else 1, finish, lambda: now[0])
        timer.start()
        now[0] = 120
        timer.pause()
        now[0] = 620
        self.assertEqual(timer.remaining(), 180)
        self.assertFalse(timer.tick())
        timer.start()
        now[0] = 800
        self.assertTrue(timer.tick())
        self.assertFalse(timer.tick())
        timer.advance()
        self.assertEqual(calls, [("focus", 5)])
        self.assertEqual(daily_summary(progress.data, 1)["focus_minutes"], 5)
        chime = FocusChime(devices=lambda: [])
        self.assertFalse(chime.play())
        self.assertIsNone(chime.player)
        with wave.open(BytesIO(chime_wave()), "rb") as stream:
            self.assertEqual(stream.getsampwidth(), 2)
            self.assertIn(stream.getframerate(), (22050,))
            self.assertTrue(any(stream.readframes(stream.getnframes())))

        path = self.profile / "focus.json"
        export_local_backup(window, path)
        node = r"""
global.window = globalThis;
for (const file of ["vocab-core", "vocab-study", "sync"]) require("./web/" + file + ".js");
const raw = VerbaSync.parseBackup(require("node:fs").readFileSync(0,"utf8"));
const study = VerbaVocabStudy.normalize({}, true);
VerbaVocabStudy.setSetting(study, "focus_minutes", 45, 100);
VerbaVocabStudy.setSetting(study, "break_minutes", 10, 101);
VerbaVocabStudy.setSetting(study, "focus_auto_stop_ambient", false, 102);
VerbaVocabStudy.record(study, "web", "wordbook", null, false, "", {focus_minutes: 45},
  Object.keys(raw.snapshot.vocab_study.daily_stats)[0]);
const result = VerbaSync.mergeState(raw.snapshot, raw.web_records, {snapshot:{vocabulary:[],vocab_study:study}});
process.stdout.write(JSON.stringify(VerbaSync.buildPayload(result.snapshot,result.web_records,"")));
"""
        bridged = subprocess.run(["node", "-e", node], cwd=ROOT, input=path.read_text(encoding="utf-8"),
                                 text=True, encoding="utf-8", capture_output=True, check=True)
        path.write_text(bridged.stdout, encoding="utf-8")
        for _ in range(2):
            import_local_backup(window, path)
            self.assertEqual(daily_summary(progress.data, 1)["focus_minutes"], 50)
            self.assertEqual([progress.setting(key) for key in ("focus_minutes", "break_minutes", "focus_auto_stop_ambient")],
                             [45, 10, False])

        native = Window(self.profile / "focus-ui")
        self.addCleanup(native.close)
        dialog = FocusDialog(native)
        with patch.object(native.ambient, "stop") as stop, patch.object(dialog.chime, "play") as play:
            dialog.finish_phase("focus", 5)
            stop.assert_called_once()
            play.assert_called_once()
            self.assertEqual(daily_summary(native.book.study.data, 1)["focus_minutes"], 5)
            native.book.study.set_setting("focus_auto_stop_ambient", False)
            dialog.finish_phase("focus", 10)
            dialog.finish_phase("break", 1)
            stop.assert_called_once()
            self.assertEqual(play.call_count, 3)
            self.assertEqual(daily_summary(native.book.study.data, 1)["focus_minutes"], 15)

    def test_quick_review_choices_flash_and_srs_mistakes(self):
        from random import Random
        from vocab_practice import meaning_choices, quick_schedule

        pairs = {"echo": "回音", "lesson": "课程", "desk": "桌面", "bell": "铃声"}
        card = {"term": "echo", "meaning": "回音"}
        self.assertEqual(set(meaning_choices(card, [{"meaning": "回音 "}, {"meaning": " 重复"}, {"meaning": "重复"}], Random(2))),
                         {"回音", "重复"})
        self.assertEqual(quick_schedule(dict(card, stage=2), "known", 0), {"stage": 3, "due": 7 * 86400})
        window = Window(self.profile)
        self.addCleanup(window.close)
        window.book.merge([{"term": word, "meaning": meaning, "stage": 1, "due": 0} for word, meaning in pairs.items()])
        window.book._commit({key: window.book.items[key] for key in pairs})
        window.go("words")
        page = window.words
        page.mode.setCurrentIndex(page.mode.findData("all"))
        page.switch_mode("meaning")
        focus = page.active_card()
        term = focus["term"]
        self.assertEqual(len(set(page.quick_choices)), 4)
        page.quick_panel.listen_only.setChecked(True)
        self.assertNotIn(term, page.quick_panel.term.text())
        page.grade_quick(page.quick_choices.index(focus["meaning"]))
        self.assertEqual(window.book.items[term]["stage"], 2)
        self.assertEqual(daily_summary(page.study.data, 1)["reviews"], 1)
        current = page.active_card()
        page.grade_quick(next(i for i, choice in enumerate(page.quick_choices) if choice != current["meaning"]))
        self.assertIn(current["term"], {row["term"] for row in error_words(page.study.data, window.book.items.values())})
        page.switch_mode("quick-flash")
        current = page.active_card()
        before = page.quick_index
        page.grade_quick(2)
        self.assertEqual(page.quick_index, before)
        page.quick_panel.flip_card()
        self.assertEqual(page.quick_panel.meaning.text(), current["meaning"])
        page.grade_quick(2)
        self.assertEqual(window.book.items[current["term"]]["stage"], 0)
        self.assertIn(current["term"], {row["term"] for row in error_words(page.study.data, window.book.items.values())})

    def test_highlights_utf16_tombstones_and_web_backup_replay(self):
        window = SimpleNamespace(book=WordBook(self.profile), api=SimpleNamespace(client=None))
        active = {"id": "mark-1", "paper_key": "custom-paper", "target": "passage", "start": 4, "end": 7,
                  "text": "😀a", "color": "yellow", "note": "保留札记", "deleted": False, "updated_at": 20}
        deleted = dict(active, deleted=True, color="green")
        extra = dict(active, id="mark-2", target="transcript", updated_at=21)
        for key, bad in (("start", 5), ("end", 8), ("target", "stem"), ("note", None), ("deleted", 1), ("color", "red")):
            with self.subTest(key=key, bad=bad), self.assertRaisesRegex(ValueError, "web_records.highlights"):
                normalize_web_records({"highlights": [dict(active, **{key: bad})]}, strict=True)
        self.assertEqual(normalize_web_records({}, strict=True)["highlights"], [])
        expected = merge_web_records({"highlights": [active, extra]}, {"highlights": [deleted]})
        self.assertEqual(expected["highlights"], [deleted, extra])
        self.assertEqual(merge_web_records(expected, {"highlights": [active]}), expected)
        payload = build_sync_payload(window)
        payload["web_records"]["highlights"] = [active, extra]
        apply_remote_payload(window, payload)
        path = self.profile / "highlights.json"
        export_local_backup(window, path)
        node = r"""
global.window = globalThis;
for (const file of ["vocab-core", "vocab-study", "sync"]) require("./web/" + file + ".js");
const [raw, deleted] = JSON.parse(require("node:fs").readFileSync(0,"utf8"));
const local = VerbaSync.parseBackup(JSON.stringify(raw));
const next = VerbaSync.mergeState(local.snapshot,local.web_records,{snapshot:local.snapshot,web_records:{highlights:[deleted]}});
process.stdout.write(JSON.stringify(VerbaSync.buildPayload(next.snapshot,next.web_records,"")));
"""
        response = subprocess.run(["node", "-e", node], cwd=ROOT, input=json.dumps([read_json(path, {}), deleted]),
                                  text=True, encoding="utf-8", capture_output=True, check=True)
        path.write_text(response.stdout, encoding="utf-8")
        self.assertEqual(json.loads(response.stdout)["web_records"]["highlights"], expected["highlights"])
        for _ in range(2):
            import_local_backup(window, path)
            apply_remote_payload(window, payload)
            self.assertEqual(loaded_web_records(window)["highlights"], expected["highlights"])

    def test_theme_goal_calendar_and_mastery_restore(self):
        progress = normalize_study({"settings": {"theme_mode": {"value": "dark", "at": 1}, "daily_goal": {"value": 5, "at": 1}},
                                    "daily_stats": {"2025-12-31": {"dev": {"words": 5}}, "2026-01-01": {"dev": {"words": 7}},
                                                    "2026-01-02": {"dev": {"reviews": 1}}}}, strict=True)
        result = goal_calendar(progress, 4, date(2026, 1, 2))
        self.assertEqual([item["status"] for item in result["entries"]], ["none", "met", "met", "active"])
        self.assertEqual([result[key] for key in ("attained", "rate", "current", "longest")], [2, 50, 2, 2])
        self.assertEqual(VocabStudy(self.profile).setting("theme_mode"), "system")
        with self.assertRaises(ValueError):
            normalize_study({"settings": {"theme_mode": {"value": True}}}, strict=True)
        previous = {"mastery": [{"uid": "q", "resolved": True, "updated_at": 5}]}
        newer = {"mastery": [{"uid": "q", "resolved": False, "updated_at": 6}]}
        self.assertEqual(merge_web_records(previous, newer)["mastery"], newer["mastery"])
        self.assertEqual(merge_web_records(newer, previous)["mastery"], newer["mastery"])

    def test_qt_custom_json_wrong_book_filter_and_redo(self):
        window = Window(self.profile)
        self.addCleanup(window.close)
        path = self.profile / "sample.json"
        write_json(path, {"id": "release-test", "title": "测试试卷", "level": "cet4", "passages": ["An echo."],
                          "questions": [{"stem": "Echo in the hallway?", "options": ["Yes", "No"], "answer": "A"}]})
        package = JsonPaperPackage.read(path)
        from threading import Event
        self.assertEqual(window.api.import_esq(package, Event()), (1, 0))
        self.assertEqual(window.api.import_esq(package, Event()), (0, 1))
        window.selector.setCurrentIndex(window.selector.findData("esq"))
        uid = "custom-release-test:1"
        detail = window.api.request(f"questions/{uid}")
        self.assertEqual(detail["answer"], "A")
        self.assertIn("答案：A", mistake_export([detail]))
        set_review_mastery(window, uid, False)
        window.review.reload()
        window.review.paper_filter.setCurrentIndex(window.review.paper_filter.findData("custom-release-test"))
        window.review.boards[0][1].setText("hallway")
        self.assertEqual([row["uid"] for row in window.review.rows], [uid])
        sid = window.api.request("sessions/redo", "POST", data={"uids": [uid], "mode": "wrong_redo"})["session_id"]
        dialog = Practice(window, sid)
        self.addCleanup(dialog.close)
        dialog.set_answer(uid, "A")
        self.assertEqual(dialog.verdict.text(), "回答正确")
        dialog.mark_redone()
        wrong = window.api.request("review/wrong")["wrong"]
        self.assertTrue(review_mastery(window, wrong)[uid])
        window.review.reload()
        self.assertEqual(window.review.rows, [])
        dialog.flush()
        self.assertEqual(window.api.request(f"questions/{uid}", params={"session": sid})["user_answer"], "A")
        dialog.submit_now()
        self.assertIn("本轮攻克率 100.0%", dialog.result.text())
        set_review_mastery(window, uid, False)
        window.review.reload()
        self.assertEqual([row["uid"] for row in window.review.rows], [uid])

    def test_cloze_cases_keep_original_spans(self):
        cases = [
            ("(ECHO), echoes; echoed!", "echo", "(________), ________; ________!"),
            ("An echoing sound, echolocation and echo_2.", "echo", "An ________ sound, echolocation and echo_2."),
            ("She takes\tpart and they take part.", "take part", "She ________ and they ________."),
            ("She studied; they stopped.", "study", "She ________; they stopped."),
            ("She studied; they stopped.", "stop", "She studied; they ________."),
            ("A well–known phrase.", "well-known", "A ________ phrase."),
            ("C++ and C.", "C++", "________ and C."),
            ("café and CAF.", "caf", "café and ________."),
            ("Nothing to replace.", "echo", "Nothing to replace."),
            ("Keep the sentence.", "", "Keep the sentence."),
        ]
        for sentence, term, expected in cases:
            with self.subTest(sentence=sentence, term=term):
                self.assertEqual(cloze_sentence(sentence, term), expected)
                self.assertEqual("".join(cloze_parts(sentence, term)), sentence)
        script = ('require("./web/vocab-core.js"); const cases = JSON.parse(require("node:fs").readFileSync(0));'
                  'process.stdout.write(JSON.stringify(cases.map(([sentence, term]) => VerbaVocabCore.clozeParts(sentence, term))));')
        result = subprocess.run(["node", "-e", script], check=True, cwd=ROOT, input=json.dumps(cases),
                                text=True, encoding="utf-8", capture_output=True)
        self.assertEqual(json.loads(result.stdout), [cloze_parts(sentence, term) for sentence, term, _ in cases])

    def test_daily_goal_strict_and_legacy_default(self):
        study = VocabStudy(self.profile)
        self.assertTrue(study.setting("dictation_cloze"))
        self.assertEqual(study.setting("daily_goal"), 20)
        self.assertEqual(normalize_study({}, strict=True)["settings"], {})
        for value in (5, 200):
            study.set_setting("daily_goal", value)
            self.assertEqual(normalize_study(study.data, strict=True)["settings"]["daily_goal"]["value"], value)
        for key, values in {"daily_goal": (4, 201, False, 5.5, "20", None), "dictation_cloze": (0, "true", None)}.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    payload = {"settings": {key: {"value": value, "at": 1}}}
                    with self.assertRaises(ValueError):
                        normalize_study(payload, strict=True)
                    self.assertEqual(normalize_study(payload)["settings"], {})

    def test_streak_includes_yesterday_and_calendar_boundaries(self):
        study = normalize_study({"daily_stats": {
            "2025-12-30": {"web": {"reviews": 1}},
            "2025-12-31": {"desktop": {"keystrokes": 1}},
            "2026-01-01": {"web": {"words": 3}},
            "2026-01-02": {"web": {"elapsed_ms": 100, "rounds": 1}},
            "2026-01-05": {"desktop": {"reviews": 1}},
            "2024-02-29": {"web": {"reviews": 1}},
            "2024-03-01": {"web": {"keystrokes": 1}},
        }}, strict=True)
        for day, expected in [(1, 3), (2, 3), (3, 0), (4, 0), (5, 1)]:
            self.assertEqual(study_streak(study, date(2026, 1, day)), expected)
        self.assertEqual(study_streak(study, date(2024, 3, 1)), 2)
        self.assertEqual(daily_summary(study, 1, date(2026, 1, 5))["words"], 0)

    def test_paper_filter_cloze_peek_and_completion(self):
        book = WordBook(self.profile)
        book.merge([
            {"term": "echo", "meaning": "回声", "contexts": [
                {"paper_key": "first", "uid": "q1", "title": "第一套", "sentence": "We heard ECHOES."},
                {"paper_key": "second", "uid": "q2", "title": "第二套", "sentence": "An echo lingered."},
            ]},
            {"term": "bell", "meaning": "钟", "contexts": [
                {"paper_key": "second", "uid": "q2", "title": "第二套", "sentence": "The bell rang."},
            ]},
        ])
        page = VocabularyPage(book)
        self.addCleanup(page.close)
        page.show()
        page.tabs.setCurrentIndex(1)
        page.library_paper.setCurrentIndex(page.library_paper.findData("first"))
        self.assertEqual(page.rows, ["echo"])
        page.library_paper_button.click()
        self.assertEqual(page.practice_paper.currentData(), "first")
        self.assertEqual([row["term"] for row, _ in page.round.cards], ["echo"])
        page.toggle_dictation()
        self.assertIn("________", page.workout.cloze.text())
        self.assertNotIn("ECHOES", page.workout.cloze.text())
        QTest.keyPress(page.workout.input, Qt.Key.Key_Tab)
        self.assertIn("ECHOES", page.workout.cloze.text())
        QTest.keyRelease(page.workout.input, Qt.Key.Key_Tab)
        self.assertNotIn("ECHOES", page.workout.cloze.text())
        QTest.keyClicks(page.workout.input, "echo")
        self.assertIn("ECHOES", page.workout.cloze.text())
        book.study.set_setting("dictation_cloze", False)
        page.reload_study()
        self.assertTrue(page.workout.cloze.isHidden())

    def test_listening_player_speed_skips_and_repeat(self):
        recording = self.profile / "listening.wav"
        with wave.open(str(recording), "wb") as output:
            output.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            output.writeframes(bytes(6 * 8000 * 2))
        content = SimpleNamespace(audio_available=lambda asset: bool(asset), audio_path=lambda _: recording)
        audio = Audio(content)
        self.addCleanup(audio.close_media)
        audio.select("test", "listening.wav")
        audio.output.setMuted(True)
        # Check real media metadata and seeking without starting a device output stream.
        audio.player.setSource(QUrl.fromLocalFile(str(recording)))
        for _ in range(80):
            if audio.forward.isEnabled():
                break
            QTest.qWait(50)
        self.assertTrue(audio.forward.isEnabled())
        audio.speed.setCurrentIndex(audio.speed.findData(1.25))
        self.assertEqual(audio.player.playbackRate(), 1.25)
        audio.player.setPosition(0)
        audio.forward.click()
        self.assertEqual(audio.player.position(), 3000)
        audio.back.click()
        audio.back.click()
        self.assertEqual(audio.player.position(), 0)
        audio.set_a.click()
        audio.player.setPosition(1000)
        audio.set_b.click()
        self.assertTrue(audio.loop.isChecked())
        self.assertTrue(audio.valid_interval())
        self.assertEqual(audio.player.position(), 0)
        audio.player.setPosition(1500)
        QCoreApplication.processEvents()
        self.assertEqual(audio.player.position(), 0)
        audio.clear_repeat.click()
        audio.player.setPosition(5500)
        audio.forward.click()
        self.assertFalse(audio.valid_interval())
        self.assertEqual(audio.player.position(), audio.player.duration())

    def test_dictionary_validation_chapters_and_local_import(self):
        raw = [
            {"name": " Echo ", "trans": [" n. 回声 ", "", "v. 回响"], "ukphone": "ˈekəʊ", "usphone": "ˈekoʊ"},
            {"term": "aside", "meaning": "在旁", "book_id": "test"},
            {"Term": "Archive", "Meaning": "存档"}, {"name": "中文"}, None,
            *({"name": f"word{i}"} for i in range(38)),
        ]
        rows = dictionary_words({"vocabulary": raw})
        self.assertEqual(rows[0], {"term": "Echo", "meaning": "n. 回声；v. 回响", "ukphone": "ˈekəʊ", "usphone": "ˈekoʊ"})
        self.assertEqual(rows[1]["book_id"], "test")
        self.assertEqual(chapter_count(rows), 3)
        self.assertEqual([len(chapter_words(rows, n)) for n in (1, 2, 3, 4, 0)], [20, 20, 1, 0, 0])
        for wrong in ({"words": []}, [], [None], [{"name": "词条"}]):
            with self.assertRaises(ValueError):
                dictionary_words(wrong)
        path = self.profile / "测试词书.json"
        path.write_text("\ufeff" + json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        cache = DictionaryCache(self.profile, opener=Mock(side_effect=AssertionError("Unexpected download")))
        info, imported = cache.import_file(path)
        self.assertEqual(info["id"], local_book_id(rows))
        self.assertEqual(info["name"], "测试词书")
        self.assertEqual(cache.open(info), imported)
        self.assertTrue((self.profile / "dicts" / (info["id"] + ".json")).is_file())
        with self.assertRaises(ValueError):
            cache.path("../traversal")

    def test_catalog_fetches_selected_book_only_and_reuses_validated_cache(self):
        self.assertEqual(len(catalog()), 12)
        book = catalog()[0]
        body = json.dumps([{"name": "echo", "trans": ["回声"]}], ensure_ascii=False).encode("utf-8")
        http = Mock(side_effect=[URLError("primary unavailable"), BytesIO(body)])
        service = DictionaryCache(self.profile, opener=http)
        self.assertFalse(service.available(book["id"]))
        http.assert_not_called()
        expected = service.open(book)
        self.assertEqual(expected[0]["book_id"], book["id"])
        self.assertEqual([call.args[0].full_url for call in http.call_args_list], list(source_urls(book)))
        self.assertEqual(service.open(book), expected)
        self.assertEqual(http.call_count, 2)
        http.side_effect = [BytesIO(b"invalid")]
        with self.assertRaises(ValueError):
            service.open(book, "https://dict.example/books", replace=True)
        self.assertEqual(http.call_args.args[0].full_url, "https://dict.example/books/" + book["id"] + ".json")
        self.assertEqual(service.open(book), expected)
        self.assertEqual(source_urls(book, "https://dict.example/one.json?v=2"), ("https://dict.example/one.json?v=2",))

    def test_single_file_mirror_is_consumed_for_one_book_and_never_saved_globally(self):
        base, single = "https://dict.example/books", "https://dict.example/once.JSON?v=2"
        first, second = catalog()[:2]
        self.assertEqual(parse_mirror("https://dict.example/once%2Ejson"), ("", "https://dict.example/once%2Ejson"))
        write_json(self.profile / "vocab_progress.json", {"mirror": single})
        study = VocabStudy(self.profile)
        self.assertEqual(study.mirror, "")
        self.assertEqual(json.loads(study.path.read_text(encoding="utf-8"))["mirror"], "")
        study.commit(study.data, mirror=base)
        study.commit(study.data, mirror=single)
        self.assertEqual(study.mirror, base)
        self.assertEqual(VocabStudy(self.profile).device, study.device)
        http = Mock(side_effect=[BytesIO(b'[{"name":"one book"}]'), BytesIO(b'[{"name":"other book"}]')])
        cache = DictionaryCache(self.profile, opener=http)
        write_json(cache.path(first["id"]), [{"term": "old cache"}])
        dialog = VocabularyDirectory(study, cache)
        self.addCleanup(dialog.close)
        results = []
        with patch.object(dialog, "run_job", side_effect=lambda job: results.append(job())):
            dialog.mirror.setText(single)
            dialog.save_mirror.click()
            self.assertEqual(study.mirror, base)
            self.assertIn("只用于下一次", dialog.status.text())
            dialog.list.selectRow(0)
            dialog.load_book()
            self.assertEqual(dialog.mirror.text(), base)
            dialog.list.selectRow(1)
            dialog.load_book()
        self.assertEqual([(info["id"], words[0]["term"]) for info, words in results],
                         [(first["id"], "one book"), (second["id"], "other book")])
        self.assertEqual([call.args[0].full_url for call in http.call_args_list],
                         [single, base + "/" + second["id"] + ".json"])
        self.assertEqual(cache.load(first["id"])[0]["term"], "one book")
        self.assertEqual(cache.load(second["id"])[0]["term"], "other book")
        self.assertEqual(VocabStudy(self.profile).mirror, base)

    def test_wordbook_normalization_and_srs_keep_legacy_schedule(self):
        write_json(self.profile / "vocabulary.json", [{"term": "Echo", "meaning": "", "stage": 3, "due": 20}])
        book = WordBook(self.profile)
        self.assertEqual(book.merge([{"name": "echo", "trans": ["回声"], "usphone": "ekoʊ",
                                      "ukphone": "ekəʊ", "book_id": "CET6_T"}]), 0)
        self.assertEqual(book.items["echo"]["stage"], 3)
        self.assertEqual(book.items["echo"]["due"], 20)
        self.assertEqual(book.items["echo"]["meaning"], "回声")
        self.assertEqual(book.items["echo"]["usphone"], "ekoʊ")
        self.assertEqual(book.items["echo"]["book_id"], "CET6_T")
        with patch("vocabulary.time.time", return_value=100):
            for stage, days in enumerate(SRS_INTERVALS):
                book.items["echo"]["stage"] = stage
                book.spelling_result("echo", "correct", 0)
                self.assertEqual(book.items["echo"]["due"], 100 + days * 86400)
            book.spelling_result("echo", "wrong", 2)
            book.spelling_result("echo", "correct", 2)
        self.assertEqual(book.items["echo"]["stage"], 0)
        self.assertEqual(book.items["echo"]["due"], 700)
        self.assertEqual(WordBook(self.profile).items["echo"]["ukphone"], "ekəʊ")

    def test_masks_ime_retry_and_round_score(self):
        answer = "A-be 2"
        self.assertEqual(masked_letters(answer, "hideAll"), {0, 1, 2, 3, 5})
        self.assertEqual(masked_letters(answer, "hideVowel"), {0, 3})
        self.assertEqual(masked_letters(answer, "hideConsonant"), {2})
        self.assertEqual(len(masked_letters(answer, "randomHide")), 2)
        self.assertEqual(masked_letters(answer.lower(), "randomHide"), masked_letters(answer, "randomHide"))
        clock = [0]
        exercise = SpellingRound([{"term": "Be"}, {"term": "sun"}], False, clock=lambda: clock[0])
        self.assertEqual(exercise.input("ｂ")[0], "ime")
        self.assertEqual(exercise.input("拼")[0], "ime")
        self.assertEqual(exercise.input("b"), ("wrong", "B>b"))
        self.assertEqual(exercise.input("B")[0], "ignored")
        exercise.retry()
        self.assertEqual(exercise.input("B")[0], "typing")
        self.assertEqual(exercise.input("r"), ("wrong", "e>r"))
        self.assertEqual(exercise.typed, "B")
        exercise.retry()
        self.assertEqual(exercise.typed, "")
        self.assertEqual(exercise.input("B")[0], "typing")
        self.assertEqual(exercise.input("e")[0], "correct")
        clock[0] = 0.4
        exercise.advance()
        exercise.pause()
        clock[0] = 2.4
        exercise.resume()
        clock[0] = 2.8
        exercise.advance(skip=True)
        self.assertEqual(exercise.metrics(), {"keystrokes": 5, "errors": 2, "words": 1, "rounds": 1, "elapsed_ms": 800})
        self.assertEqual(score(exercise.metrics()), {"accuracy": 60, "wpm": 45})
        self.assertEqual(exercise.wrong_details[0][1:], (2, {"B>b": 1, "e>r": 1}))
        self.assertEqual(exercise.skipped, 1)
        self.assertEqual(exercise.take_delta(), exercise.metrics())
        self.assertFalse(any(exercise.take_delta().values()))

    def test_bulk_ascii_stops_at_the_first_terminal_result(self):
        exercise = SpellingRound([{"term": "echo"}, {"term": "next"}])
        self.assertEqual(exercise.input("e中文"), ("ime", ""))
        self.assertEqual(exercise.input("\n"), ("ignored", ""))
        self.assertEqual(exercise.totals["keystrokes"], 0)
        self.assertEqual(exercise.input("extail"), ("wrong", "c>x"))
        self.assertEqual(exercise.typed, "e")
        self.assertEqual(exercise.totals["keystrokes"], 2)
        exercise.retry()
        self.assertEqual(exercise.input("echo next"), ("correct", ""))
        self.assertEqual(exercise.totals["keystrokes"], 6)
        exercise.advance()
        self.assertEqual(exercise.typed, "")
        self.assertEqual(exercise.current["term"], "next")

    def test_desktop_typing_focus_ime_shortcuts_and_chapter_repractice(self):
        write_json(self.profile / "vocabulary.json", [{"term": "echo", "meaning": "回声", "stage": 2}])
        book = WordBook(self.profile)
        page = VocabularyPage(book)
        self.addCleanup(page.close)
        page.resize(760, 630)
        page.show()
        APP.processEvents()
        self.assertTrue(page.reveal.isVisible() and page.reveal.isEnabled())
        page.show_meaning()
        self.assertTrue(page.known.isEnabled())
        page.study_mode.setCurrentIndex(page.study_mode.findData("spelling"))
        field = page.workout.input
        self.assertTrue(field.isVisible())
        compose = QInputMethodEvent()
        compose.setCommitString("全角")
        QCoreApplication.sendEvent(field, compose)
        self.assertIn("请切换至英文输入法", page.workout.status.text())
        self.assertEqual(page.round.totals["errors"], 0)
        QTest.keyClicks(field, "ex")
        self.assertEqual(page.round.phase, "wrong")
        self.assertEqual(page.round.typed, "e")
        QTest.qWait(WRONG_DELAY + 70)
        self.assertEqual(page.round.typed, "")
        QTest.keyClicks(field, "ex")
        self.assertEqual(book.items["echo"]["stage"], 0)
        QTest.qWait(WRONG_DELAY + 70)
        compose = QInputMethodEvent()
        compose.setCommitString("echo")
        QCoreApplication.sendEvent(field, compose)
        QTest.qWait(CORRECT_DELAY + 70)
        self.assertTrue(page.workout.results.isVisible())
        self.assertEqual(book.items["echo"]["wrong_count"], 2)
        self.assertEqual(book.items["echo"]["letter_mistakes"], {"c>x": 2})
        self.assertIn("echo", page.workout.wrong.toPlainText())
        self.assertIn("WPM", page.workout.metrics.text())
        self.assertTrue(page.workout.continue_round.isVisible())
        self.assertEqual(page.workout.continue_round.text(), "继续下一轮")
        with patch.object(page.audio, "speak") as spoken:
            page.workout.retry.click()
            QTest.keyClick(field, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
            spoken.assert_called_once_with("echo", "us", False)
        QTest.keyClick(field, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(page.practice_mode, "dictation")
        QTest.keyPress(field, Qt.Key.Key_Tab)
        self.assertNotIn("_", page.workout.slots.text())
        self.assertIn(">e<", page.workout.slots.text())
        QTest.keyRelease(field, Qt.Key.Key_Tab)
        self.assertIn("_", page.workout.slots.text())
        self.assertFalse(page.workout.phones.isVisible())
        book.study.set_setting("dictation_show_phonetics", True)
        page.reload_study()
        self.assertTrue(page.workout.phones.isVisible())
        self.assertTrue(normalize_study(book.study.data, strict=True)["settings"]["dictation_show_phonetics"]["value"])
        rows = dictionary_words([{"name": "word" + str(i), "ukphone": "uk", "usphone": "us"} for i in range(21)], "CET4_T")
        page.activate_book(catalog()[0], rows)
        self.assertEqual(len(page.round.cards), 20)
        page.collect_chapter()
        self.assertEqual(len(book.items), 21)
        page.chapter_number.setFocus()
        APP.processEvents()
        self.assertFalse(page.dictation_shortcut.isEnabled())
        QTest.keyClick(page.chapter_number, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(page.practice_mode, "dictation")
        for _ in range(20):
            page.advance_typing(skip=True)
        self.assertTrue(page.workout.continue_round.isVisible())
        self.assertEqual(page.workout.continue_round.text(), "继续下一章")
        page.workout.continue_round.click()
        self.assertEqual(len(page.round.cards), 1)
        self.assertEqual(VocabStudy(self.profile).book("CET4_T")["chapter"], 2)
        page.advance_typing(skip=True)
        self.assertEqual(page.workout.continue_round.text(), "继续下一轮")
        page.switch_mode("flash")
        page.advance()
        self.assertEqual(page.word.text(), "本章闪卡已完成")

    def test_window_deactivation_excludes_idle_time_from_review_and_daily_sync(self):
        write_json(self.profile / "vocabulary.json", [{"term": "echo"}])
        page = VocabularyPage(WordBook(self.profile))
        self.addCleanup(page.close)
        page.show()
        APP.processEvents()
        page.switch_mode("spelling")
        clock = [0.0]
        page.round.clock = lambda: clock[0]
        page.type_letter("e")
        clock[0] = 0.2
        QCoreApplication.sendEvent(page.window(), QEvent(QEvent.Type.WindowDeactivate))
        self.assertEqual(page.round.metrics()["elapsed_ms"], 200)
        clock[0] = 600.2
        QCoreApplication.sendEvent(page.window(), QEvent(QEvent.Type.WindowActivate))
        clock[0] = 600.7
        page.type_letter("cho")
        clock[0] = 600.8
        QCoreApplication.sendEvent(page.window(), QEvent(QEvent.Type.WindowDeactivate))
        clock[0] = 1200.8
        self.assertEqual(page.round.metrics()["elapsed_ms"], 800)
        QCoreApplication.sendEvent(page.window(), QEvent(QEvent.Type.WindowActivate))
        self.assertEqual(page.round.metrics()["elapsed_ms"], 800)
        page.record_typing()
        self.assertEqual(daily_summary(page.study.data, 1)["elapsed_ms"], 800)
        self.assertEqual(daily_summary(page.study.data, 1)["wpm"], 60)

    def test_active_cached_book_and_last_chapter_restore_on_reopen(self):
        book = WordBook(self.profile)
        info = catalog()[0]
        book.study.set_chapter(info["id"], 2)
        book.study.set_setting("active_book", info["id"])
        page = VocabularyPage(WordBook(self.profile))
        self.addCleanup(page.close)
        self.assertIsNone(page.chapter_source)
        self.assertIn("尚未缓存", page.restore_notice.text())
        self.assertFalse(page.restore_notice.isHidden())
        self.assertEqual(page.study.setting("active_book"), info["id"])
        write_json(page.cache.path(info["id"]), [{"name": "word" + str(i)} for i in range(21)])
        with patch.object(page.cache, "open", side_effect=AssertionError("Unexpected download")):
            page.show()
            APP.processEvents()
        self.assertEqual(page.active_book(), info["id"])
        self.assertEqual(page.chapter, 2)
        self.assertEqual(page.active_card()["term"], "word20")
        self.assertTrue(page.restore_notice.isHidden())
        fresh = VocabularyPage(WordBook(self.profile))
        self.addCleanup(fresh.close)
        self.assertEqual(fresh.active_card()["term"], "word20")

    def test_wordbook_edits_deletes_imports_and_lan_word_only_merges_refresh_review(self):
        write_json(self.profile / "vocabulary.json", [{"term": "echo"}, {"term": "aside"}])
        book = WordBook(self.profile)
        page = VocabularyPage(book)
        self.addCleanup(page.close)
        page.switch_mode("spelling")
        self.assertEqual(page.active_card()["term"], "echo")
        page.refresh()
        page.list.selectRow(page.rows.index("echo"))
        with patch("vocabulary.choose", return_value=True):
            page.delete_word()
        self.assertEqual(page.active_card()["term"], "aside")
        self.assertNotIn("echo", [row["term"] for row, _ in page.round.cards])
        page.refresh()
        page.load_for_edit(0, 0)
        page.edit_term.setText("apart")
        page.edit_meaning.setText("在一旁")
        page.add_word()
        self.assertEqual(page.active_card()["term"], "apart")
        self.assertEqual(page.workout.meaning.toPlainText(), "在一旁")
        saved = self.profile / "import.tsv"
        saved.write_text("imported\t导入\tUS\tUK\n", encoding="utf-8")
        with patch("vocabulary.QFileDialog.getOpenFileName", return_value=(str(saved), "")), \
                patch("vocabulary.QMessageBox.information"):
            page.import_words()
        self.assertEqual(book.items["imported"]["ukphone"], "UK")
        self.assertIn("imported", [row["term"] for row, _ in page.round.cards])
        window = SimpleNamespace(book=book, words=page, api=SimpleNamespace(client=None))
        incoming = {"format": FORMAT, "study": None, "vocabulary": [{"term": "remotely", "meaning": "远程"}]}
        self.assertEqual(merge_snapshot(window, incoming), (0, 1))
        self.assertIn("remotely", [row["term"] for row, _ in page.round.cards])
        page.switch_mode("flash")
        self.assertEqual(page.active_card()["term"], "apart")
        self.assertIn("remotely", page.queue)
        self.assertEqual(delimited_words("old\t旧\n"), [{"term": "old", "meaning": "旧"}])

    def test_starter_dual_phones_and_spelling_report_grid(self):
        book = WordBook(self.profile)
        self.assertGreaterEqual(len(book.items), 60)
        self.assertTrue(all(row.get("usphone") and row.get("ukphone") for row in book.items.values()))
        book.study.record(PERSONAL_BOOK, book.items["schedule"], pair="S>x", delta={"keystrokes": 4, "errors": 1})
        activity = spelling_days(book.study.data, 14)
        self.assertEqual(activity[-1], (date.today(), 4))
        self.assertEqual(top_missed_letters(book.study.data), [("S", 1)])
        report = StudyReport(SimpleNamespace(book=book, api=SimpleNamespace(client=None)))
        self.addCleanup(report.close)
        report.refresh()
        self.assertEqual(sum(not tile.isHidden() for tile in report.spelling_tiles), 14)
        self.assertIn("4 次按键", report.spelling_tiles[13].accessibleName())
        self.assertIn("S × 1", report.spelling_mistakes.text())
        report.spelling_period.setCurrentIndex(1)
        self.assertEqual(sum(not tile.isHidden() for tile in report.spelling_tiles), 30)
        write_json(book.path, [{"term": "schedule", "meaning": "日程"}])
        self.assertEqual(WordBook(self.profile).items["schedule"]["ukphone"], book.items["schedule"]["ukphone"])

    def test_cloud_callbacks_report_apply_and_payload_errors(self):
        dialog = SimpleNamespace(window=object(), status=Mock(), run_job=Mock())
        remote = {"payload": {"vocabulary": []}}
        with patch("tools_dialogs.apply_remote_payload", side_effect=ValueError("记录格式无效")):
            CloudSyncDialog._pulled(dialog, {}, "test", remote)
            self.assertIn("记录格式无效", dialog.status.setText.call_args.args[0])
            CloudSyncDialog._finish_two_way(dialog, {}, "test", remote)
            self.assertIn("记录格式无效", dialog.status.setText.call_args.args[0])
        with patch("tools_dialogs.apply_remote_payload"), \
                patch("tools_dialogs.build_sync_payload", side_effect=OSError("暂时无法读取记录")):
            CloudSyncDialog._finish_two_way(dialog, {}, "test", remote)
        self.assertIn("暂时无法读取记录", dialog.status.setText.call_args.args[0])
        dialog.run_job.assert_not_called()

    def test_pronunciation_uses_bounded_cache_and_matching_local_voice(self):
        self.assertEqual(speech_term(" “…rock & roll (n.)/rock’n’roll!” "), "rock and roll")
        self.assertEqual(spelling_answer("résumé [n.] / CV"), "resume")
        self.assertEqual(parse_qs(urlparse(pronunciation_url("fish and chips", "uk")).query), {
            "audio": ["fish and chips"], "type": ["1"],
        })
        cache = AudioCache(self.profile, limit=12)
        first = cache.save("echo", "us", b"ID3first")
        second = cache.save("echo", "uk", b"ID3next")
        self.assertFalse(first.exists())
        self.assertEqual(cache.find("echo", "uk"), second)
        with self.assertRaises(ValueError):
            cache.save("html", "us", b"<html/>")

        class FakeReply(QObject):
            readyRead = Signal()
            finished = Signal()

            def __init__(self, failed=False):
                super().__init__()
                self.failed = failed

            def setReadBufferSize(self, _):
                pass

            def header(self, _):
                return "audio/mpeg"

            def readAll(self):
                return b"ID3audio"

            def error(self):
                return (QNetworkReply.NetworkError.HostNotFoundError if self.failed else QNetworkReply.NetworkError.NoError)

        audio = Pronunciation(self.profile)
        self.addCleanup(audio.stop)
        reply, offline = FakeReply(), FakeReply(True)
        audio.network = Mock()
        audio.network.get.side_effect = (reply, offline)
        audio._play = Mock()
        audio.engine = Mock()
        audio.engine.availableLocales.return_value = [QLocale("en_US"), QLocale("en_GB")]
        audio.speak(" a new (n.)/old ", "us")
        reply.finished.emit()
        audio._play.assert_called_once_with(audio.cache.path("a new", "us"))
        audio.speak("a new", "us")
        self.assertEqual(audio.network.get.call_count, 1)
        audio.speak("another", "uk")
        offline.finished.emit()
        audio.engine.setLocale.assert_called_once_with(QLocale("en_GB"))
        audio.engine.say.assert_called_once_with("another")

    def test_lan_new_fields_and_format_validation(self):
        book = WordBook(self.profile)
        book.merge([{"name": "echo", "usphone": "us", "ukphone": "uk", "book_id": "CET4_T"}])
        book.study.set_chapter("CET4_T", 3)
        book.study.record(PERSONAL_BOOK, book.items["echo"], pair="e>x", delta={"keystrokes": 1, "errors": 1})
        book.study.set_cleared("echo", True)
        window = SimpleNamespace(book=book, api=SimpleNamespace(client=None))
        snapshot = current_snapshot(window)
        restored = unpack(pack(snapshot))
        self.assertEqual(restored, snapshot)
        merge_snapshot(window, restored)
        self.assertEqual(window.book.items["echo"]["wrong_count"], 1)
        self.assertEqual(merge_snapshot(window, restored), (0, 0))
        legacy = {"format": FORMAT, "study": None, "vocabulary": [{"term": "legacy"}]}
        self.assertEqual(unpack(pack(legacy)), legacy)
        for invalid in [
            {**legacy, "vocabulary": [{"term": "bad", "book_id": "../x"}]},
            {**legacy, "vocabulary": [{"term": "bad", "usphone": "a" * 161}]},
            {**legacy, "vocabulary": [{"term": "bad", "letter_mistakes": {"invalid": 3}}]},
            {**legacy, "vocab_study": {"book_progress": {"CET4_T": {"chapter": 0}}}},
            {**legacy, "vocab_study": {"daily_stats": {"2026-02-30": {}}}},
            {**legacy, "vocab_study": {"daily_stats": {date.today().isoformat(): {"bad": {"keystrokes": 0, "errors": 1}}}}},
            {**legacy, "vocab_study": {"cleared": {"echo": {"value": 1, "at": 4}}}},
            {**legacy, "vocab_study": {"cleared": {"echo": {"value": True, "at": 0}}}},
            {**legacy, "vocab_study": {"cleared": {"ECHO": {"value": True, "at": 4}}}},
            {**legacy, "vocab_study": {"settings": {"key_sound_style": {"value": "other", "at": 4}}}},
            {**legacy, "vocab_study": {"settings": {"key_sound_volume": {"value": True, "at": 4}}}},
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                unpack(pack(invalid))
        self.assertEqual(merge_study(snapshot["vocab_study"], {}), normalize_study(snapshot["vocab_study"]))

    def test_replica_overflow_compacts_through_record_merge_and_strict_lan(self):
        day = date.today().isoformat()

        def old_snapshot(first, count):
            devices = [f"device-{number:02}" for number in range(first, first + count)]
            return {
                "book_progress": {PERSONAL_BOOK: {"wrong": {"echo": {
                    key: {"count": 1, "letters": {"c>x": 1}} for key in devices}}}},
                "daily_stats": {day: {key: {"keystrokes": 2, "errors": 1, "elapsed_ms": 20} for key in devices}},
            }

        left, right = old_snapshot(0, 32), old_snapshot(16, 32)
        merged = merge_study(left, right)
        self.assertEqual(merged, merge_study(right, left))
        self.assertEqual(merged, normalize_study(old_snapshot(0, 48), strict=True))
        self.assertEqual(merged["daily_stats"][day]["archived"]["keystrokes"], 34)
        self.assertEqual(merged["book_progress"][PERSONAL_BOOK]["wrong"]["echo"]["archived"]["count"], 17)
        book = WordBook(self.profile)
        book.study.commit(merged)
        card = {"term": "echo"}
        for replica in ("web-new", "device-45"):
            book.study.device = replica
            book.study.record(PERSONAL_BOOK, card, pair="c>x", delta={"keystrokes": 2, "errors": 1, "elapsed_ms": 20})
        window = SimpleNamespace(book=book, api=SimpleNamespace(client=None))
        current = current_snapshot(window)
        decoded = unpack(pack(current))["vocab_study"]
        self.assertEqual(decoded, normalize_study(decoded, strict=True))
        self.assertEqual(len(decoded["daily_stats"][day]), MAX_REPLICAS)
        self.assertEqual(len(decoded["book_progress"][PERSONAL_BOOK]["wrong"]["echo"]), MAX_REPLICAS)
        self.assertEqual(daily_summary(decoded, 1)["keystrokes"], 100)
        self.assertEqual(daily_summary(decoded, 1)["elapsed_ms"], 1000)
        self.assertEqual(word_mistakes(decoded, PERSONAL_BOOK, "echo"), {"wrong_count": 50, "letter_mistakes": {"c>x": 50}})
        self.assertEqual(merge_study(decoded, right), decoded)
        echo_from_legacy = json.loads(json.dumps(decoded))
        del echo_from_legacy["daily_stats"][day]["archived"]["members"]
        del echo_from_legacy["book_progress"][PERSONAL_BOOK]["wrong"]["echo"]["archived"]["members"]
        self.assertEqual(merge_study(decoded, echo_from_legacy), decoded)
        with self.assertRaises(ValueError):
            normalize_study({"daily_stats": {day: {"archived": {"members": {"bad_id": {"keystrokes": 1}}}}}}, strict=True)

    def test_browser_to_desktop_roundtrip_through_gist_and_repository(self):
        book = WordBook(self.profile)
        book.merge([{"name": "echo", "trans": ["回声"], "ukphone": "ˈekəʊ", "book_id": "CET6_T"}])
        book.study.set_chapter("CET6_T", 2)
        book.study.set_setting("dictation_show_phonetics", True)
        book.study.set_setting("dictation_cloze", False)
        book.study.set_setting("key_sound_style", "soft")
        book.study.set_cleared("echo", True)
        book.study.record("CET6_T", {"term": "echo"}, learned=True)
        book.study.record(PERSONAL_BOOK, book.items["echo"], pair="c>x", delta={"keystrokes": 2, "errors": 1, "reviews": 1})
        day = date.today().isoformat()
        window = SimpleNamespace(book=book, api=SimpleNamespace(client=None))
        desktop = build_sync_payload(window)
        desktop["snapshot"]["study"] = {"sessions": [{"id": "existing"}]}
        bridge = r"""
const fs = require("node:fs");
global.window = globalThis;
for (const name of ["vocab-core", "vocab-study", "sync", "dicts-store"]) require("./web/" + name + ".js");
const { desktop, day } = JSON.parse(fs.readFileSync(0, "utf8"));
const local = VerbaVocabStudy.normalize({});
VerbaVocabStudy.setChapter(local, "CET6_T", 4, Date.now() + 10000);
VerbaVocabStudy.setSetting(local, "accent", "uk", Date.now());
VerbaVocabStudy.setSetting(local, "daily_goal", 35);
VerbaVocabStudy.setSetting(local, "key_sound_volume", 35);
VerbaVocabStudy.setCleared(local, "echo", true, 1);
VerbaVocabStudy.setCleared(local, "echo", false, desktop.snapshot.vocab_study.cleared.echo.at + 1);
VerbaVocabStudy.record(local, "web-test", "CET6_T", { term: "aside" }, true);
VerbaVocabStudy.record(local, "web-test", "wordbook", { term: "echo" }, false, "c>x",
  { keystrokes: 3, errors: 1, reviews: 2 }, day);
const merged = VerbaSync.mergeState({ vocabulary: [{ term: "echo", stage: 3, updated_at: 7, usphone: "ˈekoʊ" }],
  vocab_study: local }, { notes: [{ uid: "only-web", note: "hello" }] }, desktop);
const raw = [{ name: "echo", trans: ["回声"], ukphone: "ˈekəʊ" },
  { name: "\uFEFFexample\u00A0", trans: ["含🎵", "包含引号\"\n和换行", "\u0085边界\u0085"] }];
const rows = VerbaVocabCore.dictionaryWords(raw);
const overflow = VerbaVocabStudy.normalize({});
for (let i = 0; i < 40; i++) VerbaVocabStudy.record(overflow, "test-" + i, "wordbook", { term: "echo" }, false, "c>x",
  { keystrokes: 1, errors: 1 }, day);
VerbaDicts.localBookId(rows, null).then((id) => process.stdout.write(JSON.stringify({
  upload: VerbaSync.buildPayload(merged.snapshot, merged.web_records, ""),
  mask: [...VerbaVocabCore.maskedLetters("A-be 2", "randomHide")],
  id, raw, overflow,
})));
"""
        result = subprocess.run(["node", "-e", bridge], check=True, cwd=ROOT, input=json.dumps({"desktop": desktop, "day": day},
                                ensure_ascii=False), text=True, encoding="utf-8", capture_output=True)
        interop = json.loads(result.stdout)
        self.assertEqual(set(interop["mask"]), masked_letters("A-be 2", "randomHide"))
        self.assertEqual(interop["id"], local_book_id(dictionary_words(interop["raw"])))
        overflow = normalize_study(interop["overflow"], strict=True)
        self.assertEqual(overflow, interop["overflow"])
        self.assertEqual(daily_summary(overflow, 1)["errors"], 40)
        self.assertEqual(word_mistakes(overflow, PERSONAL_BOOK, "echo")["wrong_count"], 40)
        card = next(row for row in interop["upload"]["snapshot"]["vocabulary"] if row["term"] == "echo")
        self.assertEqual((card["usphone"], card["ukphone"]), ("ˈekoʊ", "ˈekəʊ"))
        remote = {}

        def github(request):
            if request.url.path == "/gists":
                if request.method == "POST":
                    remote["gist"] = json.loads(request.content)
                    self.assertFalse(remote["gist"]["public"])
                    return httpx.Response(201, json={"id": "qa"})
                return httpx.Response(200, json=[])
            if request.url.path == "/gists/qa":
                return httpx.Response(200, json={"id": "qa", **remote["gist"]})
            if request.method == "PUT":
                remote["repo"] = json.loads(request.content)
                return httpx.Response(201, json={"content": {"sha": "next"}})
            if request.url.path.startswith("/repos/"):
                if "repo" not in remote:
                    return httpx.Response(404)
                if request.headers["Accept"] == "application/vnd.github.raw+json":
                    import base64
                    return httpx.Response(200, content=base64.b64decode(remote["repo"]["content"]))
                return httpx.Response(200, json={"sha": "next", "encoding": "none"})
            return httpx.Response(404)

        fake = httpx.MockTransport(github)
        repo = {"mode": "repo", "repo": "qa/data", "passphrase": "双端归档"}
        gist = {"mode": "gist", "passphrase": "双端归档"}
        with httpx.Client(transport=fake) as client:
            push_remote(gist, "fake-token", interop["upload"], client=client)
            self.assertEqual(json.loads(remote["gist"]["files"]["verba-folio-sync.json"]["content"])["format"],
                             "verba-folio-encrypted-1")
            pulled = pull_remote({**gist, "gist_id": "qa"}, "fake-token", client=client)["payload"]
            self.assertTrue(apply_remote_payload(window, pulled)["study_pending"])
            self.assertEqual(apply_remote_payload(window, pulled)["vocab_changed"], 0)
            upload = build_sync_payload(window, existing_remote=pulled)
            push_remote(repo, "fake-token", upload, client=client)
            final = pull_remote(repo, "fake-token", client=client)["payload"]
            with self.assertRaisesRegex(ValueError, "口令错误"):
                push_remote({**repo, "passphrase": "错误"}, "fake-token", upload, client=client)
        entry = final["snapshot"]["vocab_study"]
        self.assertEqual(entry["book_progress"]["CET6_T"]["chapter"], 4)
        self.assertEqual(entry["book_progress"]["CET6_T"]["learned"], ["aside", "echo"])
        self.assertEqual(entry["settings"]["accent"]["value"], "uk")
        self.assertTrue(entry["settings"]["dictation_show_phonetics"]["value"])
        self.assertFalse(entry["settings"]["dictation_cloze"]["value"])
        self.assertEqual(entry["settings"]["daily_goal"]["value"], 35)
        self.assertEqual(entry["daily_stats"][day]["web-test"]["reviews"], 2)
        self.assertEqual(merge_study(entry, entry), entry)
        self.assertEqual(normalize_study(entry, strict=True), entry)
        self.assertEqual(entry["settings"]["key_sound_style"]["value"], "soft")
        self.assertEqual(entry["settings"]["key_sound_volume"]["value"], 35)
        self.assertFalse(entry["cleared"]["echo"]["value"])
        self.assertEqual(merge_study(entry, desktop["snapshot"]["vocab_study"])["cleared"], entry["cleared"])
        self.assertEqual(unpack(pack(final["snapshot"]))["vocab_study"], entry)
        self.assertEqual(final["snapshot"]["study"], desktop["snapshot"]["study"])
        self.assertEqual(final["web_records"]["notes"][0]["uid"], "only-web")
        self.assertEqual(book.items["echo"]["wrong_count"], 2)
        self.assertEqual(book.items["echo"]["usphone"], "ˈekoʊ")
        self.assertEqual(book.items["echo"]["ukphone"], "ˈekəʊ")
        self.assertEqual(book.items["echo"]["stage"], 3)
        stored = VocabStudy(self.profile).data
        self.assertEqual(word_mistakes(stored, PERSONAL_BOOK, "echo")["letter_mistakes"], {"c>x": 2})
        self.assertEqual(daily_summary(stored, 1)["keystrokes"], 5)
        self.assertEqual(daily_summary(stored, 1)["errors"], 2)

    def test_word_list_masks_unfinished_dictation_and_jumps(self):
        page = VocabularyPage(WordBook(self.profile))
        self.addCleanup(page.close)
        page.set_mode("dictation")
        page.start(practice_rows=[{"term": "echo", "meaning": "回声"}, {"term": "go", "meaning": "走"}])
        page.round.input("echo")
        page.round.advance()

        def interact(dialog):
            self.assertEqual(dialog.list.item(0, 1).text(), "echo")
            self.assertEqual(dialog.list.item(1, 1).text(), "••••••")
            self.assertEqual(dialog.list.item(1, 2).text(), "走")
            dialog.list.cellDoubleClicked.emit(0, 1)
            return dialog.result()

        with patch.object(WordListDialog, "exec", interact):
            page.open_wordlist()
        self.assertEqual(page.round.index, 0)
        self.assertEqual(page.round.typed, "")

    def test_error_book_sorts_toggles_and_persists_mastery_after_two_clean_passes(self):
        book = WordBook(self.profile)
        book.study.set_settings({"loop_times": 0, "key_sound": False})
        for term, pair in (("echo", "e>x"), ("aside", "a>x"), ("echo", "c>x")):
            book.study.record(PERSONAL_BOOK, book.items.get(term, {"term": term}), pair=pair)
        page = VocabularyPage(book)
        self.addCleanup(page.close)

        def interact(dialog):
            self.assertEqual([dialog.list.item(i, 0).text() for i in range(2)], ["echo", "aside"])
            dialog.clear_btn.click()
            self.assertEqual(dialog.list.item(1, 4).text(), "已攻克")
            self.assertEqual(dialog.clear_btn.text(), "恢复")
            self.assertTrue(VocabStudy(self.profile).data["cleared"]["echo"]["value"])
            dialog.clear_btn.click()
            self.assertFalse(book.study.data["cleared"]["echo"]["value"])
            dialog.list.setCurrentCell(1, 0)
            dialog.clear_btn.click()
            dialog.practice_btn.click()
            return dialog.result()

        with patch.object(ErrorBookDialog, "exec", interact):
            page.open_error_book()
        self.assertTrue(page.round.mastery)
        self.assertEqual([row["term"] for row, _ in page.round.cards], ["echo"])

        page.type_letter("echo")
        self.assertFalse(book.study.data["cleared"]["echo"]["value"])
        page.after_letter()
        page.type_letter("ex")
        page.after_letter()
        page.type_letter("echo")
        self.assertEqual(page.round.clean_streak, 0)
        page.after_letter()
        page.type_letter("echo")
        self.assertFalse(book.study.data["cleared"]["echo"]["value"])
        page.after_letter()
        page.type_letter("echo")
        self.assertTrue(VocabStudy(self.profile).data["cleared"]["echo"]["value"])
        page.after_letter()
        self.assertIsNone(page.round.current)
        self.assertTrue(all(row["cleared"] for row in error_words(book.study.data, book.items.values())))

    def test_heatmap_repaints_through_theme_switch_and_preserves_counts(self):
        window = Window(self.profile)
        self.addCleanup(window.close)
        window.book.study.record(PERSONAL_BOOK, {"term": "echo"}, pair="c>x")
        window.go("study")
        report = window.study
        cap = report.qwerty_keys["C"]
        previous_dark = APP.property("cetDarkTheme")
        self.addCleanup(window.set_theme, bool(previous_dark), False)

        def capture(dark):
            window.set_theme(dark, save=False)
            APP.processEvents()
            self.assertEqual(cap.text(), "C\n1")
            self.assertEqual(cap.accessibleName(), "C 键 · 累计错按 1 次")
            return cap.grab().toImage()

        light = capture(False)
        self.assertNotEqual(light, capture(True))
        self.assertEqual(light, capture(False))

    def test_key_sounds_handle_missing_device_and_reuse_preloaded_effects(self):
        class Effect(Mock):
            def status(self):
                return KeySoundPlayerStatus.Ready

        from PySide6.QtMultimedia import QSoundEffect
        KeySoundPlayerStatus = QSoundEffect.Status
        player = KeySoundPlayer(self.profile)
        with patch("vocab_audio.QMediaDevices.defaultAudioOutput", return_value=SimpleNamespace(isNull=lambda: True)):
            player.configure("soft", 25)
            player.click()
            self.assertFalse(player.effects)
        with patch("vocab_audio.QMediaDevices.defaultAudioOutput", return_value=SimpleNamespace(isNull=lambda: False)), \
             patch("vocab_audio.QSoundEffect", side_effect=lambda _: Effect(), Status=QSoundEffect.Status) as factory:
            player.configure("soft", 25)
            for _ in range(100):
                player.click()
            self.assertEqual(factory.call_count, 8)
            self.assertEqual(sum(effect.play.call_count for effect in player.effects["soft"]), 100)
            player.configure("mechanical", 0)
            player.click()
            self.assertTrue(all(not effect.play.called for effect in player.effects["mechanical"]))
        root = self.profile / "audio_cache"
        self.assertNotEqual((root / "sfx_soft_v1.wav").read_bytes(), (root / "sfx_click_v1.wav").read_bytes())

    def test_loop_times_jump_error_book_and_qwerty_heatmap(self):
        rows = [{"term": "hi", "meaning": "你好"}, {"term": "go", "meaning": "走"}]
        run = SpellingRound(rows, loop_times=3)
        self.assertIsNone(run.prev_card)
        self.assertEqual(run.next_card["term"], "go")
        self.assertEqual(run.input("hi")[0], "correct")
        self.assertIn(0, run.completed)
        run.advance(False)
        self.assertEqual((run.index, run.loop_count), (0, 2))
        self.assertEqual(run.input("hi")[0], "correct")
        run.advance(False)
        self.assertEqual((run.index, run.loop_count), (0, 3))
        self.assertEqual(run.input("hi")[0], "correct")
        run.advance(False)
        self.assertEqual((run.index, run.loop_count), (1, 1))
        self.assertEqual(run.prev_card["term"], "hi")
        self.assertIsNone(run.next_card)

        run.set_loop_times(0)
        self.assertEqual(run.input("go")[0], "correct")
        run.advance(False)
        self.assertEqual((run.index, run.loop_count), (1, 2))
        run.advance(True)
        self.assertEqual(run.phase, "finished")

        self.assertTrue(run.jump(0))
        self.assertEqual((run.index, run.phase), (0, "typing"))
        self.assertFalse(run.jump(99))

        study = VocabStudy(self.profile)
        self.assertEqual(study.setting("loop_times"), 1)
        study.set_setting("loop_times", 5)
        self.assertEqual(normalize_study(study.data, strict=True)["settings"]["loop_times"]["value"], 5)
        with self.assertRaises(ValueError):
            normalize_study({"settings": {"loop_times": {"value": 9, "at": 1}}}, strict=True)

        study.record(PERSONAL_BOOK, {"term": "hi"}, pair="h>j", delta={"keystrokes": 2, "errors": 1})
        study.record("CET4_T", {"term": "go"}, pair="g>h", delta={"keystrokes": 2, "errors": 1})
        study.record("CET4_T", {"term": "go"}, pair="o>p", delta={"keystrokes": 2, "errors": 1})
        self.assertEqual(all_missed_letters(study.data), {"H": 1, "G": 1, "O": 1})
        errs = error_words(study.data, [{"term": "hi", "meaning": "你好"}], {"CET4_T": [{"term": "go", "meaning": "走"}]})
        self.assertEqual([(r["term"], r["wrong_count"]) for r in errs], [("go", 2), ("hi", 1)])

    def test_encrypted_local_backup_web_desktop_roundtrip_and_srs_forecast(self):
        from datetime import datetime

        book = WordBook(self.profile)
        book.edit("cipher", "密文")
        window = SimpleNamespace(book=book, api=SimpleNamespace(client=None))
        encrypted_path = self.profile / "backup.encrypted.json"
        plain_path = self.profile / "backup.plain.json"
        export_local_backup(window, plain_path)
        export_local_backup(window, encrypted_path, passphrase="backup-pass-35")
        self.assertFalse(is_encrypted_backup(plain_path))
        self.assertTrue(is_encrypted_backup(encrypted_path))
        self.assertNotIn("密文", encrypted_path.read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "填写同步口令"):
            read_local_backup(encrypted_path)
        with self.assertRaisesRegex(ValueError, "同步口令错误"):
            read_local_backup(encrypted_path, passphrase="wrong")
        decoded = read_local_backup(encrypted_path, passphrase="backup-pass-35")
        self.assertTrue(any(row["term"] == "cipher" for row in decoded["snapshot"]["vocabulary"]))

        # Web decrypts Qt encrypted backup and re-encrypts for Qt to decrypt.
        web_script = r"""
global.window = globalThis;
for (const file of ["vocab-core","vocab-study","sync"]) require("./web/" + file + ".js");
const fs = require("fs");
(async () => {
  const text = fs.readFileSync(process.argv[1], "utf8");
  const parsed = await VerbaSync.parseBackupAsync(text, "backup-pass-35");
  parsed.snapshot.vocabulary.push({ term: "webword", meaning: "网页词", stage: 3, due: 0, updated_at: 100 });
  const out = await VerbaSync.serializeBackupAsync(parsed, "backup-pass-35");
  fs.writeFileSync(process.argv[2], out, "utf8");
})();
"""
        web_out = self.profile / "web-encrypted.json"
        subprocess.check_call(["node", "-e", web_script, str(encrypted_path), str(web_out)], cwd=ROOT)
        self.assertTrue(is_encrypted_backup(web_out))
        res = import_local_backup(window, web_out, passphrase="backup-pass-35")
        self.assertGreaterEqual(res["vocab_changed"], 1)
        self.assertTrue(any(row["term"] == "webword" for row in book.items.values()))

        base = datetime(2026, 12, 6, 10, 0, 0).timestamp()
        day = 86400
        forecast = srs_forecast([
            {"term": "a", "stage": 0, "due": 0},
            {"term": "b", "stage": 1, "due": base - 3600},
            {"term": "c", "stage": 2, "due": base + 3600},
            {"term": "d", "stage": 3, "due": base + day},
            {"term": "e", "stage": 4, "due": base + 3 * day},
            {"term": "f", "stage": 5, "due": base + 6 * day},
            {"term": "g", "stage": 6, "due": base + 12 * day},
        ], now_seconds=base)
        self.assertEqual((forecast["total"], forecast["new"], forecast["learning"], forecast["familiar"], forecast["mastered"]), (7, 1, 2, 2, 2))
        self.assertEqual(forecast["due_today"], 3)
        self.assertEqual([item["count"] for item in forecast["next_7_days"]], [3, 1, 0, 1, 0, 0, 1])


if __name__ == "__main__":
    main(verbosity=2)
