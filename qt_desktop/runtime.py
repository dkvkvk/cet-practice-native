from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import ssl
import struct
import subprocess
import sys
import threading
from urllib.error import HTTPError
from urllib.parse import urlsplit
import urllib.request
from uuid import uuid4
import zlib


ASSETS = Path(__file__).resolve().parent / "assets"
ASSET_API = "https://api.github.com/repos/dkvkvk/cet-practice-native/releases/assets/"
EXAMS = {"cet4": "大学英语四级", "cet6": "大学英语六级", "kaoyan": "考研英语"}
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
    return row.get("exam_type") or ("kaoyan" if "-kaoyan-" in key else "cet4" if key.startswith("cet4-") else "cet6")


def paper_title(row):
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


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def github_token():
    token = os.environ.get("CET_QT_GITHUB_TOKEN")
    if token:
        return token
    cli = shutil.which("gh")
    if cli:
        try:
            session = subprocess.run([cli, "auth", "token", "--hostname", "github.com"], capture_output=True,
                                     text=True, timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                     env={**os.environ, "GH_PROMPT_DISABLED": "1"})
            if session.returncode == 0 and session.stdout.strip():
                return session.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    raise RuntimeError("资料在私有仓库。请安装 GitHub CLI，并用有仓库权限的账号运行 gh auth login，然后重试。")


class Content:
    def __init__(self, profile):
        self.profile = profile
        self.data = profile / "data"
        self.cache = profile / "content-v1.5.0"
        self.database = self.data / "cet6.db"
        self.manifest = read_json(ASSETS / "content-index.json", {"bank": {}, "audio": {}})
        self._guard = threading.Lock()
        self._signed_urls = {}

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
        return bool(key and key.replace("\\", "/") in self.manifest["audio"])

    def audio_path(self, key):
        if not self.audio_available(key):
            return None
        key = key.replace("\\", "/")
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
            return self._download(collection, asset, target, progress, stop)

    def _range(self, collection, start, count):
        archive = self.manifest["archives"][collection]
        total = archive["bytes"]
        stop = start + count - 1
        if not 0 <= start <= stop < total:
            raise ValueError("内容索引超出发布包边界")
        headers = {
            "Range": f"bytes={start}-{stop}", "User-Agent": "CETPracticeDesktop/2.0.1",
            "Accept-Encoding": "identity",
        }
        opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        url = self._signed_urls.get(collection)
        if url:
            try:
                connection = self._open_asset(opener, url, start, headers)
            except HTTPError as error:
                error.close()
                if error.code not in {401, 403, 404}:
                    raise RuntimeError(f"GitHub 素材下载失败（{error.code}）。") from None
                self._signed_urls.pop(collection, None)
                url = None
        if not url:
            connection = self._open_private_archive(opener, collection, archive["id"], start, headers)
        if (connection.status != 206 or connection.headers.get("Content-Range") != f"bytes {start}-{stop}/{total}"
                or connection.headers.get("Content-Length") not in {None, str(count)}):
            connection.close()
            raise RuntimeError("GitHub 暂未返回所需的资料片段，请稍后重试。")
        return connection

    @staticmethod
    def _open_asset(opener, url, start, headers):
        # Include the offset in the CDN URL so each range has its own cache key.
        separator = "&" if "?" in url else "?"
        return opener.open(urllib.request.Request(f"{url}{separator}cet_range={start}", headers=headers), timeout=25)

    def _open_private_archive(self, opener, collection, asset_id, start, headers):
        request = urllib.request.Request(ASSET_API + str(asset_id), headers={**headers,
            "Accept": "application/octet-stream", "Authorization": "Bearer " + github_token(),
            "X-GitHub-Api-Version": "2022-11-28",
        })
        try:
            return opener.open(request, timeout=25)
        except HTTPError as error:
            error.close()
            if error.code != 302:
                if error.code in {401, 403, 404}:
                    raise RuntimeError("无法访问私有素材仓库。请确认 GitHub CLI 已登录且账号有仓库权限。") from None
                raise RuntimeError(f"GitHub 素材下载失败（{error.code}）。") from None
            url = error.headers.get("Location", "")
        address = urlsplit(url)
        if address.scheme != "https" or address.netloc not in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}:
            raise RuntimeError("GitHub 素材下载地址无效。")
        try:
            connection = self._open_asset(opener, url, start, headers)
        except HTTPError as error:
            error.close()
            raise RuntimeError(f"GitHub 素材下载失败（{error.code}）。") from None
        self._signed_urls[collection] = url
        return connection

    def _download(self, collection, asset, target, progress, stop):
        with self._range(collection, asset["header"], 30) as response:
            header = response.read(30)
        if len(header) != 30 or header[:4] != b"PK\x03\x04":
            raise RuntimeError("发布包与内容索引不一致。")
        flags, method = struct.unpack_from("<HH", header, 6)
        name, extra = struct.unpack_from("<HH", header, 26)
        if flags & 1 or method != asset["method"] or method not in {0, 8}:
            raise RuntimeError("发布资料的压缩格式已变化。")
        decoder = zlib.decompressobj(-15) if method == 8 else None
        hasher = hashlib.sha256()
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + "." + uuid4().hex + ".partial")
        try:
            written = 0
            received = 0
            last_percent = -1
            with self._range(collection, asset["header"] + 30 + name + extra, asset["packed"]) as response, temp.open("wb") as out:
                while received < asset["packed"]:
                    if stop.is_set():
                        raise Cancelled()
                    chunk = response.read(min(65536, asset["packed"] - received))
                    if not chunk:
                        break
                    received += len(chunk)
                    data = decoder.decompress(chunk, asset["bytes"] - written + 1) if decoder else chunk
                    written += len(data)
                    if written > asset["bytes"] or (decoder and decoder.unconsumed_tail):
                        raise RuntimeError("解包大小超出预期。")
                    out.write(data)
                    hasher.update(data)
                    percent = int(100 * received / asset["packed"])
                    if percent != last_percent:
                        last_percent = percent
                        progress(percent)
            if stop.is_set():
                raise Cancelled()
            if (received != asset["packed"] or written != asset["bytes"] or hasher.hexdigest() != asset["sha256"]
                    or (decoder and not decoder.eof)):
                raise RuntimeError("下载文件未通过完整性校验，请重试。")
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

    def start(self):
        if self.client is not None:
            return
        if not self.content.bank_ready():
            raise RuntimeError("请先下载题库。")
        os.environ.update({
            "CET6_PROJECT_DIR": str(self.content.profile),
            "CET6_DB_PATH": str(self.content.database),
            "CET6_SEED_DB": str(self.content.cache / "seed" / "cet6.db"),
            "CET6_FRONTEND_DIST": str(self.content.profile / ".unused-ui"),
            "CET_RESOURCE_ROOT": str(self.content.cache / "audio"),
            "CET_AUDIO_EDITION": "WithAudio",
        })
        if not getattr(sys, "frozen", False):
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
        from app import main
        from fastapi.testclient import TestClient
        main.startup()
        self.client = TestClient(main.app)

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
