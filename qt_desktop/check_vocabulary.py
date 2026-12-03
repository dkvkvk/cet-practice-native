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
from PySide6.QtCore import QCoreApplication, QEvent, QLocale, QObject, Signal, Qt
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cloud_sync import apply_remote_payload, build_sync_payload, pull_remote, push_remote
from lan import FORMAT, current_snapshot, merge_snapshot, pack, unpack
from runtime import write_json
from study_plans import StudyReport
from tools_dialogs import CloudSyncDialog
from vocab_audio import AudioCache, Pronunciation
from vocab_dicts import (DictionaryCache, catalog, chapter_count, chapter_words, delimited_words, dictionary_words,
                         local_book_id, parse_mirror, source_urls)
from vocab_practice import (CORRECT_DELAY, SRS_INTERVALS, WRONG_DELAY, SpellingRound, masked_letters, pronunciation_url,
                            score, speech_term, spelling_answer)
from vocab_study import (MAX_REPLICAS, PERSONAL_BOOK, VocabStudy, all_missed_letters, daily_summary, error_words,
                         merge_study, normalize_study, spelling_days, top_missed_letters, word_mistakes)
from vocab_widgets import VocabularyDirectory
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
        self.assertEqual(page.workout.continue_round.text(), "练习下一章")
        page.workout.continue_round.click()
        self.assertEqual(len(page.round.cards), 1)
        self.assertEqual(VocabStudy(self.profile).book("CET4_T")["chapter"], 2)
        page.advance_typing(skip=True)
        self.assertFalse(page.workout.continue_round.isVisible())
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
        book.study.record("CET6_T", {"term": "echo"}, learned=True)
        book.study.record(PERSONAL_BOOK, book.items["echo"], pair="c>x", delta={"keystrokes": 2, "errors": 1})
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
VerbaVocabStudy.record(local, "web-test", "CET6_T", { term: "aside" }, true);
VerbaVocabStudy.record(local, "web-test", "wordbook", { term: "echo" }, false, "c>x",
  { keystrokes: 3, errors: 1 }, day);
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
        self.assertTrue(entry["settings"]["dictation_show_phonetics"]["value"])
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


if __name__ == "__main__":
    main(verbosity=2)
