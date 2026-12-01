"""Extract and verify the desktop app's study data on a GitHub runner."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/"
SOURCES = {
    "bank": ("NoAudio", 46603132, "4abb942aa5ea5eedf4674b4e8385759a9c53ac1f3aac59e535e4e007edd49168"),
    "audio": ("WithAudio", 825900729, "56e28651b1a36631ff43a0e22211c47e1a2bf8e1984632087939eafaa820cbd2"),
}
FILENAMES = {"bank": "cet-question-bank-v1.5.0.zip", "audio": "cet-listening-v1.5.0.zip"}
SEED = "CET-Practice/_internal/seed/"
IMAGES = "CET-Practice/_internal/frontend/dist/kaoyan-assets/"
AUDIO = "CET-Practice/resources/"


def copy_and_hash(source, output=None):
    digest = hashlib.sha256()
    for block in iter(lambda: source.read(1 << 20), b""):
        digest.update(block)
        if output is not None:
            output.write(block)
    return digest.hexdigest()


def bank_members(release):
    result = {f"seed/{name}": SEED + name for name in ("cet6.db", "import-report.json")}
    for entry in release.infolist():
        if entry.filename.startswith(IMAGES) and not entry.is_dir():
            result["kaoyan-assets/" + entry.filename[len(IMAGES):]] = entry.filename
    return result


def mirror(collection, destination, audio_catalog):
    edition, length, expected_hash = SOURCES[collection]
    request = Request(ORIGIN + f"CET-Practice-v1.5.0-Windows-x64-{edition}.zip",
                      headers={"User-Agent": "CETPracticeDesktop-Migration"})
    with tempfile.TemporaryFile() as source:
        with urlopen(request, timeout=90) as response:
            actual_hash = copy_and_hash(response, source)
        if source.tell() != length or actual_hash != expected_hash:
            raise ValueError(f"Unexpected upstream {edition} archive")
        index = {}
        with ZipFile(source) as upstream, ZipFile(destination, "w", ZIP_DEFLATED, compresslevel=6) as mirror_zip:
            members = bank_members(upstream) if collection == "bank" else {key: AUDIO + key for key in audio_catalog}
            for key, name in members.items():
                with upstream.open(name) as original, mirror_zip.open(key, "w") as output:
                    checksum = copy_and_hash(original, output)
                info = mirror_zip.getinfo(key)
                if collection == "audio" and (checksum != audio_catalog[key]["sha256"]
                                              or info.file_size != audio_catalog[key]["bytes"]):
                    raise ValueError(f"Audio differs from verified original: {key}")
                index[key] = {"header": info.header_offset, "packed": info.compress_size, "bytes": info.file_size,
                              "method": info.compress_type, "sha256": checksum}
    return index


def create(output):
    catalog = json.loads((ROOT / "native/ListeningCatalog.json").read_text(encoding="utf-8-sig"))
    if len(catalog) != 76:
        raise ValueError("Expected 76 original listening assets")
    manifest = {"archives": {}}
    for collection, filename in FILENAMES.items():
        archive = output / filename
        manifest[collection] = mirror(collection, archive, catalog)
        with archive.open("rb") as stream:
            manifest["archives"][collection] = {"name": filename, "bytes": archive.stat().st_size,
                                                 "sha256": copy_and_hash(stream)}
        print(f"Prepared {collection}: {len(manifest[collection])} files, {archive.stat().st_size} bytes", flush=True)
    (output / "content-index.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


def bind(output, metadata):
    index = output / "content-index.json"
    manifest = json.loads(index.read_text(encoding="utf-8"))
    assets = {entry["name"]: entry for entry in json.loads(metadata.read_text(encoding="utf-8"))["assets"]}
    for archive in manifest["archives"].values():
        uploaded = assets[archive["name"]]
        if uploaded["size"] != archive["bytes"] or uploaded["digest"] != "sha256:" + archive["sha256"]:
            raise ValueError(f"Uploaded asset failed verification: {archive['name']}")
        archive["id"] = uploaded["id"]
    index.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    operation, directory, *rest = sys.argv[1:]
    if operation == "create":
        create(Path(directory))
    elif operation == "bind":
        bind(Path(directory), Path(rest[0]))
    else:
        raise ValueError(f"Unknown operation: {operation}")
