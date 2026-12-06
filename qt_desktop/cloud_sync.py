"""Bidirectional cloud storage and backup format shared with the Web Edition."""
import base64
import hashlib
import json
import math
import os
import re
import time
from datetime import datetime
from urllib.parse import quote, urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from lan import FORMAT as LAN_FORMAT, current_snapshot, merge_snapshot, unpack
from runtime import read_json, write_json
from study_tools import read_json_document
from updater import VERSION
from vocab_dicts import normalize_tags
from vocab_study import check_sync_study, merge_study, normalize_study

GITHUB_API = "https://api.github.com"
SYNC_FORMAT = "verba-folio-sync-1"
DEFAULT_GIST_FILE = "verba-folio-sync.json"
DEFAULT_REPO_PATH = "verba-folio-sync.json"
DEFAULT_GIST_DESC = "Verba Folio Cloud Sync (素笺研习云端同步)"
PAGES_URL = "https://dkvkvk.github.io/cet-practice-native/"
MAX_CLOUD_BYTES = 9 * 1024 * 1024
MAX_BACKUP_BYTES = 32 * 1024 * 1024
NATIVE_TABLES = ("sessions", "wrong_book", "favorites", "notes", "text_marks", "manual_fixes")

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _headers(token):
    clean = str(token or "").strip()
    if not clean:
        raise RuntimeError("请先填写 GitHub Personal Access Token。")
    return {
        "Authorization": f"Bearer {clean}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": f"VerbaFolio/{VERSION}",
    }


def _raise_api_error(response, context="GitHub API"):
    if response.status_code < 400:
        return
    try:
        detail = response.json().get("message") or response.text
    except Exception:
        detail = response.text
    if response.status_code == 401:
        raise RuntimeError("GitHub Token 无效或已过期，请重新生成（需 gist 或 repo 权限）。")
    if response.status_code == 403:
        raise RuntimeError(f"GitHub 权限不足或触发限流（403）：{detail}")
    if response.status_code == 404:
        raise RuntimeError(f"未找到指定的同步目标（404）：{detail}")
    raise RuntimeError(f"{context} 请求失败（{response.status_code}）：{detail}")


def _validate_repo(repo):
    clean = str(repo or "").strip().strip("/")
    if not _REPO_RE.match(clean):
        raise ValueError("私有仓库格式应为 owner/repo（例如 alice/my-study-sync）。")
    return clean


def _encode_repo_path(path):
    clean = str(path or DEFAULT_REPO_PATH).strip().lstrip("/") or DEFAULT_REPO_PATH
    return "/".join(quote(part, safe="") for part in clean.split("/") if part)


def verify_token(token, *, api_base=GITHUB_API, client=None):
    """Verify GitHub Token and return basic user identity dict."""
    headers = _headers(token)
    owns = client is None
    session = client or httpx.Client(timeout=20.0)
    try:
        resp = session.get(f"{api_base.rstrip('/')}/user", headers=headers)
        _raise_api_error(resp, "验证 GitHub 身份")
        data = resp.json()
        return {
            "login": str(data.get("login") or ""),
            "name": str(data.get("name") or data.get("login") or ""),
            "html_url": str(data.get("html_url") or ""),
        }
    finally:
        if owns:
            session.close()


def _parse_sync_json(raw_text):
    if not raw_text or not str(raw_text).strip():
        return None
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError:
        raise ValueError("云端同步文件不是有效的 JSON。") from None
    if not isinstance(data, dict):
        raise ValueError("云端同步数据格式无效。")
    return data


def _serialize_payload(payload, *, max_bytes=MAX_CLOUD_BYTES):
    study = payload.get("snapshot", {}).get("vocab_study")
    if study is not None:
        check_sync_study(study)
    for row in payload.get("snapshot", {}).get("vocabulary", []):
        if "tags" in row:
            normalize_tags(row["tags"], strict=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(text.encode("utf-8")) > max_bytes:
        raise ValueError("云端同步文件超过 9 MiB，请使用文件备份。" if max_bytes == MAX_CLOUD_BYTES else "备份文件超过 32 MiB。")
    return text


ENCRYPTED_FORMAT = "verba-folio-encrypted-1"
KDF = "PBKDF2-SHA256"
ITERATIONS = 210000
CIPHER = "AES-256-GCM"


def _sync_key(passphrase, salt):
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, ITERATIONS, dklen=32)


def encrypt_payload(payload, passphrase, *, max_bytes=MAX_CLOUD_BYTES):
    if not passphrase:
        return payload
    clear = _serialize_payload(payload, max_bytes=max_bytes).encode("utf-8")
    salt, iv = os.urandom(16), os.urandom(12)
    ciphertext = AESGCM(_sync_key(passphrase, salt)).encrypt(iv, clear, None)
    envelope = {"format": ENCRYPTED_FORMAT, "version": 1, "kdf": KDF, "iterations": ITERATIONS,
                "salt": base64.b64encode(salt).decode("ascii"), "cipher": CIPHER,
                "iv": base64.b64encode(iv).decode("ascii"), "ciphertext": base64.b64encode(ciphertext).decode("ascii")}
    _serialize_payload(envelope, max_bytes=max_bytes)
    return envelope


