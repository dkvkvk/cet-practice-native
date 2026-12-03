"""Regression tests for resuming and verifying a downloaded installer."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock

import httpx

from updater import RELEASES, Update, fetch_installer, installer_name


class InterruptedStream(httpx.SyncByteStream):
    def __init__(self, chunk):
        self.chunk = chunk

    def __iter__(self):
        yield self.chunk
        raise httpx.ReadError("Connection interrupted")


class InstallerChecks(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.payload = b"MZ" + b"a" * 16382 + b"b" * 20000
        self.offset = 16384
        version = "2.99.0"
        filename = installer_name(version)
        self.update = Update(version, filename, f"{RELEASES}/download/v{version}/{filename}",
                             len(self.payload), sha256(self.payload).hexdigest())
        self.stop = Mock()
        self.stop.is_set.return_value = False
        self.stop.wait.return_value = False
        self.progress = []
        self.ranges = []

    def fetch(self, respond, update=None):
        def transport(request):
            self.ranges.append(request.headers.get("Range"))
            return respond(request)

        return fetch_installer(update or self.update, self.directory, self.progress.append,
                               self.stop, httpx.MockTransport(transport))

    def test_resumes_interrupted_stream_with_range(self):
        def respond(request):
            if "Range" not in request.headers:
                return httpx.Response(200, stream=InterruptedStream(self.payload[:self.offset]))
            headers = {"Content-Range": f"bytes {self.offset}-{len(self.payload) - 1}/{len(self.payload)}"}
            return httpx.Response(206, headers=headers, content=self.payload[self.offset:])

        result = self.fetch(respond)
        self.assertEqual(self.ranges, [None, f"bytes={self.offset}-"])
        self.assertEqual(result.read_bytes(), self.payload)
        self.assertEqual(self.progress[-1], 100)
        self.assertEqual(self.progress, sorted(self.progress))
        self.assertEqual(list(self.directory.iterdir()), [result])

    def test_retries_when_connection_breaks_before_first_byte(self):
        def respond(_request):
            if len(self.ranges) < 3:
                raise httpx.ConnectError("Could not connect")
            return httpx.Response(200, content=self.payload)

        self.assertEqual(self.fetch(respond).read_bytes(), self.payload)
        self.assertEqual(self.ranges, [None, None, None])
        self.assertEqual([call.args[0] for call in self.stop.wait.call_args_list], [1.0, 2.0])

    def test_restarts_when_server_ignores_range(self):
        def respond(request):
            if "Range" not in request.headers:
                return httpx.Response(200, stream=InterruptedStream(self.payload[:self.offset]))
            return httpx.Response(200, content=self.payload)

        self.assertEqual(self.fetch(respond).read_bytes(), self.payload)
        self.assertEqual(self.ranges, [None, f"bytes={self.offset}-"])

    def test_sha256_failure_removes_partial_and_preserves_existing_installer(self):
        target = self.directory / self.update.filename
        target.write_bytes(b"previous installer")
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            self.fetch(lambda _: httpx.Response(200, content=self.payload), replace(self.update, digest="0" * 64))
        self.assertEqual(target.read_bytes(), b"previous installer")
        self.assertEqual(list(self.directory.iterdir()), [target])


if __name__ == "__main__":
    main(verbosity=2)
