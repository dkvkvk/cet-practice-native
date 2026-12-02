"""Check the public desktop release and verify an installer before opening it."""
from dataclasses import dataclass
import hashlib
import json
import re
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

import httpx

from runtime import Cancelled


VERSION = "2.2.0"
REPOSITORY = "dkvkvk/cet-practice-native"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
HOSTS = {"github.com", "api.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
MAX_INSTALLER = 256 * 1024 * 1024


@dataclass(frozen=True)
class Update:
    version: str
    filename: str
    url: str
    size: int
    digest: str


def version_key(value):
    parts = re.fullmatch(r"(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})", value)
    if not parts:
        raise RuntimeError("GitHub 发布版本格式无效。")
    return tuple(map(int, parts.groups()))


def release_update(data, current=VERSION):
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v") or data.get("draft") or data.get("prerelease"):
        raise RuntimeError("GitHub 没有返回有效的正式版本。")
    version = tag[1:]
    if version_key(version) <= version_key(current):
        return None
    filename = f"CET-Practice-Setup-{version}-win-x64.exe"
    url = f"{RELEASES}/download/{tag}/{filename}"
    for asset in data.get("assets", []):
        if asset.get("name") != filename:
            continue
        size, digest = asset.get("size"), asset.get("digest") or ""
        if (asset.get("state") != "uploaded" or asset.get("browser_download_url") != url
                or type(size) is not int or not 0 < size <= MAX_INSTALLER
                or not re.fullmatch(r"sha256:[a-fA-F0-9]{64}", digest)):
            break
        return Update(version, filename, url, size, digest[7:].lower())
    raise RuntimeError("新版缺少可验证的 Windows 安装包。")


def trusted_url(url):
    value = urlsplit(url)
    if (value.scheme != "https" or value.netloc not in HOSTS or value.fragment):
        raise RuntimeError("更新下载地址不属于 GitHub 官方发布服务。")


def response_bytes(client, url, limit, progress, stop):
    for _ in range(5):
        trusted_url(url)
        if stop.is_set():
            raise Cancelled()
        with client.stream("GET", url, headers={"Accept-Encoding": "identity",
                           "User-Agent": "CET-Practice-Desktop"}) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers.get("Location", ""))
                continue
            if response.status_code != 200:
                raise RuntimeError(f"GitHub 更新服务返回 HTTP {response.status_code}。")
            received = 0
            for chunk in response.iter_bytes(65536):
                if stop.is_set():
                    raise Cancelled()
                received += len(chunk)
                if received > limit:
                    raise RuntimeError("更新文件超出预期大小。")
                progress(int(received * 100 / limit))
                yield chunk
            return
    raise RuntimeError("GitHub 更新重定向次数超出限制。")


def check_update(stop, transport=None):
    with httpx.Client(timeout=20, transport=transport) as client:
        data = b"".join(response_bytes(client, API_URL, 1024 * 1024, lambda _: None, stop))
    return release_update(json.loads(data))


def fetch_installer(update, directory, progress, stop, transport=None):
    expected = f"{RELEASES}/download/v{update.version}/{update.filename}"
    if update.url != expected or update.filename != f"CET-Practice-Setup-{update.version}-win-x64.exe":
        raise RuntimeError("更新安装包路径无效。")
    version_key(update.version)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / update.filename
    temp = directory / f".{uuid4().hex}.partial"
    digest = hashlib.sha256()
    try:
        with httpx.Client(timeout=30, transport=transport) as client, temp.open("wb") as out:
            consumed = 0
            for block in response_bytes(client, update.url, update.size, progress, stop):
                if not consumed and block[:2] != b"MZ":
                    raise RuntimeError("下载的文件不是 Windows 安装程序。")
                consumed += len(block)
                digest.update(block)
                out.write(block)
        if consumed != update.size or digest.hexdigest() != update.digest:
            raise RuntimeError("安装包未通过大小和 SHA-256 校验。")
        if stop.is_set():
            raise Cancelled()
        temp.replace(target)
        return target
    finally:
        temp.unlink(missing_ok=True)