def decrypt_payload(payload, passphrase, *, max_bytes=MAX_CLOUD_BYTES):
    if not isinstance(payload, dict) or payload.get("format") != ENCRYPTED_FORMAT:
        return payload
    if not passphrase:
        raise ValueError("云端档案已加密，请填写同步口令。")
    invalid = "云端加密信封格式无效或版本不受支持。"
    version, iterations = payload.get("version"), payload.get("iterations")
    if (type(version) not in (int, float) or version != 1 or payload.get("kdf") != KDF
            or type(iterations) not in (int, float) or iterations != ITERATIONS or payload.get("cipher") != CIPHER):
        raise ValueError(invalid)

    def decode(name, maximum):
        value = payload.get(name)
        if not isinstance(value, str) or len(value) > maximum:
            raise ValueError(invalid)
        try:
            data = base64.b64decode(value, validate=True)
        except ValueError:
            raise ValueError(invalid) from None
        if base64.b64encode(data).decode("ascii") != value:
            raise ValueError(invalid)
        return data

    salt, iv, ciphertext = decode("salt", 24), decode("iv", 16), decode("ciphertext", max_bytes)
    if len(salt) != 16 or len(iv) != 12 or len(ciphertext) < 16:
        raise ValueError(invalid)
    try:
        clear = AESGCM(_sync_key(passphrase, salt)).decrypt(iv, ciphertext, None)
    except InvalidTag:
        raise ValueError("同步口令错误，或云端加密档案已损坏。") from None
    try:
        decoded = _parse_sync_json(clear.decode("utf-8"))
    except ValueError:
        raise ValueError(invalid) from None
    if not decoded or decoded.get("format") == ENCRYPTED_FORMAT:
        raise ValueError(invalid)
    return decoded


def _read_gist_content(gist_obj, filename, headers, session):
    files = gist_obj.get("files") or {}
    entry = files.get(filename)
    if not entry:
        return None
    if entry.get("truncated") and entry.get("raw_url"):
        raw = session.get(entry["raw_url"], headers=headers)
        _raise_api_error(raw, "读取 Gist 大文件")
        return _parse_sync_json(raw.text)
    return _parse_sync_json(entry.get("content", ""))


def find_sync_gist(token, *, gist_id="", filename=DEFAULT_GIST_FILE, api_base=GITHUB_API, client=None):
    """Locate an existing sync Gist by explicit ID or filename."""
    headers = _headers(token)
    base = api_base.rstrip("/")
    owns = client is None
    session = client or httpx.Client(timeout=25.0)
    try:
        clean_id = str(gist_id or "").strip()
        if clean_id:
            resp = session.get(f"{base}/gists/{quote(clean_id, safe='')}", headers=headers)
            if resp.status_code == 404:
                return None
            _raise_api_error(resp, "读取指定 Gist")
            return resp.json()
        resp = session.get(f"{base}/gists", params={"per_page": 100}, headers=headers)
        _raise_api_error(resp, "检索 Gist 列表")
        for item in resp.json():
            files = item.get("files") or {}
            if filename in files or item.get("description") == DEFAULT_GIST_DESC:
                detail = session.get(f"{base}/gists/{quote(str(item['id']), safe='')}", headers=headers)
                _raise_api_error(detail, "读取 Gist 详情")
                return detail.json()
        return None
    finally:
        if owns:
            session.close()


def pull_gist(token, *, gist_id="", filename=DEFAULT_GIST_FILE, api_base=GITHUB_API, client=None):
    """Fetch remote payload from a private Gist. Returns (gist_id, payload_or_None)."""
    headers = _headers(token)
    owns = client is None
    session = client or httpx.Client(timeout=25.0)
    try:
        gist = find_sync_gist(token, gist_id=gist_id, filename=filename, api_base=api_base, client=session)
        if not gist:
            return "", None
        payload = _read_gist_content(gist, filename, headers, session)
        return str(gist.get("id") or ""), payload
    finally:
        if owns:
            session.close()


def push_gist(token, payload, *, gist_id="", filename=DEFAULT_GIST_FILE, prechecked=False, api_base=GITHUB_API, client=None):
    """Create or update a private Gist holding the sync payload."""
    headers = _headers(token)
    base = api_base.rstrip("/")
    serialized = _serialize_payload(payload)
    owns = client is None
    session = client or httpx.Client(timeout=30.0)
    try:
        if not prechecked:
            existing = find_sync_gist(token, gist_id=gist_id, filename=filename, api_base=api_base, client=session)
            gist_id = str(existing["id"]) if existing else ""
        body = {
            "description": DEFAULT_GIST_DESC,
            "files": {filename: {"content": serialized}},
        }
        if gist_id:
            resp = session.patch(f"{base}/gists/{quote(gist_id, safe='')}", headers=headers, json=body)
            _raise_api_error(resp, "更新私密 Gist")
        else:
            body["public"] = False
            resp = session.post(f"{base}/gists", headers=headers, json=body)
            _raise_api_error(resp, "创建私密 Gist")
        saved = resp.json()
        return {
            "mode": "gist",
            "gist_id": str(saved.get("id") or ""),
            "html_url": str(saved.get("html_url") or ""),
            "updated_at": payload.get("updated_at", int(time.time())),
        }
    finally:
        if owns:
            session.close()


