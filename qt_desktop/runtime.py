from __future__ import annotations

import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import ssl
import struct
import sys
import threading
from urllib.error import HTTPError
from urllib.parse import quote
import urllib.request
from uuid import uuid4
import zlib
from zipfile import BadZipFile, ZipFile
from esq import LOCAL_ASSET


ASSETS = Path(__file__).resolve().parent / "assets"
CONTENT_RELEASE = "https://github.com/dkvkvk/cet-practice-native/releases/download/cet-content-v1.5.0/"
UPSTREAM_RELEASE = "https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/"
UPSTREAM_ARCHIVES = {
    "bank": {"name": "CET-Practice-v1.5.0-Windows-x64-NoAudio.zip", "bytes": 46603132},
    "audio": {"name": "CET-Practice-v1.5.0-Windows-x64-WithAudio.zip", "bytes": 825900729},
}
EXAMS = {"cet4": "大学英语四级", "cet6": "大学英语六级", "kaoyan": "考研英语", "esq": "我的 ESQ 题库"}
SECTION_NAMES = {
    "listening": "听力", "cloze": "选词填空", "matching": "段落匹配",
    "reading1": "阅读理解", "reading2": "仔细阅读", "writing": "写作", "translation": "翻译",
}


def profile_path():
    root = os.environ.get("CET_PRACTICE_QT_DATA")
    if root:
        return Path(root).resolve()
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CETPracticeQt"


def read_json(path, fallback):
    if not path.exists():
        return fallback
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def exam_of(row):
    key = row.get("paper_key", "")
    return row.get("exam_type") or ("esq" if key.startswith("esq-") else
                                    "kaoyan" if "-kaoyan-" in key else "cet4" if key.startswith("cet4-") else "cet6")


def paper_title(row):
    if row.get("custom_title"):
        return row["custom_title"]
    key = row.get("paper_key", "")
    if "-kaoyan-" in key:
        year, kind = key.split("-kaoyan-")
        return f"{year} 年 · {dict(zip(('1', '2', 'historical'), ('英语一', '英语二', '统考'))).get(kind, kind)}"
    parts = key.removeprefix("cet4-").split("-")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{parts[0]} 年 {int(parts[1])} 月 · 第 {parts[2]} 套"
    return key


def section_title(row):
    section = row.get("section", "")
    if row.get("section_cn"):
        return row["section_cn"]
    if exam_of(row) == "kaoyan":
        return {"cloze": "完形填空", "matching": "新题型", "reading1": "阅读理解"}.get(section, SECTION_NAMES.get(section, section))
    return SECTION_NAMES.get(section, section)


class Cancelled(Exception):
    pass


class SourceUnavailable(Exception):
    pass


def archive_names(collection, key):
    if collection == "audio":
        return key, "CET-Practice/resources/" + key
    prefix = "CET-Practice/_internal/" + ("frontend/dist/" if key.startswith("kaoyan-assets/") else "")
    return key, prefix + key


