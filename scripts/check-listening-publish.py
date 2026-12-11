"""Validate public manifest injection and optional R2 synchronization without credentials."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
from subprocess import CompletedProcess
import unittest
from unittest.mock import patch


spec = spec_from_file_location("listening_publisher", Path(__file__).with_name("publish-listening-tracks.py"))
publisher = module_from_spec(spec)
spec.loader.exec_module(publisher)


class PublishChecks(unittest.TestCase):
    def test_new_release_uses_the_creation_response_id_without_waiting_for_list_refresh(self):
        commands = []
        track = {"filename": "track.m4a", "sha256": "a" * 64, "bytes": 200}
        uploaded = False

        def gh(*args):
            nonlocal uploaded
            commands.append(args)
            if args[:2] == ("api", "--paginate"):
                return "[[]]"
            if args[:3] == ("api", "--method", "POST"):
                return "123"
            if args == ("api", "repos/owner/repo/releases/123/assets?per_page=100"):
                return json.dumps([{"name": track["filename"], "size": track["bytes"], "state": "uploaded",
                                    "digest": "sha256:" + track["sha256"]}]) if uploaded else "[]"
            uploaded = uploaded or args[:2] == ("release", "upload")
            return ""

        with patch.object(publisher, "gh", side_effect=gh):
            publisher.publish("owner/repo", Path("audio"), {"track": track})
        self.assertTrue(uploaded)
        self.assertEqual(sum(cmd[:2] == ("api", "--paginate") for cmd in commands), 1)
        self.assertEqual(commands[-1][:2], ("release", "edit"))

    def test_public_default_is_refreshed_or_removed(self):
        source = {"version": 1, "defaultBase": "https://old.example/", "tracks": {}}
        result = publisher.with_default(source, "https://cdn.example/cet")
        self.assertEqual(result["defaultBase"], "https://cdn.example/cet/")
        self.assertNotIn("defaultBase", publisher.with_default(source, ""))
        for url in ["javascript:payload", "https://id:token@cdn.example", "https://cdn.example/?secret=sample",
                    "https://cdn.example/#key", "http://cdn.example/"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                publisher.with_default(source, url)

    def test_missing_r2_settings_skip_all_network_commands(self):
        with patch.object(publisher.subprocess, "run") as run:
            publisher.sync_r2(Path("assets"), {}, {"R2_ENDPOINT": "https://storage.example/"})
        run.assert_not_called()

    def test_r2_uploads_only_missing_or_changed_files_and_uses_environment_credentials(self):
        secrets = {"R2_ENDPOINT": "https://storage.example", "R2_BUCKET": "recordings",
                   "R2_ACCESS_KEY_ID": "test-access-key", "R2_SECRET_ACCESS_KEY": "test-secret"}
        tracks = {name: {"filename": name + ".m4a", "sha256": "a" * 64, "bytes": 200}
                  for name in ("cached", "changed", "new")}
        uploads = []

        def aws(args, *, env, **options):
            self.assertEqual(env["AWS_ACCESS_KEY_ID"], secrets["R2_ACCESS_KEY_ID"])
            self.assertEqual(env["AWS_SECRET_ACCESS_KEY"], secrets["R2_SECRET_ACCESS_KEY"])
            self.assertNotIn(secrets["R2_SECRET_ACCESS_KEY"], args)
            self.assertEqual(args[:4], ["aws", "--endpoint-url", "https://storage.example/", "s3api"])
            filename = args[args.index("--key") + 1]
            if args[4] == "head-object":
                if filename == "new.m4a":
                    return CompletedProcess(args, 254, "", "An error occurred (404) when calling the HeadObject operation")
                checksum = tracks["cached"]["sha256"] if filename == "cached.m4a" else "old"
                return CompletedProcess(args, 0, json.dumps({"Metadata": {"sha256": checksum}, "ContentLength": 200}), "")
            self.assertEqual(args[4], "put-object")
            self.assertEqual(args[args.index("--content-type") + 1], "audio/mp4")
            self.assertEqual(args[args.index("--metadata") + 1], "sha256=" + tracks["cached"]["sha256"])
            uploads.append(filename)
            return CompletedProcess(args, 0, "{}", "")

        with patch.object(publisher.subprocess, "run", side_effect=aws):
            publisher.sync_r2(Path("assets"), tracks, secrets)
        self.assertCountEqual(uploads, ["changed.m4a", "new.m4a"])


if __name__ == "__main__":
    unittest.main()