def pull_repo(token, repo, *, branch="main", path=DEFAULT_REPO_PATH, api_base=GITHUB_API, client=None):
    """Fetch remote payload from a GitHub repository file. Returns (sha_or_None, payload_or_None)."""
    headers = _headers(token)
    slug = _validate_repo(repo)
    encoded_path = _encode_repo_path(path)
    base = api_base.rstrip("/")
    params = {"ref": str(branch or "main").strip() or "main"}
    owns = client is None
    session = client or httpx.Client(timeout=25.0)
    try:
        resp = session.get(f"{base}/repos/{slug}/contents/{encoded_path}", headers=headers, params=params)
        if resp.status_code == 404:
            return None, None
        _raise_api_error(resp, "读取私有仓库数据")
        data = resp.json()
        sha = str(data.get("sha") or "") or None
        raw_b64 = data.get("content") or ""
        if raw_b64:
            raw_text = base64.b64decode(raw_b64).decode("utf-8")
        elif data.get("download_url") or data.get("encoding") == "none":
            dl = session.get(f"{base}/repos/{slug}/contents/{encoded_path}", params=params,
                             headers={**headers, "Accept": "application/vnd.github.raw+json"})
            _raise_api_error(dl, "下载仓库同步文件")
            raw_text = dl.text
        else:
            raw_text = ""
        return sha, _parse_sync_json(raw_text)
    finally:
        if owns:
            session.close()


def push_repo(token, repo, payload, *, branch="main", path=DEFAULT_REPO_PATH, sha=None, prechecked=False, api_base=GITHUB_API, client=None):
    """Create or update the sync JSON file inside a private GitHub repository."""
    headers = _headers(token)
    slug = _validate_repo(repo)
    encoded_path = _encode_repo_path(path)
    branch_name = str(branch or "main").strip() or "main"
    base = api_base.rstrip("/")
    owns = client is None
    session = client or httpx.Client(timeout=30.0)
    try:
        current_sha = sha
        if current_sha is None and not prechecked:
            current_sha, _ = pull_repo(token, slug, branch=branch_name, path=path, api_base=api_base, client=session)
        serialized = _serialize_payload(payload)
        body = {
            "message": f"chore(sync): update Verba Folio snapshot ({payload.get('updated_at', int(time.time()))})",
            "content": base64.b64encode(serialized.encode("utf-8")).decode("ascii"),
            "branch": branch_name,
        }
        if current_sha:
            body["sha"] = current_sha
        resp = session.put(f"{base}/repos/{slug}/contents/{encoded_path}", headers=headers, json=body)
        _raise_api_error(resp, "写入私有仓库数据")
        result = resp.json()
        content_meta = result.get("content") or {}
        return {
            "mode": "repo",
            "repo": slug,
            "branch": branch_name,
            "path": str(path or DEFAULT_REPO_PATH),
            "sha": str(content_meta.get("sha") or ""),
            "html_url": str(content_meta.get("html_url") or ""),
            "updated_at": payload.get("updated_at", int(time.time())),
        }
    finally:
        if owns:
            session.close()


GITEE_API = "https://gitee.com/api/v5"
ADDITIONAL_MODES = ("webdav", "gitee_repo", "custom_http")


def safe_endpoint(value):
    raw = str(value or "").strip()
    try:
        url = urlsplit(raw)
        url.port
    except ValueError:
        raise ValueError("同步 URL 无效。") from None
    if (url.scheme not in ("http", "https") or not url.hostname or "@" in url.netloc
            or re.search(r"[\s\\#]", raw)):
        raise ValueError("请输入完整 HTTPS URL，禁止内嵌账号、密码或片段。")
    if url.scheme == "http" and not re.fullmatch(r"(localhost|127\.0\.0\.1)(:\d+)?", url.netloc, re.I):
        raise ValueError("仅本机 localhost 或 127.0.0.1 可使用 HTTP。")
    return url


def _remote_path(value):
    parts = str(value or DEFAULT_REPO_PATH).strip().split("/")
    if any(part in ("", ".", "..") or re.search(r"[\\\x00-\x1f]", part) for part in parts):
        raise ValueError("同步文件路径无效，请使用相对文件路径。")
    return "/".join(quote(part, safe="~!*'()") for part in parts)


def remote_endpoint(config, gitee_api=GITEE_API):
    mode = config["mode"]
    if mode == "gitee_repo":
        repo = _validate_repo(config.get("repo"))
        if set(repo.split("/")) & {".", ".."}:
            raise ValueError("私有仓库格式应为 owner/repo。")
        branch = config.get("branch") or "master"
        if (branch.startswith("-") or ".." in branch or "@{" in branch or "\\" in branch
                or re.search(r"[~^:?*\[\s\x00-\x1f\x7f]", branch)
                or any(not part or part.startswith(".") or part.endswith((".", ".lock")) for part in branch.split("/"))):
            raise ValueError("Gitee 分支名无效，请填写已初始化的分支。")
        return f"{gitee_api.rstrip('/')}/repos/{repo}/contents/{_remote_path(config.get('path'))}"
    url = safe_endpoint(config.get("url"))
    if mode == "webdav":
        filename = _remote_path(config.get("path"))
        if "/" in filename:
            raise ValueError("WebDAV 文件名不能包含目录。")
        name = url.path.rsplit("/", 1)[-1]
        if not name.lower().endswith(".json") and name != filename:
            url = url._replace(path=f"{url.path.rstrip('/')}/{filename}")
    return url.geturl()


