"""Opt-in single-use exchange of learning snapshots on a private LAN."""
import base64
from copy import copy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import math
from pathlib import Path
from queue import Empty, SimpleQueue
import re
import secrets
import socket
import ssl
import tempfile
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from vocab_dicts import normalize_tags, valid_book_id
from vocab_study import card_mistakes, check_sync_study, merge_study, normalize_study, project_word


MAX_BYTES = 16 * 1024 * 1024
LIFETIME = 300
FORMAT = "cet-lan-snapshot-1"
ROUTE = "/v1/exchange"
LOCAL_RANGES = tuple(ipaddress.IPv4Network(value) for value in
                     ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8"))


def local_host(value):
    host = ipaddress.IPv4Address(value)
    if not any(host in network for network in LOCAL_RANGES):
        raise ValueError("请选择同一局域网的本机 IPv4 地址。")
    return str(host)


def addresses():
    found = set()
    try:
        for row in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            try:
                address = local_host(row[4][0])
            except ValueError:
                continue
            if not address.startswith("127."):
                found.add(address)
    except OSError:
        pass
    return sorted(found)


@dataclass(frozen=True)
class Pairing:
    host: str
    port: int
    secret: str
    fingerprint: str

    def code(self):
        packed = json.dumps([self.host, self.port, self.secret, self.fingerprint], separators=(",", ":")).encode("ascii")
        return "CET1-" + base64.urlsafe_b64encode(packed).decode("ascii").rstrip("=")

    @classmethod
    def read(cls, raw):
        raw = raw.strip()
        try:
            if not raw.startswith("CET1-") or len(raw) > 256:
                raise ValueError()
            encoded = raw[5:]
            value = json.loads(base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True))
            host, port, secret, fingerprint = value
            host = local_host(host)
            if (type(port) is not int or not 1024 <= port <= 65535
                    or not re.fullmatch(r"[\w-]{32}", secret, re.ASCII)
                    or not re.fullmatch("[a-f0-9]{64}", fingerprint)):
                raise ValueError()
            return cls(host, port, secret, fingerprint)
        except (ValueError, TypeError) as error:
            raise ValueError("配对码无效。请复制另一台电脑生成的完整配对码。") from error


def certificate(host):
    private_key = ec.generate_private_key(ec.SECP256R1())
    identity = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CET Practice LAN")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(identity).issuer_name(identity)
            .public_key(private_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(minutes=10))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(host))]), critical=False)
            .sign(private_key, hashes.SHA256()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    with tempfile.TemporaryDirectory(prefix="cet-pair-") as temporary:
        pem = Path(temporary) / "session.pem"
        pem.write_bytes(private_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                   serialization.NoEncryption())
                        + cert.public_bytes(serialization.Encoding.PEM))
        context.load_cert_chain(pem)
    return context, cert.fingerprint(hashes.SHA256()).hex()