class Content:
    def __init__(self, profile):
        self.profile = profile
        self.data = profile / "data"
        self.cache = profile / "content-v1.5.0"
        self.database = self.data / "cet6.db"
        self.manifest = read_json(ASSETS / "content-index.json", {"bank": {}, "audio": {}})
        self.upstream = read_json(ASSETS / "upstream-index.json", {})
        self.archive_paths = profile / "content-sources.json"
        self._guard = threading.Lock()

    def bank_download_bytes(self):
        return sum(self.manifest["bank"].get(key, {}).get("packed", 0)
                   for key in ("seed/cet6.db", "seed/import-report.json"))

    def bank_ready(self):
        seed = self.cache / "seed" / "cet6.db"
        report = self.data / "import-report.json"
        entry = self.manifest["bank"].get("seed/cet6.db", {})
        return bool(entry and seed.is_file() and seed.stat().st_size == entry["bytes"]
                    and self.database.is_file() and report.is_file())

    def audio_available(self, key):
        return bool(key and (key.replace("\\", "/") in self.manifest["audio"] or
                             (key.lower().endswith((".mp3", ".m4a", ".ogg", ".wav")) and self.esq_asset(key))))

    def esq_asset(self, key):
        if key and LOCAL_ASSET.fullmatch(key):
            path = self.cache / "audio" / key
            if path.is_file():
                return path
        return None

    def audio_path(self, key):
        if not self.audio_available(key):
            return None
        key = key.replace("\\", "/")
        if LOCAL_ASSET.fullmatch(key):
            return self.esq_asset(key)
        target = self._target("audio", key)
        if target.is_file() and target.stat().st_size == self.manifest["audio"][key]["bytes"]:
            return target
        return None

    def _target(self, collection, key):
        parts = PurePosixPath(key).parts
        if not parts or any(p in {"/", ".", ".."} or "\\" in p or ":" in p for p in parts):
            raise ValueError("内容路径无效")
        return (self.cache / "audio" if collection == "audio" else self.cache).joinpath(*parts)

    def fetch(self, collection, key, progress, stop):
        key = key.replace("\\", "/")
        if key not in self.manifest[collection]:
            raise RuntimeError("发布包中没有这项资料。")
        target = self._target(collection, key)
        asset = self.manifest[collection][key]
        with self._guard:
            if target.is_file() and target.stat().st_size == asset["bytes"]:
                return target
            if stop.is_set():
                raise Cancelled()
            local = read_json(self.archive_paths, {}).get(collection)
            if local:
                try:
                    return self._save_asset(asset, target, self._read_archive(Path(local), collection, key, asset, stop), progress, stop)
                except SourceUnavailable:
                    pass
            candidates = [(CONTENT_RELEASE, self.manifest["archives"][collection], asset)]
            original = self.upstream.get(collection, {}).get(key)
            if original:
                candidates.append((UPSTREAM_RELEASE, UPSTREAM_ARCHIVES[collection], {**asset, **original}))
            error = ""
            for release, archive, indexed in candidates:
                try:
                    return self._save_asset(asset, target, self._read_remote(release, archive, indexed, stop), progress, stop)
                except (SourceUnavailable, zlib.error) as problem:
                    error = str(problem)
            raise SourceUnavailable(f"暂时无法获取资料。{error} 可重试，或选择本地素材包。")

    def use_local_archive(self, path):
        sources = read_json(self.archive_paths, {})
        recognized = []
        with ZipFile(path) as archive:
            bank = self.manifest["bank"]
            audio = self.manifest["audio"]
            if bank and all(self._member(archive, "bank", key, bank[key]) for key in ("seed/cet6.db", "seed/import-report.json")):
                recognized.append("bank")
            if any(self._member(archive, "audio", key, asset) for key, asset in audio.items()):
                recognized.append("audio")
        if not recognized:
            raise ValueError("这个 ZIP 未包含当前版本的题库或听力。")
        sources.update(dict.fromkeys(recognized, str(path.resolve())))
        write_json(self.archive_paths, sources)
        return recognized

    @staticmethod
    def _member(archive, collection, key, asset):
        for name in archive_names(collection, key):
            try:
                member = archive.getinfo(name)
            except KeyError:
                continue
            if member.file_size == asset["bytes"]:
                return member
        return None

    def _read_archive(self, path, collection, key, asset, stop):
        try:
            with ZipFile(path) as archive:
                member = self._member(archive, collection, key, asset)
                if member is None:
                    raise SourceUnavailable("本地素材包缺少匹配的资料。")
                with archive.open(member) as source:
                    for chunk in iter(lambda: source.read(65536), b""):
                        if stop.is_set():
                            raise Cancelled()
                        yield chunk
        except (OSError, BadZipFile, RuntimeError, NotImplementedError, zlib.error):
            raise SourceUnavailable("无法读取本地素材包。") from None

    def _range(self, release, archive, start, count):
        total = archive["bytes"]
        stop = start + count - 1
        if not 0 <= start <= stop < total:
            raise ValueError("内容索引超出发布包边界")
        filename = quote(archive["name"], safe="")
        request = urllib.request.Request(release + filename + f"?cet_range={start}", headers={
            "Range": f"bytes={start}-{stop}", "User-Agent": "CETPracticeDesktop/2.0.3",
            "Accept-Encoding": "identity",
        })
        try:
            connection = urllib.request.urlopen(request, timeout=15, context=ssl.create_default_context())
        except HTTPError as error:
            error.close()
            if error.code in {408, 429, 500, 502, 503, 504}:
                raise OSError(f"GitHub 暂时无法响应（{error.code}）。") from None
            raise SourceUnavailable(f"GitHub 下载失败（{error.code}）。") from None
        if (connection.status != 206 or connection.headers.get("Content-Range") != f"bytes {start}-{stop}/{total}"
                or connection.headers.get("Content-Length") not in {None, str(count)}):
            connection.close()
            raise SourceUnavailable("服务器未返回所需的资料片段。")
        return connection

    def _transfer(self, release, archive, start, count, stop):
        received = 0
        retries = 0
        while received < count:
            if stop.is_set():
                raise Cancelled()
            try:
                with self._range(release, archive, start + received, count - received) as response:
                    while received < count:
                        if stop.is_set():
                            raise Cancelled()
                        chunk = response.read(min(65536, count - received))
                        if not chunk:
                            raise OSError("Connection ended before the requested range was received")
                        received += len(chunk)
                        yield chunk
            except (OSError, HTTPException):
                if retries >= 2:
                    raise SourceUnavailable("连接中断，已尝试续传。") from None
                retries += 1
                if stop.wait(retries * 0.5):
                    raise Cancelled()

    def _read_remote(self, release, archive, asset, stop):
        header = b"".join(self._transfer(release, archive, asset["header"], 30, stop))
        if len(header) != 30 or header[:4] != b"PK\x03\x04":
            raise SourceUnavailable("发布包与内容索引不一致。")
        flags, method = struct.unpack_from("<HH", header, 6)
        name, extra = struct.unpack_from("<HH", header, 26)
        if flags & 1 or method != asset["method"] or method not in {0, 8}:
            raise SourceUnavailable("发布资料的压缩格式已变化。")
        decoder = zlib.decompressobj(-15) if method == 8 else None
        written = 0
        for chunk in self._transfer(release, archive, asset["header"] + 30 + name + extra, asset["packed"], stop):
            data = decoder.decompress(chunk, asset["bytes"] - written + 1) if decoder else chunk
            written += len(data)
            if written > asset["bytes"] or (decoder and decoder.unconsumed_tail):
                raise SourceUnavailable("解包大小超出预期。")
            yield data
        if decoder and not decoder.eof:
            raise SourceUnavailable("压缩数据未接收完整。")

    @staticmethod
    def _save_asset(asset, target, chunks, progress, stop):
        hasher = hashlib.sha256()
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + "." + uuid4().hex + ".partial")
        try:
            written = 0
            last_percent = -1
            with temp.open("wb") as out:
                for data in chunks:
                    written += len(data)
                    if written > asset["bytes"]:
                        raise SourceUnavailable("素材大小超出预期。")
                    out.write(data)
                    hasher.update(data)
                    percent = int(100 * written / asset["bytes"])
                    if percent != last_percent:
                        last_percent = percent
                        progress(percent)
            if stop.is_set():
                raise Cancelled()
            if written != asset["bytes"] or hasher.hexdigest() != asset["sha256"]:
                raise SourceUnavailable("素材未通过完整性校验。")
            temp.replace(target)
            return target
        finally:
            temp.unlink(missing_ok=True)

    def prepare_bank(self, progress, stop):
        seed = self.fetch("bank", "seed/cet6.db", progress, stop)
        report = self.fetch("bank", "seed/import-report.json", lambda _: None, stop)
        self.data.mkdir(parents=True, exist_ok=True)
        for source, target in [(seed, self.database), (report, self.data / "import-report.json")]:
            if not target.exists():
                temp = target.with_name(target.name + ".installing")
                try:
                    shutil.copyfile(source, temp)
                    temp.replace(target)
                finally:
                    temp.unlink(missing_ok=True)
        return seed


