"""Prepare verified M4A files and publish them as individual Release assets."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
TAG = "cet-listening-tracks-v1.5.0"
REPO = "dkvkvk/verba-folio"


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
    releases = ["api", "--paginate", f"repos/{repo}/releases"]
    release_id = gh(*releases, "--jq", f'.[] | select(.tag_name == "{TAG}") | .id')
    if not release_id:
        gh("release", "create", TAG, "--repo", repo, "--draft", "--latest=false",
           "--title", "CET 听力分轨 · v1.5.0", "--notes-file", str(ROOT / "LICENSE-NOTICE.md"))
        release_id = gh(*releases, "--jq", f'.[] | select(.tag_name == "{TAG}") | .id')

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
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=ROOT / "web/listening-manifest.json")
    parser.add_argument("--repo", default=REPO)
    parser.add_argument("--upstream-app-zip", action="store_true", help="Test using an original Windows WithAudio archive")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    tracks = prepare(args.archive, args.output, args.repo, args.upstream_app_zip)
    if args.publish:
        publish(args.repo, args.output, tracks)
    args.manifest.write_text(json.dumps({"version": 1, "tracks": tracks}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Prepared {len(tracks)} verified tracks")


if __name__ == "__main__":
    main()
