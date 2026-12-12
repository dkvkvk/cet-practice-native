"""Run with --capture to refresh the native Windows preview."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from desktop_main import Window, create_application
from writing_studio import Studio, Figure, check, diff
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QPlainTextEdit
from cloud_sync import decrypt_payload, encrypt_payload, merge_web_records, loaded_web_records

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = "--capture" in sys.argv
if CAPTURE:
    sys.argv.remove("--capture")


class WritingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or create_application()

    def test_signals(self):
        n, goal, report, notes = check("good good good,word. End.", dict(type="writing",exam="cet6"))
        self.assertEqual((n,goal,len(notes)), (5,(150,200),4))
        self.assertIn("2 句",report)
        self.assertEqual(diff("We read","We write"), "We -read +write")

    def test_vector(self):
        v = json.loads((ROOT / "android_native/app/src/test/resources/writing-vector.json").read_text("utf8"))
        payload = decrypt_payload(v["envelope"],v["passphrase"])
        self.assertEqual(payload,v["payload"])
        row = payload["web_records"]["compositions"][0]
        merged = merge_web_records({"compositions":[dict(row,updated_at=1,draft="old")]},payload["web_records"])
        result = decrypt_payload(encrypt_payload(dict(payload,web_records=merged),v["passphrase"]),v["passphrase"])
        self.assertEqual(result["web_records"]["compositions"],[row])

    def test_workshop(self):
        with TemporaryDirectory() as folder:
            window = Window(Path(folder))
            studio = Studio(window)
            self.assertEqual(len(studio.filtered),491)
            studio.start(studio.filtered[0])
            studio.show()
            studio.bank.show()
            studio.editor.setPlainText("An evening study room on campus\n\nA student who finishes a laboratory class at nine often has a simple problem: where can she find a quiet desk and a warm meal?\n\nI propose that our university turn the unused dining room beside the library into an evening study space. It already has tables, lighting and a nearby kitchen. With a small budget, the university could add power outlets and offer a simple supper until ten.\n\nOne practical step would be to run a four-week trial before the final examinations.")
            studio.revise()
            self.app.processEvents()
            if CAPTURE:
                self.assertTrue(studio.grab().save(str(ROOT/"docs/screenshots/windows-writing-studio.png")))
            studio.phrases.itemClicked.emit(studio.phrases.item(0))
            studio.revise()
            studio.tick()
            row = loaded_web_records(window)["compositions"][0]
            self.assertEqual(row["durationSec"],1)
            self.assertTrue(row["draft"].startswith("In recent years, "))
            self.assertEqual(len(row["revisions"]),2)
            def rate():
                dialog = QApplication.activeModalWidget()
                try:
                    for c in dialog.findChildren(QComboBox)[:5]:
                        c.setCurrentIndex(2)
                    next(b for b in dialog.findChildren(QPushButton) if b.text()=="记录自评").click()
                    dialog.findChildren(QPlainTextEdit)[2].setPlainText("补充例子")
                finally:
                    dialog.accept()
            QTimer.singleShot(20,rate)
            studio.review()
            row = loaded_web_records(window)["compositions"][0]
            self.assertEqual(row["selfScore"],10)
            self.assertEqual(row["reflection"],"补充例子")
            studio.refresh()
            studio.status.setCurrentIndex(3)
            self.assertEqual(len(studio.filtered),1)
            task = next(t for t in studio.tasks if t["images"])
            name = task["images"][0].split("/")[-1]
            fixture = ROOT/"android_native/.tooling/fixtures/content/images"/name
            if fixture.is_file():
                target = window.content._target("bank", "kaoyan-assets/"+name)
                target.parent.mkdir(exist_ok=True,parents=True)
                target.write_bytes(fixture.read_bytes())
                studio.start(task)
                figure = studio.findChild(Figure)
                for _ in range(80):
                    QTest.qWait(25)
                    if figure.path:
                        break
                self.assertTrue(figure.path)
                QTimer.singleShot(50,lambda:QApplication.activeModalWidget().accept())
                figure.click()
            studio.close()
            window.close()


if __name__ == "__main__":
    unittest.main()
