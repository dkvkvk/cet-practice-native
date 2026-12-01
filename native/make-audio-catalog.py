"""Index the pinned official ZIP against the audio in the verified native archive."""

import argparse
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile


class ArchiveTail(io.RawIOBase):
    def __init__(self, length, tail):
        self.length, self.tail = length, tail
        self.start = length - len(tail)
        self.position = 0

    def seek(self, offset, whence=io.SEEK_SET):
        self.position = (0, self.position, self.length)[whence] + offset
        return self.position

    def tell(self):
        return self.position

    def read(self, size=-1):
        if self.position < self.start:
            raise ValueError("More of the original archive is needed to read its directory.")
        start = self.position - self.start
        data = self.tail[start:] if size < 0 else self.tail[start:start + size]
        self.position += len(data)
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_size", type=int)
    parser.add_argument("official_tail", type=Path)
    parser.add_argument("verified_native_zip", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = {}
    tail = ArchiveTail(args.archive_size, args.official_tail.read_bytes())
    with ZipFile(tail) as official, ZipFile(args.verified_native_zip) as local:
        for info in official.infolist():
            prefix = "CET-Practice/resources/"
            if not info.filename.startswith(prefix) or not info.filename.endswith(".m4a"):
                continue
            asset = local.getinfo(info.filename)
            if (asset.CRC, asset.file_size) != (info.CRC, info.file_size):
                raise ValueError("Local audio differs from the official ZIP: " + info.filename)
            digest = hashlib.sha256()
            with local.open(asset) as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            result[info.filename[len(prefix):]] = {
                "header": info.header_offset,
                "packed": info.compress_size,
                "bytes": info.file_size,
                "method": info.compress_type,
                "sha256": digest.hexdigest(),
            }
    if len(result) != 76:
        raise ValueError("Expected 76 official listening files.")
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Indexed", len(result), "listening files.")


if __name__ == "__main__":
    main()
