"""Lightweight installed-program check. It uses a disposable profile and no network."""
from pathlib import Path
import tempfile


def verify(application, output):
    from desktop_main import Window
    from runtime import ASSETS, write_json

    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cet-installed-check-") as temporary:
        window = Window(Path(temporary))
        window.resize(1280, 808)
        window.show()
        application.processEvents()
        assert not window.content.bank_ready() and window.api.client is None
        assert len(window.book.items) >= 60 and window.papers.download.isEnabled()
        assert window.content.manifest["bank"]["seed/cet6.db"]["packed"] == 23895962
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
    write_json(output / "installed-check.json", {"native": "PySide6 Qt Widgets", "offline_words": True,
        "exam_bank_inside_installer": False, "audio_inside_installer": False, "headphone_illustration": True})
    return 0