def _remote_headers(config, token):
    mode = config["mode"]
    token = str(token or "").strip()
    headers = {"Accept": "application/json"}
    if mode == "webdav":
        user = str(config.get("username") or "").strip()
        if not user or ":" in user or not token:
            raise ValueError("请填写 WebDAV 用户名和应用密码。")
        headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()
    if mode == "custom_http" and token:
        headers["Authorization"] = f"Bearer {token}"
    if mode == "gitee_repo" and not token:
        raise ValueError("请填写 Gitee 私人令牌。")
    return headers


def _storage_request(client, method, url, **kwargs):
    try:
        if client is not None:
            return client.request(method, url, follow_redirects=False, **kwargs)
        with httpx.Client(timeout=20) as session:
            return session.request(method, url, follow_redirects=False, **kwargs)
    except (httpx.HTTPError, ValueError):
        raise RuntimeError("连接失败，请检查同步地址、网络与服务端 HTTPS 配置。") from None


def _storage_status(response):
    if response.is_success:
        return
    advice = {
        401: "认证失败，请检查用户名、应用密码或令牌。",
        403: "权限不足，请确认账号拥有同步文件的读写权限。",
        404: "找不到同步目标，请检查地址、仓库、分支及父目录。",
        409: "目标存在冲突，请检查父目录是否已建立，再拉取并合并。",
        412: "远端已更新，请重新执行双向同步，先拉取并合并。",
    }
    status = response.status_code
    raise RuntimeError(f"同步失败（{status}）。{advice.get(status, '请检查服务配置后重试。')}")


def validate_cloud_config(config, token):
    if config.get("mode") in ADDITIONAL_MODES:
        remote_endpoint(config)
        _remote_headers(config, token)


def verify_remote(config, token, *, api_base=GITHUB_API, gitee_api=GITEE_API, client=None):
    mode = config.get("mode", "gist")
    if mode not in ADDITIONAL_MODES:
        return verify_token(token, api_base=api_base, client=client)
    url = remote_endpoint(config, gitee_api)
    headers = _remote_headers(config, token)
    if mode == "gitee_repo":
        result = _storage_request(client, "GET", f"{gitee_api.rstrip('/')}/user",
                                  headers=headers, params={"access_token": token.strip()})
        _storage_status(result)
        login = result.json().get("login")
        if not isinstance(login, str) or not login:
            raise ValueError("Gitee 身份验证未返回账号。")
        return {"login": login}
    denied = None
    if mode == "webdav":
        target = urlsplit(url)
        directory = target._replace(path=target.path.rsplit("/", 1)[0] + "/").geturl()
        for method in ("OPTIONS", "PROPFIND"):
            try:
                probe = _storage_request(client, method, directory,
                                         headers={**headers, **({"Depth": "0"} if method == "PROPFIND" else {})})
            except RuntimeError:
                continue
            if probe.is_success and method == "PROPFIND":
                return {"login": ""}
            if probe.status_code in (401, 403):
                denied = probe
    file = pull_remote(config, token, gitee_api=gitee_api, client=client)
    if denied is not None and not file["payload"]:
        _storage_status(denied)
    return {"login": ""}


def _pull_storage(config, token, *, gitee_api, client):
    mode = config["mode"]
    url = remote_endpoint(config, gitee_api)
    headers = _remote_headers(config, token)
    params = {"access_token": token.strip(), "ref": config.get("branch") or "master"} if mode == "gitee_repo" else None
    response = _storage_request(client, "GET", url, headers=headers, params=params)
    if response.status_code == 404:
        return {"mode": mode, "payload": None}
    _storage_status(response)
    if mode == "gitee_repo":
        file = response.json()
        if (not isinstance(file, dict) or not isinstance(file.get("content"), str)
                or not isinstance(file.get("sha"), str) or not file["sha"]):
            raise ValueError("Gitee 同步目标必须是可读取的文件。")
        text = base64.b64decode("".join(file["content"].split()), validate=True).decode()
        return {"mode": mode, "sha": file["sha"], "payload": _parse_sync_json(text)}
    return {"mode": mode, "etag": response.headers.get("ETag"), "payload": _parse_sync_json(response.text)}


def _push_storage(config, token, payload, remote, *, gitee_api, client):
    mode = config["mode"]
    url = remote_endpoint(config, gitee_api)
    headers = {**_remote_headers(config, token), "Content-Type": "application/json; charset=utf-8"}
    text = _serialize_payload(payload)
    previous = remote if remote is not None else _pull_storage(config, token, gitee_api=gitee_api, client=client)
    method = "PUT"
    if mode == "gitee_repo":
        data = {"access_token": token.strip(), "message": "Synchronize Verba Folio",
                "branch": config.get("branch") or "master", "content": base64.b64encode(text.encode()).decode()}
        if previous.get("sha"):
            data["sha"] = previous["sha"]
        else:
            method = "POST"
        text = json.dumps(data)
    elif previous.get("etag"):
        headers["If-Match"] = previous["etag"]
    result = _storage_request(client, method, url, headers=headers, content=text.encode())
    _storage_status(result)
    return {"mode": mode}


def cloud_profile(prefs):
    stored = prefs.get("cloud_sync") or {}
    mode = stored.get("mode", "gist")
    return {**(stored.get("profiles", {}).get(mode, {}) if mode in ADDITIONAL_MODES else stored),
            "mode": mode, "passphrase_enc": stored.get("passphrases", {}).get(mode, "")}