class StudyAPI:
    """Use the upstream API in process, with no web server or browser runtime."""

    def __init__(self, content):
        self.content = content
        self.client = None
        self.public_ready = False

    def start(self, allow_empty=False):
        public_ready = self.content.bank_ready()
        if not public_ready and not allow_empty:
            raise RuntimeError("请先下载题库。")
        if self.client is not None and (self.public_ready or not public_ready):
            return
        os.environ.update({
            "CET6_PROJECT_DIR": str(self.content.profile),
            "CET6_DB_PATH": str(self.content.database),
            "CET6_FRONTEND_DIST": str(self.content.profile / ".unused-ui"),
            "CET_RESOURCE_ROOT": str(self.content.cache / "audio"),
            "CET_AUDIO_EDITION": "WithAudio",
        })
        if public_ready:
            os.environ["CET6_SEED_DB"] = str(self.content.cache / "seed" / "cet6.db")
        else:
            os.environ.pop("CET6_SEED_DB", None)
        if not getattr(sys, "frozen", False) and self.client is None:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
        from app import main
        from fastapi.testclient import TestClient
        # The in-process client is used without a lifespan context, including seed refreshes.
        main.initialize_database()
        if self.client is None:
            self.client = TestClient(main.app)
        self.public_ready = public_ready

    def import_esq(self, package, stop):
        self.start(allow_empty=True)
        from app import db
        return package.install(db, self.content.cache / "audio", stop)

    def request(self, route, method="GET", params=None, data=None):
        if self.client is None:
            raise RuntimeError("题库尚未就绪。")
        response = self.client.request(method, "/api/" + route, params=params, json=data)
        payload = response.json()
        if response.is_error:
            detail = payload.get("detail", "")
            if isinstance(detail, list):
                detail = "\n".join(str(e.get("msg", "")) for e in detail)
            raise RuntimeError(detail or f"操作失败 ({response.status_code})")
        return payload

    def close(self):
        if self.client:
            self.client.close()
