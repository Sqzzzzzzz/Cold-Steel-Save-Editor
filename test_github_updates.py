"""Offline tests for the GitHub release and archive boundary."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.request import Request
from zipfile import ZIP_DEFLATED, ZipFile

import github_updates as updates


TAG = "v1.0.10"
ARCHIVE = f"Cold-Steel-I-Inventory-Editor-{TAG}-windows-x64-onefile.zip"
MANIFEST = "SHA256SUMS.txt"


def make_zip(name=updates.EXE_NAME, *, extra=False, binary=None):
    if binary is None:
        binary = bytearray(512)
        binary[:2] = b"MZ"
        binary[60:64] = (128).to_bytes(4, "little")
        binary[128:134] = b"PE\0\0\x64\x86"
        binary[220:222] = b"\x02\x00"
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(name, binary)
        if extra:
            archive.writestr("other.exe", b"")
    return stream.getvalue()


class UpdateTests(TestCase):
    def setUp(self):
        self.destination = Path(self.enterContext(TemporaryDirectory())) / "new.exe"
        self.open = self.enterContext(patch("github_updates.build_opener")).return_value.open
        self.open.side_effect = self.response
        self.prepare(make_zip())

    def prepare(self, archive, manifest=None):
        checksum = sha256(archive).hexdigest()
        self.files = {
            ARCHIVE: archive,
            MANIFEST: manifest or f"{checksum}  {ARCHIVE}\r\n".encode("ascii"),
        }
        assets = [
            {"name": name, "size": len(data), "state": "uploaded",
             "browser_download_url": f"{updates.RELEASES}/download/{TAG}/{name}",
             "digest": "sha256:" + sha256(data).hexdigest()}
            for name, data in self.files.items()
        ]
        self.metadata = {"tag_name": TAG, "draft": False, "prerelease": False, "assets": assets}

    def response(self, request, timeout):
        self.assertGreater(timeout, 0)
        if request.full_url == updates.API_URL:
            data = json.dumps(self.metadata).encode()
        else:
            name = request.full_url.rsplit("/", 1)[1]
            self.assertEqual(request.full_url, f"{updates.RELEASES}/download/{TAG}/{name}")
            data = self.files[name]
        stream = BytesIO(data)
        stream.status = 200
        return stream

    def download(self, cancelled=lambda: False):
        self.progress = []
        release = updates.check_for_update("1.0.9")
        return updates.download_update(release, self.destination, lambda n, size: self.progress.append((n, size)), cancelled)

    def test_numeric_version_order_and_stable_releases_only(self):
        self.assertEqual(updates.check_for_update("1.0.9").version, "1.0.10")
        for current in ("1.0.10", "1.1.0", "2.0.0"):
            self.assertIsNone(updates.check_for_update(current))
        for field in ("draft", "prerelease"):
            with patch.dict(self.metadata, {field: True}):
                self.assertIsNone(updates.check_for_update("1.0.9"))
        with patch.dict(self.metadata, tag_name="v1.0.11-rc1"), self.assertRaises(updates.UpdateError):
            updates.check_for_update("1.0.9")

    def test_release_notes_use_the_requested_language_and_exclude_installation(self):
        body = ("# Cold Steel I Inventory Editor v1.0.10\r\n\r\n## What's new\r\n"
                "- Fixed **loading** ([issue #1](https://github.com/example)).\r\n"
                "## Что нового\r\n- Исправлена загрузка.\r\n## Installation\r\nDownload ZIP.")
        self.metadata["body"] = body
        release = updates.check_for_update("1.0.9")
        self.assertEqual(updates.release_notes(release.notes, "en"), "• Fixed loading (issue #1).")
        self.assertEqual(updates.release_notes(release.notes, "ru"), "• Исправлена загрузка.")
        self.assertEqual(updates.release_notes("## What's new\n- Bug fix", "ru"), "• Bug fix")
        self.assertEqual(updates.release_notes("Previous format", "en"), "Previous format")
        self.metadata["body"] = None
        self.assertEqual(updates.check_for_update("1.0.9").notes, "")

    def test_invalid_assets_and_network_errors(self):
        archive = self.metadata["assets"][0]
        for values in ({"size": updates.MAX_ARCHIVE + 1}, {"state": "new"}, {"digest": "bogus"},
                       {"browser_download_url": "https://github.com/other/project"}, {"name": "other.zip"}):
            with self.subTest(values=values), patch.dict(archive, values), self.assertRaises(updates.UpdateError):
                updates.check_for_update("1.0.9")
        self.metadata["assets"].append(archive)
        with self.assertRaises(updates.UpdateError):
            updates.check_for_update("1.0.9")
        self.open.side_effect = TimeoutError()
        with self.assertRaises(updates.UpdateError):
            updates.check_for_update("1.0.9")

    def test_unmatched_brackets_do_not_swallow_the_next_release_link(self):
        prefix = "[" * 30000
        self.assertEqual(updates.release_notes(prefix + "[fix](https://github.com/fix)", "en"),
                         prefix + "fix")

    def test_offsite_and_insecure_redirects_are_rejected(self):
        handler = updates._ReleaseRedirect()
        for url in ("http://release-assets.githubusercontent.com/file", "https://github.com.example/file",
                    "https://release-assets.githubusercontent.com@other.example/file"):
            with self.subTest(url=url), self.assertRaises(updates.UpdateError):
                handler.redirect_request(Request(updates.API_URL), None, 302, "", {}, url)

    def test_verified_download_and_existing_file(self):
        self.metadata["assets"].append({"name": "stable-alias.zip"})
        with ZipFile(BytesIO(self.files[ARCHIVE])) as archive:
            expected = archive.read(updates.EXE_NAME)
        self.assertEqual(self.download(), sha256(expected).hexdigest())
        self.assertEqual(self.destination.read_bytes(), expected)
        size = len(self.files[ARCHIVE])
        self.assertEqual(self.progress[-1], (size, size))
        self.destination.write_bytes(b"existing file")
        with self.assertRaises(updates.UpdateError):
            self.download()
        self.assertEqual(self.destination.read_bytes(), b"existing file")

    def test_both_api_digests_and_manifest_are_checked(self):
        for asset in self.metadata["assets"]:
            with patch.dict(asset, digest="sha256:" + "0" * 64), self.assertRaises(updates.UpdateError):
                self.download()
        for line in ("0" * 64 + "  " + ARCHIVE, sha256(self.files[ARCHIVE]).hexdigest() + "  other.zip"):
            self.prepare(make_zip(), line.encode())
            with self.assertRaises(updates.UpdateError):
                self.download()
        self.assertFalse(self.destination.exists())

    def test_invalid_archive_or_executable_does_not_leave_output(self):
        for data in (b"not a zip", make_zip("../other.exe"), make_zip(extra=True), make_zip(binary=b"bad")):
            self.prepare(data)
            with self.assertRaises(updates.UpdateError):
                self.download()
            self.assertFalse(self.destination.exists())
        self.prepare(make_zip())
        with patch.object(updates, "MAX_EXE", 100), self.assertRaises(updates.UpdateError):
            self.download()

    def test_truncated_oversized_and_cancelled_downloads(self):
        original = self.files[ARCHIVE]
        for data in (original[:-1], original + b"x"):
            with patch.dict(self.files, {ARCHIVE: data}), self.assertRaises(updates.UpdateError):
                self.download()
        for cancelled in (lambda: True, lambda: bool(self.progress), self.destination.exists):
            with self.assertRaises(updates.UpdateCancelled):
                self.download(cancelled)
            self.assertFalse(self.destination.exists())