def cloud_target(cfg):
    mode = cfg.get("mode", "gist")
    try:
        if mode in ADDITIONAL_MODES:
            if mode != "custom_http" and not cfg.get("token_enc"):
                return ""
            url = remote_endpoint(cfg)
            scope = (cfg.get("branch") or "master") if mode == "gitee_repo" else cfg.get("username", "")
            if mode == "webdav" and not scope:
                return ""
            return json.dumps([mode, url, scope], ensure_ascii=False)
        if not cfg.get("token_enc"):
            return ""
        if mode == "repo":
            return json.dumps([mode, _validate_repo(cfg.get("repo")), cfg.get("branch") or "main",
                               cfg.get("path") or DEFAULT_REPO_PATH])
        return json.dumps([mode, cfg.get("gist_id") or cfg.get("user") or "auto"])
    except ValueError:
        return ""


def sync_digest(payload):
    snapshot = dict(payload["snapshot"])
    study = snapshot.get("study") or {}
    snapshot["study"] = {key: study[key] for key in NATIVE_TABLES if study.get(key)} or None
    data = [snapshot, payload["web_records"]]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def pull_remote(config, token, *, api_base=GITHUB_API, gitee_api=GITEE_API, client=None):
    remote = _pull_wire(config, token, api_base=api_base, gitee_api=gitee_api, client=client)
    return {**remote, "payload": decrypt_payload(remote["payload"], (config or {}).get("passphrase", ""))}


def _pull_wire(config, token, *, api_base, gitee_api, client):
    """Pull remote payload according to cloud sync config dict."""
    mode = (config or {}).get("mode", "gist")
    if mode in ADDITIONAL_MODES:
        return _pull_storage(config, token, gitee_api=gitee_api, client=client)
    if mode == "repo":
        sha, payload = pull_repo(
            token,
            config.get("repo", ""),
            branch=config.get("branch", "main"),
            path=config.get("path", DEFAULT_REPO_PATH),
            api_base=api_base,
            client=client,
        )
        return {"mode": "repo", "sha": sha, "payload": payload}
    gid, payload = pull_gist(
        token,
        gist_id=config.get("gist_id", ""),
        api_base=api_base,
        client=client,
    )
    return {"mode": "gist", "gist_id": gid, "payload": payload}


def push_remote(config, token, payload, *, sha=None, remote=None, api_base=GITHUB_API, gitee_api=GITEE_API, client=None):
    """Authenticate any existing archive before upload, including upload-only mode."""
    mode = (config or {}).get("mode", "gist")
    payload = encrypt_payload(payload, (config or {}).get("passphrase", ""))
    if remote is None:
        remote = pull_remote(config, token, api_base=api_base, gitee_api=gitee_api, client=client)
    if mode in ADDITIONAL_MODES:
        return _push_storage(config, token, payload, remote, gitee_api=gitee_api, client=client)
    if mode == "repo":
        return push_repo(
            token,
            config.get("repo", ""),
            payload,
            branch=config.get("branch", "main"),
            path=config.get("path", DEFAULT_REPO_PATH),
            sha=remote.get("sha") if sha is None else sha,
            prechecked=True,
            api_base=api_base,
            client=client,
        )
    return push_gist(
        token,
        payload,
        gist_id=remote.get("gist_id", ""),
        prechecked=True,
        api_base=api_base,
        client=client,
    )


class SyncGate:
    def __init__(self, clock=time.monotonic, cooldown=30):
        self.clock = clock
        self.cooldown = cooldown
        self.busy = False
        self.last = -math.inf

    def delay(self):
        return max(0, self.cooldown - (self.clock() - self.last))

    def begin(self, automatic=False):
        if self.busy or (automatic and self.delay()):
            return False
        self.busy = True
        self.last = self.clock()
        return True

    def finish(self):
        self.busy = False


def diff_sync_preview(local, remote):
    """Count both directions using the same word and record mergers without saving."""
    from vocabulary import WordBook

    left, right = _payload_snapshot(local), _payload_snapshot(remote)
    left_web = normalize_web_records((local or {}).get("web_records"))
    raw_web = (remote or {}).get("web_records")
    if isinstance(raw_web, dict) and "highlights" in raw_web:
        normalize_web_records({"highlights": raw_web["highlights"]}, strict=True)
    right_web = normalize_web_records(raw_web)
    merged_web = merge_web_records(left_web, right_web)
    progress = merge_study(left.get("vocab_study", {}), right.get("vocab_study", {}))

    def in_memory(rows):
        book = WordBook.__new__(WordBook)
        book.items = {}
        book.merge(rows, save=False, synchronize=True)
        return book

    left_book, right_book = in_memory(left["vocabulary"]), in_memory(right["vocabulary"])
    merged_book = in_memory(left["vocabulary"])
    merged_book.merge(right["vocabulary"], save=False, synchronize=True)
    from vocab_study import project_word
    merged_words = {key: project_word(progress, row) for key, row in merged_book.items.items()}

    def comparable_word(row):
        contexts = sorted(json.dumps(item, sort_keys=True, ensure_ascii=False) for item in row.get("contexts", []))
        return {**row, "tags": row.get("tags", []), "contexts": contexts}

    def summarize(book, records):
        def compare(prior, merged):
            return {"added": len(merged.keys() - prior.keys()),
                    "updated": sum(prior[key] != merged[key] for key in merged.keys() & prior.keys())}
        changes = {"vocabulary": compare(
            {key: comparable_word(row) for key, row in book.items.items()},
            {key: comparable_word(row) for key, row in merged_words.items()},
        )}
        for field, key in (("highlights", lambda row: (row["paper_key"], row["id"])),
                           ("compositions", lambda row: (row["paper_key"], row["uid"])),
                           ("mastery", lambda row: row["uid"])):
            changes[field] = compare({key(row): row for row in records[field]},
                                     {key(row): row for row in merged_web[field]})
        return changes

    return {"incoming": summarize(left_book, left_web), "outgoing": summarize(right_book, right_web)}


