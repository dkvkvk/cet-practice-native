"""Build the same offline Android QA fixtures on Windows and on Actions. No APK inputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WEB = ROOT / "web"
TOOLS = HERE / ".tooling"
FIXTURES = TOOLS / "fixtures"
BANK = "cet-question-bank-v1.5.0.zip"
BANK_SHA = "df22ad30d792bbf79d9b4db9b84a49571b7930663e50cfb380df3834d11e07cc"
RELEASE = "https://github.com/dkvkvk/verba-folio/releases/download/"
PAGES = "https://dkvkvk.github.io/verba-folio/"


def fetch(path, urls, limit, check, offline):
    if path.is_file() and path.stat().st_size <= limit and check(path.read_bytes()):
        return
    if offline:
        raise RuntimeError(f"Fixture missing or incomplete: {path.name}")
    for url in urls:
        try:
            with urlopen(Request(url, headers={"User-Agent": "VerbaFolio-AndroidQA"}), timeout=60) as response:
                content = response.read(limit + 1)
            if len(content) > limit or not check(content):
                raise ValueError("unexpected size, count or checksum")
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(content)
            return
        except (OSError, ValueError) as error:
            print(f"{path.name}: {error}", flush=True)
    raise RuntimeError(f"Could not prepare {path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Use existing verified fixtures only.")
    offline = parser.parse_args().offline
    if not hasattr(sqlite3.Connection, "deserialize"):
        parser.error("Use Python 3.11 or newer with sqlite3.deserialize support.")
    fetch(TOOLS / BANK, [RELEASE + "cet-content-v1.5.0/" + BANK], 29_740_142,
          lambda content: sha256(content).hexdigest() == BANK_SHA, offline)
    subprocess.run([sys.executable, str(ROOT / "scripts/build-web-content.py"), str(TOOLS / BANK),
                    "--web", str(FIXTURES)], check=True)
    catalog = json.loads((HERE / "app/src/main/assets/papers-index.json").read_text("utf-8"))
    index = json.loads((FIXTURES / "content/papers-index.json").read_text("utf-8"))
    if index != [{k: v for k, v in row.items() if k != "audio"} for row in catalog]:
        raise RuntimeError("The bundled paper catalog and the official bank disagree")
    tracks = json.loads((WEB / "listening-manifest.json").read_text("utf-8"))["tracks"]
    sample = next(t for t in tracks.values() if t["filename"] == "cet4-2025-12-set1.m4a")
    fetch(TOOLS / sample["filename"], [PAGES + "content/audio/" + sample["filename"], sample["url"]],
          sample["bytes"], lambda content: sha256(content).hexdigest() == sample["sha256"], offline)
    books = json.loads((WEB / "dicts-catalog.json").read_text("utf-8"))
    for book in books:
        filename = book["id"] + ".json"
        if Path(filename).name != filename or "/" in filename or "\\" in filename:
            raise ValueError("Invalid dictionary file")
        fetch(FIXTURES / "content/dicts" / filename, [PAGES + "content/dicts/" + filename, book["url"]],
              12 * 1024 * 1024, lambda raw: len(json.loads(raw.decode("utf-8-sig"))) == book["length"], offline)
    print(f"Android QA ready: {len(index)} papers, {len(books)} books, one verified M4A")


if __name__ == "__main__":
    main()
