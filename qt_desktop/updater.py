"""Check the public desktop release and verify an installer before opening it."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import re
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

import httpx

from runtime import Cancelled


VERSION = "3.2.0"
REPOSITORY = "dkvkvk/cet-practice-native"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
LATEST_URL = f"{RELEASES}/latest"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
HOSTS = {"github.com", "api.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
MAX_INSTALLER = 256 * 1024 * 1024
REQUEST_HEADERS = {"Accept-Encoding": "identity", "User-Agent": "CET-Practice-Desktop"}


class UpdateHTTPError(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"GitHub 更新服务返回 HTTP {status}。")


@dataclass(frozen=True)
class Update:
    version: str
    filename: str
    url: str
    size: int
    digest: str


def version_key(value):
    parts = re.fullmatch(r"(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})", value, re.ASCII)
    if not parts:
        raise RuntimeError("GitHub 发布版本格式无效。")
    return tuple(map(int, parts.groups()))


def installer_name(version):
    return f"CET-Practice-Setup-{version}-win-x64.exe"


def release_update(data, current=VERSION):
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v") or data.get("draft") or data.get("prerelease"):
        raise RuntimeError("GitHub 没有返回有效的正式版本。")
    version = tag[1:]
    if version_key(version) <= version_key(current):
        return None
    filename = installer_name(version)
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


@contextmanager
def release_response(client, url, stop, *, method="GET", headers=None, ok_statuses=(200,)):
    extra = {**REQUEST_HEADERS, **(headers or {})}
    for _ in range(5):
        trusted_url(url)
        if stop.is_set():
            raise Cancelled()
        with client.stream(method, url, headers=extra) as response:
            redirect = response.headers.get("Location")
            if response.is_redirect and redirect:
                url = urljoin(url, redirect)
                continue
            if response.status_code not in ok_statuses:
                raise UpdateHTTPError(response.status_code)
            yield response
            return
    raise RuntimeError("GitHub 更新重定向次数超出限制。")


def response_bytes(client, url, limit, progress, stop):
    with release_response(client, url, stop) as response:
        received = 0
        for chunk in response.iter_bytes(65536):
            if stop.is_set():
                raise Cancelled()
            received += len(chunk)
            if received > limit:
                raise RuntimeError("更新文件超出预期大小。")
            progress(int(received * 100 / limit))
            yield chunk


def web_release_update(client, stop, current):
    # The public latest-release redirect works independently of the REST API rate limit.
    if stop.is_set():
        raise Cancelled()
    with client.stream("GET", LATEST_URL, headers=REQUEST_HEADERS) as response:
        redirect = response.headers.get("Location")
        prefix = f"{RELEASES}/tag/v"
        location = urljoin(LATEST_URL, redirect) if response.is_redirect and redirect else ""
        if not location.startswith(prefix):
            if response.status_code >= 400:
                raise UpdateHTTPError(response.status_code)
            raise RuntimeError("GitHub 发布页未返回本项目的正式版地址。")
        version = location[len(prefix):]
    if version_key(version) <= version_key(current):
        return None

    filename = installer_name(version)
    asset_root = f"{RELEASES}/download/v{version}"
    url = f"{asset_root}/{filename}"
    manifest = b"".join(response_bytes(client, f"{asset_root}/SHA256SUMS.txt", 65536, lambda _: None, stop))
    try:
        pattern = re.compile(rf"([a-fA-F0-9]{{64}}) [ *]{re.escape(filename)}")
        matches = [entry[1].lower() for line in manifest.decode("ascii").splitlines() if (entry := pattern.fullmatch(line))]
    except UnicodeDecodeError:
        matches = []
    if len(matches) != 1:
        raise RuntimeError("正式版缺少对应安装包的 SHA-256 校验值。")
    with release_response(client, url, stop, method="HEAD") as response:
        length = response.headers.get("Content-Length", "")
    if not re.fullmatch(r"[0-9]{1,9}", length) or not 0 < int(length) <= MAX_INSTALLER:
        raise RuntimeError("无法从 GitHub 发布页确认 Windows 安装包大小。")
    return Update(version, filename, url, int(length), matches[0])


def check_update(stop, transport=None, *, current=VERSION):
    with httpx.Client(timeout=20, transport=transport) as client:
        try:
            data = b"".join(response_bytes(client, API_URL, 1024 * 1024, lambda _: None, stop))
        except UpdateHTTPError as error:
            if error.status not in {403, 429}:
                raise
        except httpx.RequestError:
            pass
        else:
            return release_update(json.loads(data), current)
        try:
            return web_release_update(client, stop, current)
        except httpx.RequestError as error:
            raise RuntimeError("暂时无法连接 GitHub 发布页，可点击「打开 Releases」查看正式版。") from error
        except RuntimeError as error:
            raise RuntimeError(f"{error} 可点击「打开 Releases」查看正式版。") from error


def fetch_installer(update, directory, progress, stop, transport=None):
    expected = f"{RELEASES}/download/v{update.version}/{update.filename}"
    if update.url != expected or update.filename != installer_name(update.version):
        raise RuntimeError("更新安装包路径无效。")
    version_key(update.version)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / update.filename
    temp = directory / f".{uuid4().hex}.partial"
    digest = hashlib.sha256()
    consumed = 0
    try:
        with temp.open("wb") as out:
            for attempt in range(4):
                if stop.is_set():
                    raise Cancelled()
                req_headers = {"Range": f"bytes={consumed}-"} if consumed > 0 else None
                ok_statuses = (200, 206) if consumed > 0 else (200,)
                try:
                    with httpx.Client(timeout=45, transport=transport) as client:
                        with release_response(client, update.url, stop, headers=req_headers, ok_statuses=ok_statuses) as response:
                            if consumed > 0:
                                content_range = response.headers.get("Content-Range", "")
                                if response.status_code != 206 or not content_range.startswith(f"bytes {consumed}-"):
                                    out.seek(0)
                                    out.truncate(0)
                                    consumed = 0
                                    digest = hashlib.sha256()
                            for block in response.iter_bytes(16384):
                                if stop.is_set():
                                    raise Cancelled()
                                if not consumed and block[:2] != b"MZ":
                                    raise RuntimeError("下载的文件不是 Windows 安装程序。")
                                consumed += len(block)
                                if consumed > update.size:
                                    raise RuntimeError("更新文件超出预期大小。")
                                digest.update(block)
                                out.write(block)
                                progress(int(consumed * 100 / update.size))
                    break
                except (httpx.RequestError, httpx.StreamError, OSError) as error:
                    if attempt == 3:
                        raise RuntimeError("下载过程中网络连接中断，请重试「下载更新」或点击「打开 Releases」用浏览器下载。") from error
                    if stop.wait(1.0 * (attempt + 1)):
                        raise Cancelled()
        if consumed != update.size or digest.hexdigest() != update.digest:
            raise RuntimeError("安装包未通过大小和 SHA-256 校验。")
        if stop.is_set():
            raise Cancelled()
        temp.replace(target)
        return target
    finally:
        temp.unlink(missing_ok=True)