def sync_preview_text(changes):
    names = {"vocabulary": "词卡", "highlights": "标注", "compositions": "写译草稿", "mastery": "错题掌握"}
    blocks = []
    for direction, title in (("incoming", "合并到本地"), ("outgoing", "推送至远端")):
        blocks.append(title + "\n" + "\n".join(f"{name} · 新增 {changes[direction][key]['added']} · 更新 {changes[direction][key]['updated']}"
                                             for key, name in names.items()))
    return "\n\n".join(blocks)


def normalize_snapshot(raw_snapshot):
    """Normalize a snapshot object from Web or Desktop into lan.merge_snapshot schema."""
    snap = raw_snapshot if isinstance(raw_snapshot, dict) else {}
    vocab = snap.get("vocabulary")
    if not isinstance(vocab, list):
        vocab = []
    study = snap.get("study")
    if study is not None and not isinstance(study, dict):
        study = None
    result = {
        "format": LAN_FORMAT,
        "study": study,
        "vocabulary": [{**row, "tags": (normalize_tags(row["tags"], strict=True) if "tags" in row else [])}
                       if isinstance(row, dict) else row
                       for row in vocab],
    }
    if "vocab_study" in snap:
        check_sync_study(snap["vocab_study"])
        result["vocab_study"] = normalize_study(snap["vocab_study"], strict=True)
    return result


HIGHLIGHT_FIELDS = ("id", "paper_key", "target", "start", "end", "text", "color", "note", "deleted", "updated_at")


def _valid_highlight(row, identifier, stamp):
    start, end = row.get("start"), row.get("end")
    text, note = row.get("text"), row.get("note")
    if not (identifier(row.get("id")) and identifier(row.get("paper_key"))
            and row.get("target") in ("passage", "transcript") and row.get("color") in ("yellow", "green", "blue")
            and type(start) in (int, float) and type(end) in (int, float) and 0 <= start < end <= 3_000_000
            and int(start) == start and int(end) == end
            and isinstance(text, str) and end - start <= 8000
            and isinstance(note, str) and len(note) <= 4000 and type(row.get("deleted")) is bool
            and stamp(row.get("updated_at"))):
        return False
    try:
        for value in (row["id"], row["paper_key"], note):
            value.encode("utf-16-be")
        return len(text.encode("utf-16-be")) // 2 == end - start
    except UnicodeEncodeError:
        return False


def normalize_web_records(raw=None, *, strict=False):
    if strict and not isinstance(raw, dict):
        raise ValueError("web_records 应为对象。")
    raw = raw if isinstance(raw, dict) else {}
    def identifier(value):
        return isinstance(value, str) and 0 < len(value) <= 300
    def stamp(value):
        return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 4102444800
    def target(row):
        return identifier(row.get("uid")) or identifier(row.get("paper_key"))
    validators = {
        "bookmarks": lambda row: target(row) and stamp(row.get("updated_at", 0)),
        "notes": lambda row: target(row) and isinstance(row.get("note"), str) and stamp(row.get("updated_at", 0)),
        "attempts": lambda row: identifier(row.get("uid")) and isinstance(row.get("chosen"), str)
        and stamp(row.get("submitted_at", 0)) and type(row.get("is_correct")) in (bool, int) and row["is_correct"] in (0, 1)
        and ("round_finished" not in row or type(row["round_finished"]) is bool),
        "highlights": lambda row: _valid_highlight(row, identifier, stamp),
        "compositions": lambda row: identifier(row.get("uid")) and identifier(row.get("paper_key"))
        and row.get("type") in ("writing", "translation") and isinstance(row.get("draft"), str)
        and isinstance(row.get("ai_feedback"), str) and stamp(row.get("updated_at"))
        and ("completed_at" not in row or stamp(row["completed_at"]))
        and isinstance(row.get("rubric_checks"), list)
        and all(type(i) in (int, float) and 0 <= i < 20 and int(i) == i for i in row["rubric_checks"]),
        "mastery": lambda row: identifier(row.get("uid")) and type(row.get("resolved")) is bool and stamp(row.get("updated_at")),
    }
    result = {}
    for field, valid in validators.items():
        rows = raw.get(field, [])
        selected = [row for row in rows if isinstance(row, dict) and valid(row)] if isinstance(rows, list) else []
        if strict and (not isinstance(rows, list) or len(selected) != len(rows)):
            raise ValueError(f"web_records.{field} 含无效记录。")
        result[field] = selected
    result["highlights"] = [{key: int(row[key]) if key in ("start", "end") else row[key] for key in HIGHLIGHT_FIELDS}
                            for row in result["highlights"]]
    result["mastery"] = [{key: row[key] for key in ("uid", "resolved", "updated_at")} for row in result["mastery"]]
    result["compositions"] = [
        {**{key: row[key] for key in ("uid", "paper_key", "type", "draft", "ai_feedback", "updated_at")},
         "rubric_checks": sorted({int(index) for index in row["rubric_checks"]}),
         **({"completed_at": row["completed_at"]} if "completed_at" in row else {})}
        for row in result["compositions"]
    ]
    return result


