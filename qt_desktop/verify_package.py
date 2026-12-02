"""Lightweight installed-program check. It uses a disposable profile and no network."""
from pathlib import Path
import os
import tempfile
import time


def verify(application, output):
    from desktop_main import Window
    from runtime import ASSETS, write_json
    from PySide6.QtGui import QRawFont

    output = Path(output)
    application.setQuitOnLastWindowClosed(False)
    ui_font = QRawFont.fromFont(application.font())
    assert ui_font.isValid() and ui_font.supportsCharacter(ord("研")), application.font().family()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cet-installed-check-") as temporary:
        window = Window(Path(temporary))
        window.resize(1280, 808)
        window.show()
        application.processEvents()
        assert not window.content.bank_ready() and window.api.client is None
        assert len(window.book.items) >= 60 and window.papers.download.isEnabled()
        assert window.current == "today" and window.today.actions[0].isEnabled()
        assert 20 * 1024**2 <= window.content.bank_download_bytes() <= 26 * 1024**2
        assert all(item["id"] > 0 for item in window.content.manifest["archives"].values())
        assert all(window.content.upstream[group].keys() == window.content.manifest[group].keys()
                   for group in ("bank", "audio"))
        assert not any(path.suffix.lower() in {".db", ".mp3", ".m4a"} for path in ASSETS.rglob("*"))
        assert window.grab().save(str(output / "installed-home.png"))
        window.go("words")
        application.processEvents()
        assert window.words.reveal.isEnabled()
        window.words.show_meaning()
        assert window.words.known.isEnabled()
        assert window.grab().save(str(output / "installed-vocabulary.png"))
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
        "exam_bank_inside_installer": False, "audio_inside_installer": False, "headphone_illustration": True,
        "installed_backend_and_player": bool(fixture), "chinese_font": application.font().family()})
    return 0
