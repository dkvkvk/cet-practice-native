"""Prepare verified M4A files and publish them as individual Release assets."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
from urllib.parse import urlsplit
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
TAG = "cet-listening-tracks-v1.5.0"
REPO = "dkvkvk/verba-folio"
R2_KEYS = ("R2_ENDPOINT", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")


def https_base(value, variable):
    value = value.strip()
    if not value:
        return ""
    try:
        url = urlsplit(value)
        if (url.scheme.lower() == "https" and url.hostname and not re.search(r"[\s\\?#]", value)
                and not any(c in value for c in "{}") and "@" not in url.netloc and url.port != 0):
            return value.rstrip("/") + "/"
    except ValueError:
        pass
    raise ValueError(f"{variable} must be an HTTPS base address without credentials, query or fragment")


def with_default(source, public_base):
    manifest = {key: value for key, value in source.items() if key != "defaultBase"}
    base = https_base(public_base, "AUDIO_PUBLIC_BASE_URL")
    if base:
        manifest["defaultBase"] = base
    return manifest


def sync_r2(output, tracks, secrets):
    if not all(secrets.get(key, "").strip() for key in R2_KEYS):
        print("R2 synchronization skipped; object storage is optional.")
        return
    endpoint = https_base(secrets["R2_ENDPOINT"], "R2_ENDPOINT")
    bucket = secrets["R2_BUCKET"].strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket):
        raise ValueError("R2_BUCKET is not a valid bucket name")
    env = dict(os.environ, AWS_ACCESS_KEY_ID=secrets["R2_ACCESS_KEY_ID"],
               AWS_SECRET_ACCESS_KEY=secrets["R2_SECRET_ACCESS_KEY"], AWS_DEFAULT_REGION="auto", AWS_REGION="auto",
               AWS_EC2_METADATA_DISABLED="true", AWS_PAGER="", AWS_REQUEST_CHECKSUM_CALCULATION="when_required",
               AWS_RESPONSE_CHECKSUM_VALIDATION="when_required")
    env.pop("AWS_SESSION_TOKEN", None)

    def s3(action, filename, *args):
        return subprocess.run(["aws", "--endpoint-url", endpoint, "s3api", action, "--bucket", bucket,
                               "--key", filename, *args], env=env, capture_output=True, text=True, timeout=180)

    def upload(track):
        name = track["filename"]
        head = s3("head-object", name, "--output", "json")
        if head.returncode == 0:
            info = json.loads(head.stdout)
            if info.get("Metadata", {}).get("sha256") == track["sha256"] and info.get("ContentLength") == track["bytes"]:
                return
        elif not re.search(r"\(404\)|\bNotFound\b|\bNoSuchKey\b", head.stderr):
            raise RuntimeError(f"R2 metadata lookup failed for {name}; check bucket access and endpoint")
        put = s3("put-object", name, "--body", str(output / name), "--content-type", "audio/mp4",
                 "--cache-control", "public, max-age=86400", "--metadata", "sha256=" + track["sha256"])
        if put.returncode:
            raise RuntimeError(f"R2 upload failed for {name}; check bucket write permission")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(upload, tracks.values()))
    print(f"R2 synchronization verified for {len(tracks)} recordings.")


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True).strip()


def mp4_boxes(data, start, end):
    while start + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, start)
        header = 8
        if size == 1:
            size, = struct.unpack_from(">Q", data, start + 8)
            header = 16
        if size == 0:
            size = end - start
        if size < header or start + size > end:
            raise ValueError("Invalid MP4 box")
        yield kind, start + header, start + size
        start += size


def duration(data):
    for kind, start, end in mp4_boxes(data, 0, len(data)):
        if kind != b"moov":
            continue
        for name, offset, _ in mp4_boxes(data, start, end):
            if name != b"mvhd":
                continue
            scale, ticks = struct.unpack_from(">IQ" if data[offset] == 1 else ">II",
                                              data, offset + (20 if data[offset] == 1 else 12))
            if scale and ticks:
                return round(ticks / scale, 3)
    raise ValueError("M4A movie duration is missing")


def prepare(archive, output, repo, upstream):
    catalog = json.loads((ROOT / "native/ListeningCatalog.json").read_text(encoding="utf-8-sig"))
    if len(catalog) != 76:
        raise ValueError("Expected 76 original listening assets")
    output.mkdir(parents=True, exist_ok=True)
    tracks = {}
    names = set()
    prefix = "CET-Practice/resources/" if upstream else ""
    with ZipFile(archive, **({"metadata_encoding": "gbk"} if upstream else {})) as source:
        members = [entry.filename for entry in source.infolist()
                   if entry.filename.startswith(prefix) and entry.filename.lower().endswith(".m4a")]
        if len(members) != len(catalog) or set(members) != {prefix + key for key in catalog}:
            raise ValueError("Listening archive does not match the 76 catalog paths")
        for key, expected in sorted(catalog.items()):
            match = re.fullmatch(r"(?:(cet4)/)?(\d{4}-\d{2})/第(\d+)套/听力/听力音频\.m4a", key)
            if not match:
                raise ValueError(f"Unexpected listening path: {key}")
            exam, date, number = match.groups()
            filename = f"{exam or 'cet6'}-{date}-set{number}.m4a"
            if filename in names:
                raise ValueError(f"Duplicate file name: {filename}")
            names.add(filename)
            data = source.read(prefix + key)
            checksum = hashlib.sha256(data).hexdigest()
            if len(data) != expected["bytes"] or checksum != expected["sha256"]:
                raise ValueError(f"Checksum mismatch: {key}")
            tracks[key] = {"filename": filename, "url": f"https://github.com/{repo}/releases/download/{TAG}/{filename}",
                           "bytes": len(data), "duration": duration(data), "sha256": checksum}
            (output / filename).write_bytes(data)
    return tracks


def publish(repo, output, tracks):
    releases = f"repos/{repo}/releases"
    pages = json.loads(gh("api", "--paginate", "--slurp", releases))
    release_id = next((str(item["id"]) for page in pages for item in page if item["tag_name"] == TAG), "")
    if not release_id:
        release_id = gh("api", "--method", "POST", releases, "-f", f"tag_name={TAG}",
                        "-f", "name=CET 听力分轨 · v1.5.0", "-F", "draft=true", "-f", "make_latest=false",
                        "-F", f"body=@{ROOT / 'LICENSE-NOTICE.md'}", "--jq", ".id")
    if not re.fullmatch(r"[0-9]+", release_id):
        raise ValueError("GitHub did not return a numeric ID for the listening release")

    def assets():
        endpoint = f"repos/{repo}/releases/{release_id}/assets?per_page=100"
        return {asset["name"]: asset for asset in json.loads(gh("api", endpoint))}

    def matches(asset, track):
        return (asset.get("state") == "uploaded" and asset.get("size") == track["bytes"]
                and asset.get("digest") == "sha256:" + track["sha256"])

    existing = assets()
    for track in tracks.values():
        name = track["filename"]
        if not matches(existing.get(name, {}), track):
            print(f"Uploading {name}", flush=True)
            gh("release", "upload", TAG, str(output / name), "--repo", repo, "--clobber")
    uploaded = assets()
    if not all(matches(uploaded.get(track["filename"], {}), track) for track in tracks.values()):
        raise ValueError("Uploaded assets failed digest verification")
    gh("release", "edit", TAG, "--repo", repo, "--draft=false", "--latest=false")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="?")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--manifest", type=Path, default=ROOT / "web/listening-manifest.json")
    parser.add_argument("--repo", default=REPO)
    parser.add_argument("--upstream-app-zip", action="store_true", help="Test using an original Windows WithAudio archive")
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--sync-r2", action="store_true")
    parser.add_argument("--manifest-only", action="store_true", help="Inject the public base into an existing manifest")
    args = parser.parse_args()
    if args.manifest_only:
        source = json.loads(args.manifest.read_text(encoding="utf-8"))
    else:
        if not args.archive or not args.output:
            parser.error("archive and --output are required to prepare audio")
        source = {"version": 1, "tracks": prepare(args.archive, args.output, args.repo, args.upstream_app_zip)}
    manifest = with_default(source, os.environ.get("AUDIO_PUBLIC_BASE_URL", ""))
    if not args.manifest_only:
        if args.sync_r2:
            sync_r2(args.output, source["tracks"], os.environ)
        if args.publish:
            publish(args.repo, args.output, source["tracks"])
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Prepared manifest for {len(manifest['tracks'])} tracks")


if __name__ == "__main__":
    main()
