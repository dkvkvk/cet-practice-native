"""Run in Windows CI against a fresh profile and selected official release assets."""
from io import BytesIO
from pathlib import Path
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from zipfile import ZipFile

from PySide6.QtCore import QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QMessageBox

from desktop_main import Window, create_application
from dictation import DictationDialog
from mock_exam import MockReport
from practice import Audio, Practice, QuestionDetail
from runtime import CONTENT_RELEASE, Content, SourceUnavailable, archive_names, read_json, write_json
from study_plans import MockSetup
from ui import material_for, material_text


def until(app, result, seconds=45):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if result():
            return
        time.sleep(0.04)
    raise AssertionError("Timed out in the native event loop")


def verify_recovery(online, audio_key, root):
    class InterruptedContent(Content):
        def _range(self, release, archive, start, count):
            if start == 0 and count == 7:
                return BytesIO(b"CET")
            assert (start, count) == (3, 4)
            return BytesIO(b"2026")

    class BackupContent(Content):
        def _range(self, release, archive, start, count):
            if release == CONTENT_RELEASE:
                raise SourceUnavailable("Primary release unavailable during test")
            with local_zip.open("rb") as stream:
                stream.seek(start)
                return BytesIO(stream.read(count))

    class OfflineContent(Content):
        def _range(self, release, archive, start, count):
            raise AssertionError("Offline ZIP import attempted a network request")

    stop = threading.Event()
    def progress(_):
        pass

    interrupted = InterruptedContent(root / "interrupted")
    assert b"".join(interrupted._transfer(CONTENT_RELEASE, {}, 0, 7, stop)) == b"CET2026"

    local_zip = root / "existing-materials.zip"
    with ZipFile(local_zip, "w") as archive:
        report_key = "seed/import-report.json"
        archive.write(online.cache / "seed/cet6.db", archive_names("bank", "seed/cet6.db")[1])
        archive.write(online.cache / report_key, archive_names("bank", report_key)[1])
        archive.write(online.audio_path(audio_key), archive_names("audio", audio_key)[1])
        report = archive.getinfo(archive_names("bank", report_key)[1])

    backup = BackupContent(root / "backup")
    backup.upstream["bank"][report_key] = {"header": report.header_offset, "packed": report.compress_size,
                                         "method": report.compress_type}
    assert backup.fetch("bank", report_key, progress, stop).read_bytes() == (online.cache / report_key).read_bytes()
    offline = OfflineContent(root / "offline")
    assert set(offline.use_local_archive(local_zip)) == {"bank", "audio"}
    offline.prepare_bank(progress, stop)
    assert offline.bank_ready()
    assert offline.fetch("audio", audio_key, progress, stop).is_file()


