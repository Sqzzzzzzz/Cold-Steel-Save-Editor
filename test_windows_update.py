"""Verify the boundary between the editor and its Windows helper."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

import windows_update as updater
from github_updates import Asset, Release


@skipUnless(os.name == "nt", "Windows installer")
class WindowsUpdateTests(TestCase):
    def test_helper_gets_a_clean_module_path_and_can_cancel_a_locked_download(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        # Exercise path expansion even when Windows TEMP has no short (8.3) alias.
        target = root / ".." / root.name / "editor.exe"
        target.write_bytes(b"old")
        release = Release("1.2.0", Asset("archive", 1), Asset("manifest", 1))

        def download(release, path, progress, cancelled):
            path.write_bytes(b"new")
            return "hash"

        def start(args, **options):
            env = options["env"]
            self.assertNotIn("PSMODULEPATH", {key.upper() for key in env})
            self.assertEqual(env["PYINSTALLER_RESET_ENVIRONMENT"], "1")
            self.assertEqual(env["CS1_TARGET"], str(target.resolve()))
            (Path(env["CS1_STAGE"]) / "ready").touch()
            return process

        with (patch.dict(os.environ, {"PSModulePath": str(root)}),
              patch.object(updater.sys, "executable", str(target)),
              patch.object(updater, "can_install", return_value=True),
              patch.object(updater, "download_update", side_effect=download),
              patch.object(updater.subprocess, "Popen", side_effect=start) as launch):
            process = launch.return_value
            pending = updater.prepare_update(release, "en", None, lambda: False)
        with (pending.stage / "update.exe").open("rb") as locked:
            pending.cancel()
            self.assertEqual(locked.read(), b"new")
        process.stdin.write.assert_not_called()
        process.stdin.close.assert_called_once()
        self.assertEqual(target.read_bytes(), b"old")
        self.assertFalse((pending.stage / "ready").exists())