def pack(snapshot):
    if "vocab_study" in snapshot:
        check_sync_study(snapshot["vocab_study"])
    for word in snapshot["vocabulary"]:
        if "tags" in word:
            normalize_tags(word["tags"], strict=True)
    data = json.dumps(snapshot, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ValueError("学习记录超过 16 MiB，请使用文件备份传输。")
    return data


def unpack(data, *, max_bytes=MAX_BYTES):
    if len(data) > max_bytes:
        raise ValueError(f"学习记录超过 {max_bytes // (1024 * 1024)} MiB。")
    try:
        snapshot = json.loads(data)
        study, words = snapshot["study"], snapshot["vocabulary"]
        if (snapshot["format"] != FORMAT or (study is not None and not isinstance(study, dict))
                or not isinstance(words, list) or len(words) > 30000):
            raise ValueError()
        for word in words:
            if (not isinstance(word.get("term"), str) or not isinstance(word.get("meaning", ""), str)
                    or any(type(word.get(field, 0)) not in {int, float}
                           or not math.isfinite(word.get(field, 0)) for field in ("stage", "due", "updated_at", "reviewed_at"))):
                raise ValueError()
            for field in ("usphone", "ukphone"):
                if field in word and (not isinstance(word[field], str) or len(word[field]) > 160):
                    raise ValueError()
            if "book_id" in word and not valid_book_id(word["book_id"]):
                raise ValueError()
            card_mistakes(word, strict=True)
            if "tags" in word:
                word["tags"] = normalize_tags(word["tags"], strict=True)
        if "vocab_study" in snapshot:
            check_sync_study(snapshot["vocab_study"])
            snapshot["vocab_study"] = normalize_study(snapshot["vocab_study"], strict=True)
    except (KeyError, ValueError, TypeError, OverflowError, AttributeError, RecursionError) as error:
        raise ValueError("对方的学习记录格式无效。") from error
    return snapshot


def current_snapshot(window, *, include_manual_fixes=False):
    study = window.api.request("backup/export") if window.api.client else None
    if study is not None and not include_manual_fixes:
        study["manual_fixes"] = []
    scores = window.book.study.data
    snapshot = {"format": FORMAT, "study": study,
                "vocabulary": [project_word(scores, row) for row in window.book.items.values()]}
    if any(scores.values()):
        snapshot["vocab_study"] = scores
    return snapshot


def merge_snapshot(window, snapshot, *, allow_word_only=False, include_manual_fixes=False):
    preview = copy(window.book)
    preview.merge(snapshot["vocabulary"], save=False, synchronize=True)
    scores = merge_study(window.book.study.data, snapshot.get("vocab_study", {}))
    preview.items = {term: project_word(scores, entry) for term, entry in preview.items.items()}
    changed = sum(entry != window.book.items.get(term) for term, entry in preview.items.items())
    study = snapshot["study"]
    count = 0
    if study and (window.api.client or not allow_word_only):
        if not window.api.client:
            raise RuntimeError("先在此电脑准备相同的题库，再合并练习记录。")
        if not include_manual_fixes:
            study = {**study, "manual_fixes": []}
        result = window.api.request("backup/import", "POST", params={"merge": "true", "sync": "true"}, data={"data": study})
        count = result["imported"]["sessions"]
    scores_changed = scores != window.book.study.data
    if scores_changed:
        window.book.study.commit(scores)
    if changed:
        window.book._commit(preview.items)
    if (scores_changed or changed) and hasattr(window, "words"):
        window.words.reload_study(vocabulary_changed=bool(changed))
    return count, changed


class PairServer(HTTPServer):
    allow_reuse_address = False

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(7)
        try:
            local_host(address[0])
            return self.tls.wrap_socket(connection, server_side=True), address
        except (OSError, ValueError):
            connection.close()
            raise OSError("LAN handshake did not complete") from None


class ExchangeHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        server = self.server
        if (self.path != ROUTE or time.monotonic() > server.deadline or server.used
                or not hmac.compare_digest(self.headers.get("Authorization", "").encode("utf-8"), server.authorization)):
            self.send_error(403)
            return
        try:
            size = int(self.headers.get("Content-Length", ""))
            if not 0 < size <= MAX_BYTES:
                raise ValueError()
            data = self.rfile.read(size)
            if len(data) != size:
                raise ValueError()
            incoming = unpack(data)
        except (OSError, ValueError):
            self.send_error(400)
            return
        if time.monotonic() >= server.deadline:
            self.send_error(403)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(server.outbound)))
        self.end_headers()
        self.wfile.write(server.outbound)
        server.used = True
        server.received.put(incoming)


class Share:
    def __init__(self, host, snapshot, ttl=LIFETIME):
        host = local_host(host)
        payload = pack(snapshot)
        self.server = PairServer((host, 0), ExchangeHandler)
        try:
            self.server.tls, fingerprint = certificate(host)
        except Exception:
            self.server.server_close()
            raise
        self.pairing = Pairing(host, self.server.server_port, secrets.token_urlsafe(24), fingerprint)
        self.server.authorization = f"Bearer {self.pairing.secret}".encode("ascii")
        self.server.deadline = time.monotonic() + ttl
        self.server.outbound = payload
        self.server.received = SimpleQueue()
        self.server.used = False
        self.server.timeout = .25
        self.closed = threading.Event()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        try:
            while not self.closed.is_set() and not self.server.used and not self.expired():
                self.server.handle_request()
        finally:
            self.server.server_close()

    def expired(self):
        return time.monotonic() >= self.server.deadline

    def received(self):
        try:
            return self.server.received.get_nowait()
        except Empty:
            return None

    def close(self):
        self.server.deadline = 0
        self.closed.set()


def exchange(pairing, snapshot):
    # The certificate hash is exchanged out of band in the pairing code, before sending any records.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    connection = HTTPSConnection(pairing.host, pairing.port, timeout=10, context=context)
    try:
        connection.connect()
        actual = hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest()
        if not hmac.compare_digest(actual, pairing.fingerprint):
            raise RuntimeError("对方证书与配对码不一致。")
        connection.request("POST", ROUTE, body=pack(snapshot), headers={
            "Authorization": "Bearer " + pairing.secret, "Content-Type": "application/json",
        })
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError("配对码已失效，或对方暂未开启同步。")
        content = response.read(MAX_BYTES + 1)
        return unpack(content)
    except OSError as error:
        raise RuntimeError("无法连接另一台电脑。请确认同一局域网、配对尚未过期，并允许应用通过专用网络。") from error
    finally:
        connection.close()