def merge_compositions(left, right):
    # JavaScript compares strings by UTF-16 code units.
    def wire(text):
        return text.encode("utf-16-be", errors="surrogatepass")
    def rank(row):
        return (row["updated_at"], wire(row["type"]), wire(row["draft"]), wire(row["ai_feedback"]),
                ",".join(map(str, row["rubric_checks"])), row.get("completed_at", -1))
    records = {}
    for row in left + right:
        key = (wire(row["paper_key"]), wire(row["uid"]))
        previous = records.get(key, {})
        winner = row if not previous or rank(row) > rank(previous) else previous
        completed = max(previous.get("completed_at", -1), row.get("completed_at", -1))
        records[key] = winner if completed < 0 else {**winner, "completed_at": completed}
    return [records[key] for key in sorted(records)]


def merge_highlights(left, right):
    def wire(text):
        return text.encode("utf-16-be", errors="surrogatepass")
    def rank(row):
        return (row["updated_at"], row["deleted"], wire(row["target"]), row["start"], row["end"],
                wire(row["text"]), wire(row["color"]), wire(row["note"]))
    records = {}
    for row in left + right:
        key = (wire(row["paper_key"]), wire(row["id"]))
        if key not in records or rank(row) > rank(records[key]):
            records[key] = row
    return [records[key] for key in sorted(records)]


def merge_web_records(left, right):
    left, right = normalize_web_records(left), normalize_web_records(right)
    def index(field, row):
        uid = row.get("uid") or row.get("paper_key")
        return (uid, row.get("submitted_at", 0), row["chosen"]) if field == "attempts" else uid
    result = {}
    for field in left:
        if field == "highlights":
            result[field] = merge_highlights(left[field], right[field])
            continue
        if field == "compositions":
            result[field] = merge_compositions(left[field], right[field])
            continue
        rows = {}
        for row in left[field] + right[field]:
            key = index(field, row)
            previous = rows.get(key, {})
            stamp = row.get("updated_at", row.get("submitted_at", 0))
            prior = previous.get("updated_at", previous.get("submitted_at", 0))
            if not previous or stamp > prior or (stamp == prior and (field != "mastery" or row["resolved"])):
                rows[key] = {**previous, **row}
        result[field] = [rows[key] for key in sorted(rows)] if field == "mastery" else list(rows.values())
    return result


def web_records_path(window):
    return window.book.path.parent / "web-records.json"


def loaded_web_records(window):
    return normalize_web_records(read_json(web_records_path(window), {}))


def native_mastery(snapshot):
    records = []
    for row in (snapshot.get("study") or {}).get("wrong_book", []):
        value = row.get("updated_at") or row.get("last_wrong_at")
        if value:
            try:
                records.append({"uid": row["uid"], "resolved": bool(row["resolved"]),
                                "updated_at": datetime.fromisoformat(value).timestamp()})
            except (ValueError, OverflowError, OSError):
                continue
    return records


def review_mastery(window, wrong):
    merged = merge_web_records(loaded_web_records(window), {"mastery": native_mastery({"study": {"wrong_book": wrong}})})
    return {row["uid"]: row["resolved"] for row in merged["mastery"]}


def set_review_mastery(window, uid, resolved):
    current = loaded_web_records(window)
    prior = next((row["updated_at"] for row in current["mastery"] if row["uid"] == uid), 0)
    record = window.api.request(f"review/wrong/{uid}/mastery", "PUT", data={"resolved": resolved})
    record["updated_at"] = max(record["updated_at"], prior + 0.001)
    write_json(web_records_path(window), merge_web_records(current, {"mastery": [record]}))


def is_encrypted_backup(path):
    try:
        raw = read_json_document(path, MAX_BACKUP_BYTES)
    except ValueError:
        return False
    return isinstance(raw, dict) and raw.get("format") == ENCRYPTED_FORMAT


def read_local_backup(path, passphrase=""):
    raw = read_json_document(path, MAX_BACKUP_BYTES)
    if isinstance(raw, dict) and raw.get("format") == ENCRYPTED_FORMAT:
        raw = decrypt_payload(raw, passphrase, max_bytes=MAX_BACKUP_BYTES)
    if isinstance(raw, dict) and raw.get("format") == "cet6-backup":
        raw = {"format": LAN_FORMAT, "study": raw, "vocabulary": []}
    elif isinstance(raw, dict) and raw.get("format") == "cet-practice-qt-backup":
        raw = {**raw, "format": LAN_FORMAT}
    if not isinstance(raw, dict) or raw.get("format") not in (LAN_FORMAT, SYNC_FORMAT):
        raise ValueError("无法识别学习档案格式。")
    snapshot = raw.get("snapshot") if raw["format"] == SYNC_FORMAT else raw
    if not isinstance(snapshot, dict) or snapshot.get("format") != LAN_FORMAT or not isinstance(snapshot.get("vocabulary"), list):
        raise ValueError("学习档案缺少有效的 snapshot 或 vocabulary。")
    if "vocab_study" not in snapshot and "vocab_study" in raw:
        snapshot = {**snapshot, "vocab_study": raw["vocab_study"]}
    # Use the LAN validator for vocabulary and synced settings, with the file backup size limit.
    normalized = unpack(json.dumps(snapshot, ensure_ascii=False, allow_nan=False).encode("utf-8"), max_bytes=MAX_BACKUP_BYTES)
    for index, row in enumerate(snapshot["vocabulary"]):
        if not row["term"].strip() or ("contexts" in row and (not isinstance(row["contexts"], list)
                or any(not isinstance(context, dict) or any(not isinstance(context.get(key), str) or not context[key].strip()
                    for key in ("paper_key", "uid", "sentence")) for context in row["contexts"]))):
            raise ValueError(f"vocabulary[{index}] 格式无效。")
    study = normalized["study"]
    if study is not None:
        validate_native_archive(study)
    result = {"format": SYNC_FORMAT, "snapshot": normalized,
              "web_records": normalize_web_records(raw.get("web_records", {}), strict=True)}
    return result