def verify_passages(window, app, report):
    api = window.api
    for exam in ("cet4", "cet6", "kaoyan"):
        papers = api.request("papers", params={"exam": exam})["papers"][:6]
        for kind in ("reading", "cloze", "matching"):
            print(f"Checking passage scope: {exam} {kind}", flush=True)
            request = {"paper_keys": [paper["paper_key"] for paper in papers], "kind": kind}
            result = api.request("sessions/passage", "POST", data=request)
            model = api.request(f"sessions/{result['session_id']}")
            question = model["questions"][0]
            assert model["session"]["mode"] == "passage" and len(model["questions"]) >= 2
            assert material_for(model, question).get("content")
            source = api.request(f"papers/{question['paper_key']}")["questions"]
            assert {q["uid"] for q in model["questions"]} == {q["uid"] for q in source if
                q["section"] == question["section"] and q["group_key"] == question["group_key"]}

    papers = api.request("papers", params={"exam": "cet6"})["papers"][:4]
    request = {"paper_keys": [paper["paper_key"] for paper in papers], "kind": "reading"}
    result = api.request("sessions/passage", "POST", data=request)
    sid = result["session_id"]
    assert api.request("sessions/passage", "POST", data=request) == {"session_id": sid, "resumed": True}
    dialog = Practice(window, sid)
    dialog.show()
    app.processEvents()
    dialog.selected = next(i for i, q in enumerate(dialog.questions) if q["has_answer"] and len(q["options"]) == 4)
    dialog.refresh_nav()
    uid = dialog.current["uid"]
    correct = api.request(f"questions/{uid}")["answer"]
    dialog.shuffle.click()
    shuffled = dialog.display_options(dialog.current)
    assert [key for _, key, _ in shuffled] != list("ABCD")
    assert [caption for caption, _, _ in shuffled] == list("ABCD")
    selected = next(i for i, (_, key, _) in enumerate(shuffled) if key == correct)
    dialog.group.buttons()[selected].click()
    dialog.toggle_timer()
    assert api.request(f"sessions/{sid}")["session"]["answers"][uid] == correct
    dialog.clear_answer()
    dialog.flush()
    assert uid not in api.request(f"sessions/{sid}")["session"]["answers"]
    dialog.group.buttons()[selected].click()
    dialog.flush()
    dialog.close()

    dialog = Practice(window, sid)
    dialog.show()
    app.processEvents()
    assert dialog.started is None and dialog.shuffle.isChecked()
    assert dialog.display_options(dialog.current) == shuffled
    assert dialog.group.buttons()[selected].isChecked()
    elapsed = dialog.elapsed_seconds()
    assert elapsed == dialog.session["elapsed_sec"]

    def locate_missing():
        message = app.activeModalWidget()
        if isinstance(message, QMessageBox):
            next(control for control in message.buttons() if control.text() == "去补答").click()

    QTimer.singleShot(50, locate_missing)
    dialog.submit()
    assert not dialog.reviewing and dialog.selected == dialog.unanswered()[0]
    assert dialog.grab().save(str(report / "passage-practice.png"))
    dialog.submit_now()
    assert dialog.session["result"]["detail"][uid]["verdict"] == "correct"
    assert [key for caption, key, _ in dialog.display_options(dialog.current) if caption != key] == []
    original_scope = dialog.session["scope"]
    dialog.close()
    new = api.request("sessions/passage", "POST", data={**request, "redraw": True})
    assert api.request(f"sessions/{new['session_id']}")["session"]["scope"] != original_scope


