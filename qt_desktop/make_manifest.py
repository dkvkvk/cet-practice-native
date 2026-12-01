"""Run on Actions only. Index public release files without packaging exam contents."""
import hashlib
import json
from pathlib import Path
import tempfile
from urllib.request import Request, urlopen
from zipfile import ZipFile

from runtime import ASSETS, INPUTS


def digest(stream):
    value = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1 << 20), b""):
        value.update(chunk)
    return value.hexdigest()


def main():
    audio = json.loads((ASSETS.parent.parent / "native/ListeningCatalog.json").read_text(encoding="utf-8-sig"))
    assert len(audio) == 76
    manifest = {"bank": {}, "audio": audio}
    url, length = INPUTS["bank"]
    with tempfile.TemporaryFile() as archive:
        with urlopen(Request(url, headers={"User-Agent": "CETPracticeDesktop-CI"}), timeout=65) as source:
            for chunk in iter(lambda: source.read(1 << 20), b""):
                archive.write(chunk)
        assert archive.tell() == length
        archive.seek(0)
        assert digest(archive) == "4abb942aa5ea5eedf4674b4e8385759a9c53ac1f3aac59e535e4e007edd49168"
        with ZipFile(archive) as release:
            for member in release.infolist():
                seed = "CET-Practice/_internal/seed/"
                images = "CET-Practice/_internal/frontend/dist/kaoyan-assets/"
                if member.filename in {seed + "cet6.db", seed + "import-report.json"}:
                    key = "seed/" + member.filename[len(seed):]
                elif member.filename.startswith(images) and not member.is_dir():
                    key = "kaoyan-assets/" + member.filename[len(images):]
                else:
                    continue
                with release.open(member) as file:
                    manifest["bank"][key] = {
                        "header": member.header_offset, "packed": member.compress_size,
                        "bytes": member.file_size, "method": member.compress_type, "sha256": digest(file),
                    }
    assert "seed/cet6.db" in manifest["bank"] and "seed/import-report.json" in manifest["bank"]
    (ASSETS / "content-index.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    print(f"Indexed {len(manifest['bank'])} bank resources and {len(audio)} audio files.")


if __name__ == "__main__":
    main()
