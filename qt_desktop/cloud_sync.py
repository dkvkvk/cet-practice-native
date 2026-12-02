"""Bidirectional GitHub Gist and Private Repository cloud sync shared with the Web Edition."""
import base64
import json
import re
import time
from urllib.parse import quote

import httpx

from lan import FORMAT as LAN_FORMAT, current_snapshot, merge_snapshot
from updater import VERSION
from vocab_study import check_sync_study, merge_study, normalize_study

GITHUB_API = "https://api.github.com"
SYNC_FORMAT = "verba-folio-sync-1"
DEFAULT_GIST_FILE = "verba-folio-sync.json"
DEFAULT_REPO_PATH = "verba-folio-sync.json"
DEFAULT_GIST_DESC = "Verba Folio Cloud Sync (素笺研习云端同步)"
PAGES_URL = "https://dkvkvk.github.io/cet-practice-native/"
MAX_CLOUD_BYTES = 9 * 1024 * 1024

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
    data = json.loads(raw_text)
    if not isinstance(data, dict):
        raise ValueError("云端同步数据格式无效。")
    return data


def _serialize_payload(payload):
    study = payload.get("snapshot", {}).get("vocab_study")
    if study is not None:
        check_sync_study(study)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(text.encode("utf-8")) > MAX_CLOUD_BYTES:
        raise ValueError("云端同步文件超过 9 MiB，请使用文件备份。")
    return text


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


def push_gist(token, payload, *, gist_id="", filename=DEFAULT_GIST_FILE, api_base=GITHUB_API, client=None):
    """Create or update a private Gist holding the sync payload."""
    headers = _headers(token)
    base = api_base.rstrip("/")
    serialized = _serialize_payload(payload)
    owns = client is None
    session = client or httpx.Client(timeout=30.0)
    try:
        existing = find_sync_gist(token, gist_id=gist_id, filename=filename, api_base=api_base, client=session)
        body = {
            "description": DEFAULT_GIST_DESC,
            "files": {filename: {"content": serialized}},
        }
        if existing:
            gid = str(existing["id"])
            resp = session.patch(f"{base}/gists/{quote(gid, safe='')}", headers=headers, json=body)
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


def push_repo(token, repo, payload, *, branch="main", path=DEFAULT_REPO_PATH, sha=None, api_base=GITHUB_API, client=None):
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
        if current_sha is None:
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


def pull_remote(config, token, *, api_base=GITHUB_API, client=None):
    """Pull remote payload according to cloud sync config dict."""
    mode = (config or {}).get("mode", "gist")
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


def push_remote(config, token, payload, *, sha=None, api_base=GITHUB_API, client=None):
    """Push sync payload according to cloud sync config dict."""
    mode = (config or {}).get("mode", "gist")
    if mode == "repo":
        return push_repo(
            token,
            config.get("repo", ""),
            payload,
            branch=config.get("branch", "main"),
            path=config.get("path", DEFAULT_REPO_PATH),
            sha=sha,
            api_base=api_base,
            client=client,
        )
    return push_gist(
        token,
        payload,
        gist_id=config.get("gist_id", ""),
        api_base=api_base,
        client=client,
    )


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
        "vocabulary": vocab,
    }
    if "vocab_study" in snap:
        check_sync_study(snap["vocab_study"])
        result["vocab_study"] = normalize_study(snap["vocab_study"], strict=True)
    return result


def build_sync_payload(window, *, user_login="", existing_remote=None):
    """Build full bidirectional sync envelope on the UI thread, preserving web fields."""
    snapshot = current_snapshot(window)
    payload = {
        "format": SYNC_FORMAT,
        "lan_format": LAN_FORMAT,
        "updated_at": int(time.time()),
        "client": "desktop",
        "user": str(user_login or ""),
        "version": VERSION,
        "snapshot": snapshot,
    }
    if isinstance(existing_remote, dict):
        remote = _payload_snapshot(existing_remote)
        if snapshot["study"] is None:
            snapshot["study"] = remote["study"]
        study = merge_study(snapshot.get("vocab_study", {}), remote.get("vocab_study", {}))
        if any(study.values()):
            snapshot["vocab_study"] = study
        for extra_key in ("web_records", "ai_threads"):
            if existing_remote.get(extra_key):
                payload[extra_key] = existing_remote[extra_key]
    return payload


def _payload_snapshot(payload):
    raw = payload.get("snapshot", payload) if isinstance(payload, dict) else {}
    if isinstance(raw, dict) and "vocab_study" not in raw and "vocab_study" in payload:
        raw = {**raw, "vocab_study": payload["vocab_study"]}
    return normalize_snapshot(raw)


def apply_remote_payload(window, remote_payload):
    """Merge remote sync payload into local SQLite + WordBook on the UI thread."""
    if not remote_payload:
        return {"merged": False, "sessions": 0, "vocab_changed": 0, "vocab_total": 0}
    snapshot = _payload_snapshot(remote_payload)
    sessions_count, vocab_changed = merge_snapshot(window, snapshot, allow_word_only=True)
    return {
        "merged": True,
        "sessions": int(sessions_count or 0),
        "vocab_changed": int(vocab_changed or 0),
        "vocab_total": len(snapshot["vocabulary"]),
        "study_pending": bool(snapshot["study"]) and not window.api.client,
    }