def verify_study_plans(window, app, report, paper, questions):
    api = window.api
    uids = [q["uid"] for q in questions]
    sid = api.request("sessions/redo", "POST", data={"uids": uids})["session_id"]
    api.request(f"sessions/{sid}", "PUT", data={"current_uid": uids[0], "audio_pos": 3, "audio_paper_key": paper["paper_key"]})
    window.go("today")
    assert window.today.pending_audio["id"] == sid
    assert all(control.isEnabled() for control in window.today.actions)
    assert window.grab().save(str(report / "today-review.png"))
    window.today.primary.click()
    assert window.current == "words" and window.words.total == 10
    window.words.show_meaning()
    window.words.rate(True)
    window.go("today")
    assert "已复习 2 张词卡" in window.today.caption.text()
    window.today.budget.setCurrentIndex(1)
    window.today.start_words()
    assert window.words.total == 20

    listening = Practice(window, sid)
    references = material_text(listening.material_data, "listening", True)
    audio = Audio(window.content)
    dictation = DictationDialog(listening, audio, paper["paper_key"], paper["audio_path"], 0, "flow-draft",
                                 references, listening.capture_context)
    dictation.show()
    audio.output.setMuted(True)
    audio.play()
    until(app, lambda: audio.player.duration() > 0)
    audio.player.pause()
    audio.player.setPosition(1200)
    until(app, lambda: abs(audio.player.position() - 1200) < 100)
    assert dictation.comparison.isHidden() and dictation.grab().save(str(report / "dictation-closed.png"))
    dictation.set_a.click()
    audio.player.setPosition(2400)
    until(app, lambda: abs(audio.player.position() - 2400) < 100)
    dictation.set_b.click()
    assert dictation.valid_interval()
    dictation.loop.setChecked(True)
    audio.player.setPosition(2600)
    until(app, lambda: abs(audio.player.position() - dictation.marker_a) < 100)
    dictation.draft.setPlainText("I will finish the dictation today.")
    dictation.toggle_reference()
    text = dictation.transcript.textCursor()
    match = re.search(r"\b[A-Za-z]{4,}\b", references)
    assert match
    start = len(references[:match.start()].encode("utf-16-le")) // 2
    text.setPosition(start)
    text.setPosition(start + len(match[0]), QTextCursor.MoveMode.KeepAnchor)
    term = match[0]
    dictation.transcript.setTextCursor(text)
    dictation.save_selection()
    context = window.book.items[term.casefold()]["contexts"][0]
    assert context["audio_pos"] == round(dictation.marker_a / 1000, 2) and context["uid"] in uids
    app.processEvents()
    assert dictation.grab().save(str(report / "dictation.png"))
    dictation.reject()
    reopened = DictationDialog(listening, Audio(window.content), paper["paper_key"], paper["audio_path"], 0,
                               "flow-draft", references, listening.capture_context)
    assert reopened.draft.toPlainText() == "I will finish the dictation today." and reopened.marker_b == dictation.marker_b
    reopened.reject()
    listening.close()
    window.go("words")
    window.words.queue.clear()
    window.words.queue.append(term.casefold())
    window.words.advance()
    assert window.words.context.text().startswith(context["sentence"])
    assert window.grab().save(str(report / "context-card.png"))

    full = api.request(f"papers/{paper['paper_key']}")["questions"]
    setup = MockSetup(window, paper, full)
    setup.show()
    control = next(iter(setup.controls.values()))
    control.setValue(control.value() + 1)
    minutes = sum(control.value() for control in setup.controls.values())
    assert setup.total.text() == f"总计 {minutes} 分钟"
    assert sum(setup.limits().values()) == minutes * 60
    app.processEvents()
    assert setup.grab().save(str(report / "mock-setup.png"))
    setup.close()
    limits = dict.fromkeys((q["section"] for q in full), 60)
    options = {"paper_key": paper["paper_key"], "limits": limits}
    mock_sid = api.request("sessions/mock", "POST", data=options)["session_id"]
    mock = Practice(window, mock_sid)
    mock.show()
    first = mock.current
    answer = api.request(f"questions/{first['uid']}")["answer"]
    mock.set_answer(first["uid"], answer)
    assert not mock.ask.isEnabled() and not mock.timer_control.isEnabled()
    mock.mock_clock.used[first["section"]] = 60
    mock.tick()
    assert mock.current["section"] != first["section"] and mock.is_locked(first)
    mock.close()
    assert api.request("sessions/mock", "POST", data=options) == {"session_id": mock_sid, "resumed": True}
    mock = Practice(window, mock_sid)
    assert mock.is_locked(first)
    mock.mock_clock.used.update(dict.fromkeys(limits, 60))
    mock.tick()
    assert mock.reviewing and mock.session["result"]["correct"] == 1
    assert mock.session["mock"]["used"] == limits
    review = MockReport(mock, window.content.profile, mock.session, mock.questions)
    review.show()
    review.rubric["writing"][0].setChecked(True)
    app.processEvents()
    assert review.grab().save(str(report / "mock-review.png"))
    review.save()
    restored = MockReport(mock, window.content.profile, mock.session, mock.questions)
    assert restored.rubric["writing"][0].isChecked()
    restored.reject()
    mock.close()
    window.go("study")
    assert window.study.training.isEnabled() and window.study.results.rowCount() >= 4
    window.study.period.setCurrentIndex(1)
    assert window.study.weak and window.study.results.rowCount() >= 4
    app.processEvents()
    assert window.study.chart.count() == window.study.results.rowCount() * 3
    assert all(window.study.chart.itemAt(index).widget().isVisible() for index in range(window.study.chart.count()))
    assert window.grab().save(str(report / "study-report.png"))
    weak_section = window.study.weak["section"]
    with patch.object(window, "practice") as open_practice:
        window.study.train()
    training_sid = open_practice.call_args.args[0]
    assert {q["section"] for q in api.request(f"sessions/{training_sid}")["questions"]} == {weak_section}
    exact = api.request("sessions/passage", "POST", data={"paper_keys": [paper["paper_key"]], "kind": "reading",
                                                         "reading_section": "reading2", "redraw": True})
    assert {q["section"] for q in api.request(f"sessions/{exact['session_id']}")["questions"]} == {"reading2"}
    return mock_sid, limits


