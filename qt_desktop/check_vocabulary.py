"""Regression checks for dictionary, spelling, audio and the Web/Desktop vocabulary protocol."""
from datetime import date
from io import BytesIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlparse

import httpx
from PySide6.QtCore import QCoreApplication, QLocale, QObject, Signal, Qt
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cloud_sync import apply_remote_payload, build_sync_payload, pull_remote, push_remote
from lan import FORMAT, current_snapshot, merge_snapshot, pack, unpack
from runtime import write_json
from vocab_audio import AudioCache, Pronunciation
from vocab_dicts import DictionaryCache, catalog, chapter_count, chapter_words, dictionary_words, local_book_id, source_urls
from vocab_practice import (CORRECT_DELAY, SRS_INTERVALS, WRONG_DELAY, SpellingRound, masked_letters, pronunciation_url,
                            score, speech_term, spelling_answer)
from vocab_study import PERSONAL_BOOK, VocabStudy, daily_summary, merge_study, normalize_study, word_mistakes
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
        QTest.keyClicks(field, "echo")
        QTest.qWait(CORRECT_DELAY + 70)
        self.assertTrue(page.workout.results.isVisible())
        self.assertEqual(book.items["echo"]["wrong_count"], 2)
        self.assertEqual(book.items["echo"]["letter_mistakes"], {"c>x": 2})
        self.assertIn("echo", page.workout.wrong.toPlainText())
        self.assertIn("WPM", page.workout.metrics.text())
        with patch.object(page.audio, "speak") as spoken:
            page.workout.retry.click()
            QTest.keyClick(field, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
            spoken.assert_called_once_with("echo", "us", False)
        QTest.keyClick(field, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(page.practice_mode, "dictation")
        QTest.keyPress(field, Qt.Key.Key_Tab)
        self.assertTrue(page.workout.peek_word.isVisible())
        QTest.keyRelease(field, Qt.Key.Key_Tab)
        self.assertFalse(page.workout.peek_word.isVisible())
        rows = dictionary_words([{"name": "word" + str(i), "ukphone": "uk", "usphone": "us"} for i in range(21)], "CET4_T")
        page.activate_book(catalog()[0], rows)
        self.assertEqual(len(page.round.cards), 20)
        page.collect_chapter()
        self.assertEqual(len(book.items), 21)
        page.next_chapter.click()
        self.assertEqual(len(page.round.cards), 1)
        self.assertEqual(VocabStudy(self.profile).book("CET4_T")["chapter"], 2)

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
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                unpack(pack(invalid))
        self.assertEqual(merge_study(snapshot["vocab_study"], {}), normalize_study(snapshot["vocab_study"]))

    def test_browser_to_desktop_roundtrip_through_gist_and_repository(self):
        book = WordBook(self.profile)
        book.merge([{"name": "echo", "trans": ["回声"], "ukphone": "ˈekəʊ", "book_id": "CET6_T"}])
        book.study.set_chapter("CET6_T", 2)
        book.study.record("CET6_T", {"term": "echo"}, learned=True)
        book.study.record(PERSONAL_BOOK, book.items["echo"], pair="c>x", delta={"keystrokes": 2, "errors": 1})
        day = date.today().isoformat()
        window = SimpleNamespace(book=book, api=SimpleNamespace(client=None))
        desktop = build_sync_payload(window)
        desktop["snapshot"]["study"] = {"sessions": [{"id": "existing"}]}
        bridge = r"""
const fs = require("node:fs");
global.window = globalThis;
for (const name of ["vocab-core", "vocab-study", "sync"]) require("./web/" + name + ".js");
const { desktop, day } = JSON.parse(fs.readFileSync(0, "utf8"));
const local = VerbaVocabStudy.normalize({});
VerbaVocabStudy.setChapter(local, "CET6_T", 4, Date.now() + 10000);
VerbaVocabStudy.setSetting(local, "accent", "uk", Date.now());
VerbaVocabStudy.record(local, "web-test", "CET6_T", { term: "aside" }, true);
VerbaVocabStudy.record(local, "web-test", "wordbook", { term: "echo" }, false, "c>x",
  { keystrokes: 3, errors: 1 }, day);
const merged = VerbaSync.mergeState({ vocabulary: [{ term: "echo", stage: 3, updated_at: 7, usphone: "ˈekoʊ" }],
  vocab_study: local }, { notes: [{ uid: "only-web", note: "hello" }] }, desktop);
process.stdout.write(JSON.stringify({
  upload: VerbaSync.buildPayload(merged.snapshot, merged.web_records, ""),
  mask: [...VerbaVocabCore.maskedLetters("A-be 2", "randomHide")],
  local: VerbaVocabCore.canonicalBook(VerbaVocabCore.dictionaryWords([{ name: "echo", trans: ["回声"] }])),
}));
"""
        result = subprocess.run(["node", "-e", bridge], check=True, cwd=ROOT, input=json.dumps({"desktop": desktop, "day": day},
                                ensure_ascii=False), text=True, encoding="utf-8", capture_output=True)
        interop = json.loads(result.stdout)
        self.assertEqual(set(interop["mask"]), masked_letters("A-be 2", "randomHide"))
        self.assertEqual(interop["local"], '[["echo","回声","",""]]')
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
                if request.headers["Accept"] == "application/vnd.github.raw+json":
                    import base64
                    return httpx.Response(200, content=base64.b64decode(remote["repo"]["content"]))
                return httpx.Response(200, json={"sha": "next", "encoding": "none"})
            return httpx.Response(404)

        fake = httpx.MockTransport(github)
        repo = {"mode": "repo", "repo": "qa/data"}
        with httpx.Client(transport=fake) as client:
            push_remote({"mode": "gist"}, "fake-token", interop["upload"], client=client)
            pulled = pull_remote({"mode": "gist", "gist_id": "qa"}, "fake-token", client=client)["payload"]
            self.assertTrue(apply_remote_payload(window, pulled)["study_pending"])
            self.assertEqual(apply_remote_payload(window, pulled)["vocab_changed"], 0)
            upload = build_sync_payload(window, existing_remote=pulled)
            push_remote(repo, "fake-token", upload, sha="next", client=client)
            final = pull_remote(repo, "fake-token", client=client)["payload"]
        entry = final["snapshot"]["vocab_study"]
        self.assertEqual(entry["book_progress"]["CET6_T"]["chapter"], 4)
        self.assertEqual(entry["book_progress"]["CET6_T"]["learned"], ["aside", "echo"])
        self.assertEqual(entry["settings"]["accent"]["value"], "uk")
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


if __name__ == "__main__":
    main(verbosity=2)