def validate_native_archive(study):
    if study.get("format") != "cet6-backup" or type(study.get("version")) is not int or study["version"] != 1:
        raise ValueError("桌面练习记录 study 格式无效。")
    for field in NATIVE_TABLES:
        if field == "text_marks" and field not in study:
            continue
        rows = study.get(field)
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f"桌面练习记录 study.{field} 格式无效。")
        if field == "sessions":
            if any(type(row.get("id")) is not int or row["id"] < 1 or not isinstance(row.get("paper_key"), str) for row in rows):
                raise ValueError("桌面练习会话的编号或试卷格式无效。")
        elif field != "text_marks" and any(not isinstance(row.get("uid"), str) or not row["uid"] for row in rows):
            raise ValueError(f"桌面练习记录 study.{field} 含无效题目标识。")


def export_local_backup(window, path, passphrase=""):
    payload = build_sync_payload(window, include_manual_fixes=True)
    if passphrase:
        payload = encrypt_payload(payload, passphrase, max_bytes=MAX_BACKUP_BYTES)
    write_json(path, payload)


def import_local_backup(window, path, passphrase=""):
    payload = read_local_backup(path, passphrase=passphrase)
    if payload["snapshot"]["study"] and not window.api.client:
        raise ValueError("请先打开对应题库，再合并完整学习档案。")
    return apply_remote_payload(window, payload, include_manual_fixes=True)


def build_sync_payload(window, *, user_login="", existing_remote=None, include_manual_fixes=False):
    """Build full bidirectional sync envelope on the UI thread, preserving web fields."""
    snapshot = current_snapshot(window, include_manual_fixes=include_manual_fixes)
    payload = {
        "format": SYNC_FORMAT,
        "lan_format": LAN_FORMAT,
        "updated_at": int(time.time()),
        "client": "desktop",
        "user": str(user_login or ""),
        "version": VERSION,
        "snapshot": snapshot,
    }
    records = merge_web_records(loaded_web_records(window), {"mastery": native_mastery(snapshot)})
    if isinstance(existing_remote, dict):
        remote = _payload_snapshot(existing_remote)
        if snapshot["study"] is None:
            snapshot["study"] = remote["study"]
        study = merge_study(snapshot.get("vocab_study", {}), remote.get("vocab_study", {}))
        if any(study.values()):
            snapshot["vocab_study"] = study
        records = merge_web_records(records, existing_remote.get("web_records"))
        if existing_remote.get("ai_threads"):
            payload["ai_threads"] = existing_remote["ai_threads"]
    payload["web_records"] = records
    return payload


def _payload_snapshot(payload):
    payload = payload if isinstance(payload, dict) else {}
    if payload.get("format") == ENCRYPTED_FORMAT:
        raise ValueError("请先解密云端档案。")
    raw = payload.get("snapshot", payload)
    if isinstance(raw, dict) and "vocab_study" not in raw and "vocab_study" in payload:
        raw = {**raw, "vocab_study": payload["vocab_study"]}
    return normalize_snapshot(raw)


def apply_remote_payload(window, remote_payload, *, include_manual_fixes=False):
    """Merge remote sync payload into local SQLite + WordBook on the UI thread."""
    if not remote_payload:
        return {"merged": False, "sessions": 0, "vocab_changed": 0, "vocab_total": 0}
    snapshot = _payload_snapshot(remote_payload)
    previous = loaded_web_records(window)
    remote_records = remote_payload.get("web_records")
    if isinstance(remote_records, dict) and "highlights" in remote_records:
        normalize_web_records({"highlights": remote_records["highlights"]}, strict=True)
    records = merge_web_records(previous, remote_records)
    sessions_count, vocab_changed = merge_snapshot(window, snapshot, allow_word_only=True,
                                                   include_manual_fixes=include_manual_fixes)
    if previous != records:
        write_json(web_records_path(window), records)
    if hasattr(window, "refresh_synced_theme"):
        window.refresh_synced_theme()
    return {
        "merged": True,
        "sessions": int(sessions_count or 0),
        "vocab_changed": int(vocab_changed or 0),
        "vocab_total": len(snapshot["vocabulary"]),
        "web_attempts": len(records["attempts"]),
        "mastery": len(records["mastery"]),
        "study_pending": bool(snapshot["study"]) and not window.api.client,
    }