def main():
    report = Path(sys.argv[1])
    report.mkdir(parents=True, exist_ok=True)
    app = create_application()
    with tempfile.TemporaryDirectory(prefix="cet-qt-audit-") as path:
        window = Window(Path(path))
        window.resize(1280, 800)
        window.show()
        app.processEvents()
        assert not window.content.bank_ready() and window.api.client is None
        print("Startup without question bank; checking flashcard persistence.")
        window.go("words")
        word = window.words.current
        window.words.show_meaning()
        window.words.rate(True)
        assert window.book.items[word]["stage"] == 1
        assert window.book.merge([{"term": "office hours", "meaning": "办公时间"}, {"term": "OFFICE HOURS"}]) == 1
        assert (Path(path) / "vocabulary.json").is_file()
        window.go("papers")
        print("Fetching only the database and import report.")
        window.prepare()
        until(app, lambda: window.job is None, 120)
        assert window.api.client is not None, window.papers.gate_caption.text()
        assert window.content.bank_ready()
        for exam, count in (("cet4", 46), ("cet6", 76), ("kaoyan", 46)):
            assert len(window.api.request("papers", params={"exam": exam})["papers"]) == count
        image = next(key for key in window.content.manifest["bank"] if key.startswith("kaoyan-assets/"))
        image_path = window.content.fetch("bank", image, lambda _: None, threading.Event())
        assert image_path.stat().st_size == window.content.manifest["bank"][image]["bytes"]
        app.processEvents()
        assert window.grab().save(str(report / "paper-library.png"))
        initial_key = window.papers.visible_rows[0]["paper_key"]
        assert len(window.papers.visible_rows) == window.papers.PAGE_SIZE
        window.papers.next_page.click()
        assert window.papers.page == 1 and window.papers.visible_rows[0]["paper_key"] != initial_key
        window.papers.previous_page.click()
        assert window.papers.visible_rows[0]["paper_key"] == initial_key
        api = window.api
        paper = next(row for row in window.papers.source if window.content.audio_available(row.get("audio_path")))
        meta = api.request(f"papers/{paper['paper_key']}")
        questions = [q for q in meta["questions"] if q["section"] == "listening"]
        assert len(questions) >= 20 and not list(window.content.cache.rglob("*.m4a"))
        ids = [q["uid"] for q in questions]
        sid = api.request("sessions/redo", "POST", data={"uids": ids, "mode": "redo"})["session_id"]
        dialog = Practice(window, sid)
        dialog.show()
        app.processEvents()
        assert not dialog.detail_button.isEnabled() and dialog.listening
        known = next(q for q in dialog.questions if q.get("has_answer") and q.get("options"))
        dialog.selected = dialog.questions.index(known)
        dialog.refresh_nav()
        answer = api.request(f"questions/{known['uid']}")["answer"]
        incorrect = next(option["key"] for option in known["options"] if option["key"] != answer)
        dialog.set_answer(known["uid"], incorrect)
        dialog.flush()
        assert api.request(f"sessions/{sid}")["session"]["answers"][known["uid"]] == incorrect
        print("Testing media loading and chapter seek.")
        dialog.audio.output.setMuted(True)
        assert dialog.audio.toggle.text() == "下载并播放"
        dialog.audio.play()
        until(app, lambda: dialog.audio.player.duration() > 0 and dialog.audio.passages.count() > 1, 100)
        assert len(list(window.content.cache.rglob("*.m4a"))) == 1
        dialog.audio.player.pause()
        sought = dialog.audio.passages.itemData(1)
        dialog.audio.jump_passage(1)
        until(app, lambda: abs(dialog.audio.player.position() - sought) < 1500)
        assert dialog.grab().save(str(report / "listening.png"))
        dialog.submit_now()
        assert dialog.reviewing and dialog.session["result"]["wrong"] == 1
        assert dialog.detail_button.isEnabled()
        wrong = api.request("review/wrong")["wrong"]
        assert len(wrong) == 1 and wrong[0]["uid"] == known["uid"]
        item = api.request(f"questions/{known['uid']}")
        detail = QuestionDetail(dialog, api, item)
        detail.note.setPlainText("Review in Windows CI")
        detail.toggle_favorite()
        detail.save_note()
        assert api.request(f"questions/{known['uid']}")["favorite"]
        assert api.request(f"questions/{known['uid']}")["note"] == "Review in Windows CI"
        dialog.close()
        full = api.request("sessions", "POST", params={"paper_key": paper["paper_key"]})["session_id"]
        exercise = Practice(window, full)
        exercise.show()
        first_reading = next(i for i, q in enumerate(exercise.questions) if q["section"] == "reading1")
        exercise.selected = first_reading
        exercise.refresh_nav()
        pointer = exercise.material.textCursor()
        pointer.setPosition(0)
        pointer.setPosition(8, QTextCursor.MoveMode.KeepAnchor)
        exercise.material.setTextCursor(pointer)
        exercise.mark()
        assert api.request("marks/all")["marks"]
        exercise.close()
        window.go("review")
        window.review.section.setCurrentIndex(window.review.section.findData("listening"))
        assert len(window.review.rows) == 1
        app.processEvents()
        assert window.grab().save(str(report / "wrong-book.png"))
        window.go("report")
        assert window.report.metrics[0].text() == "76 套" and window.report.coverage.rowCount() > 0
        app.processEvents()
        assert window.grab().save(str(report / "bank-report.png"))
        print("Testing complete passage draws, shuffled option grading, pause/resume and unanswered navigation.")
        verify_passages(window, app, report)
        print("Testing the daily plan, audio loops and dictation, context cards, mock timings and study report.")
        mock_id, mock_limits = verify_study_plans(window, app, report, paper, questions)
        window.go("settings")
        assert [window.preferences.tabs.tabText(i) for i in range(4)] == ["通用", "本地资源", "备份与同步", "关于与更新"]
        window.preferences.theme_choice.setCurrentIndex(1)
        window.preferences.save_general()
        assert read_json(window.settings, {})["dark"] and app.property("cetDarkTheme")
        window.preferences.theme_choice.setCurrentIndex(0)
        window.preferences.save_general()
        app.processEvents()
        assert window.grab().save(str(report / "settings.png"))
        backup = api.request("backup/export")
        saved = next(s for s in backup["sessions"] if s["mode"] == "passage" and s["shuffle_choices"] == s["timer_paused"] == 1)
        api.request("backup/import", "POST", params={"merge": "true"}, data={"data": backup})
        api.request("backup/import", "POST", params={"merge": "false"}, data={"data": backup})
        restored = api.request(f"sessions/{saved['id']}")["session"]
        assert restored["session_key"] == saved["session_key"] and restored["shuffle_choices"] and restored["timer_paused"]
        assert api.request(f"sessions/{mock_id}")["session"]["mock"]["used"] == mock_limits
        assert window.content.audio_path(paper["audio_path"]).is_file()
        print("Verifying interrupted transfers, an unavailable primary release and offline ZIP reading.")
        verify_recovery(window.content, paper["audio_path"], Path(path))
        if len(sys.argv) > 2:
            fixture = Path(sys.argv[2])
            shutil.copytree(window.content.cache, fixture / "content-v1.5.0", dirs_exist_ok=True)
            (fixture / "data").mkdir(parents=True)
            shutil.copyfile(window.content.cache / "seed" / "cet6.db", fixture / "data" / "cet6.db")
            shutil.copyfile(window.content.data / "import-report.json", fixture / "data" / "import-report.json")
        window.close()
        app.processEvents()
        from PySide6.QtTest import QTest
        QTest.qWait(350)
    write_json(report / "flow-check.json", {"windows_qt": True, "cued_audio": True, "offline_words": True,
        "selective_audio": True, "public_release_images": True, "grading": True, "notes_favorites": True,
        "annotations": True, "backup": True, "resumed_transfer": True, "fallback_on_primary_failure": True,
        "offline_zip": True, "complete_passages": True, "stable_shuffle": True, "paused_timer": True,
        "unanswered_navigation": True, "today_review": True, "ab_dictation": True, "context_cards": True,
        "mock_exam": True, "study_report": True, "reference_layouts": True, "paginated_library": True, "settings_tabs": True})
    print("Windows Qt flows passed.")


if __name__ == "__main__":
    main()
