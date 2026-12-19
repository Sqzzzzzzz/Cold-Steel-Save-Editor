"""Check the shipped ZIP, then start its extracted EXE with a system-only PATH."""

import argparse
from hashlib import file_digest
import os
from pathlib import Path
import shutil
from struct import pack, unpack_from
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from build_preview import ART, NAME, ROOT
from github_updates import Asset, Release
from package_release import README_SCREENSHOTS, archive_name, read_embedded_archive
from qt_backend import ITEM_TABLE
from test_cs1 import make_save
from version import VERSION
import windows_update


def verify_installer(exe: Path):
    """Run the Windows handoff on disposable files, with and without a startup acknowledgement."""
    release = Release(VERSION, Asset("local.zip", 0), Asset("SHA256SUMS.txt", 0))
    with exe.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()

    def stage_local_archive(release, destination, progress, cancelled):
        shutil.copyfile(exe, destination)
        return digest

    script = windows_update.HELPER.read_text(encoding="utf-8")
    launch = "$next = [Diagnostics.Process]::Start($start)"
    dialog = "[void][Windows.Forms.MessageBox]::Show($message, 'Cold Steel I Inventory Editor')"
    replace = "[IO.File]::Replace($candidate, $target, $backup)"
    rollback = "[IO.File]::Replace($backup, $target, $candidate)"
    if any(script.count(step) != 1 for step in (launch, dialog, replace, rollback)):
        raise ValueError("Installer changed. Check the noninteractive test hooks before launching it.")
    cases = (("--version", 1, None), ("--smoke-test-clean", 0, None),
             ("--smoke-test-clean", 1, replace), ("--version", 1, rollback))
    for argument, expected_code, concurrent in cases:
        with TemporaryDirectory(prefix="CS1 test [обновление] ") as directory:
            root = Path(directory)
            target = root / exe.name
            previous = b"previous build"
            target.write_bytes(previous)
            # Use a noninteractive launch and suppress the expected error dialog.
            helper = root / "test.ps1"
            # Opening the installed EXE for writing must fail between verification and launch.
            probe = ("try { $probe = [IO.File]::OpenWrite($target); $probe.Dispose(); "
                     "throw 'Write lock missing.' } catch [IO.IOException] { }")
            test_script = script.replace(launch, f"{probe}\n$start.Arguments = '{argument}'\n{launch}")
            test_script = test_script.replace(dialog, "[IO.File]::WriteAllText($target + '.message', $message)")
            if concurrent:
                # Another writer updates the target after the install or rollback hash check.
                inject = "[IO.File]::WriteAllText($target, 'concurrent build')"
                test_script = test_script.replace(concurrent, f"{inject}\n{concurrent}")
                if concurrent == replace:
                    previous = b"concurrent build"
            helper.write_text(test_script + "\nif ($next) { $next.WaitForExit() }\n", encoding="utf-8")
            with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as parent:
                try:
                    with (patch.object(sys, "executable", str(target)), patch.object(os, "getpid", return_value=parent.pid),
                          patch.dict(os.environ, {"PSModulePath": str(root)}),
                          patch.object(windows_update, "HELPER", helper),
                          patch.object(windows_update, "can_install", return_value=True),
                          patch.object(windows_update, "download_update", side_effect=stage_local_archive)):
                        pending = windows_update.prepare_update(release, "en", None, lambda: False)
                    pending.commit()
                finally:
                    parent.communicate(b"exit\n", timeout=10)
            code = pending.process.wait(timeout=90)
            if code != expected_code or pending.stage.exists() != (concurrent == rollback):
                raise ValueError(f"Unexpected installer result for {argument}: {code}")
            if concurrent == rollback:
                recovery = pending.stage / "update.exe"
                message = Path(str(target) + ".message").read_text(encoding="utf-8")
                if recovery.read_bytes() != b"concurrent build" or str(recovery) not in message:
                    raise ValueError("Rollback did not preserve and report the competing build.")
            if code == 1 and target.read_bytes() != previous:
                raise ValueError("The installer did not restore the previous build.")
            if code == 0 and target.read_bytes() != exe.read_bytes():
                raise ValueError("The installer did not install the verified build.")


def verify(directory: Path, *, full_theme: bool, save: Path | None, onefile: bool = False) -> None:
    archive = directory / archive_name(without_assets=not full_theme, onefile=onefile)
    expected, filename = (directory / "SHA256SUMS.txt").read_text(encoding="ascii").strip().split("  ", 1)
    with archive.open("rb") as stream:
        if filename != archive.name or file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Release archive checksum mismatch.")
    with TemporaryDirectory(prefix="cs1-package-test-") as temporary:
        root = Path(temporary)
        exe_name = f"{NAME}.exe"
        with ZipFile(archive) as files:
            if onefile and files.namelist() != [exe_name]:
                raise ValueError("Expected only the standalone executable in the ZIP.")
            if any(Path(member).suffix.lower() in {".zip", ".dat", ".bak", ".log"} for member in files.namelist()):
                raise ValueError("Unexpected nested archive or test data in release.")
            files.extractall(root)
        bundle = root if onefile else root / NAME
        if not onefile:
            for screenshot in README_SCREENSHOTS:
                if (bundle / screenshot).read_bytes() != (ROOT / screenshot).read_bytes():
                    raise ValueError(f"Bundled screenshot differs from the release source: {screenshot}")
        exe = bundle / exe_name
        binary = exe.read_bytes()
        pe = unpack_from("<I", binary, 0x3C)[0]
        if (binary[:2] != b"MZ" or binary[pe:pe + 4] != b"PE\0\0"
                or unpack_from("<H", binary, pe + 4)[0] != 0x8664
                or unpack_from("<H", binary, pe + 24 + 68)[0] != 2):
            raise ValueError("Expected a Windows x64 executable with the GUI subsystem.")
        if onefile:
            embedded, members = read_embedded_archive(exe)
            for notice in ("LICENSE", "LICENSE.txt", "GPL-3.0-only.txt", "LGPL-3.0-only.txt", "README.md"):
                if f"licenses/{notice}" not in members:
                    raise FileNotFoundError(f"Missing embedded license or notice: {notice}")

            def read_resource(name):
                member = members.get(name)
                return embedded.extract(member) if member is not None else None

            has_assets = any(name.startswith("assets/") for name in members)
        else:
            internal = bundle / "_internal"

            def read_resource(name):
                path = internal / name
                return path.read_bytes() if path.is_file() else None

            has_assets = (internal / "assets").exists()

        if read_resource("PySide6/translations/qtbase_ru.qm") is None:
            raise FileNotFoundError("The Qt Russian translation is missing.")
        if full_theme:
            if onefile and read_resource("install_update.ps1") != windows_update.HELPER.read_bytes():
                raise ValueError("Missing or incorrect update helper.")
            for name in ART:
                if read_resource(f"assets/{name}") != (ROOT / "assets" / name).read_bytes():
                    raise ValueError(f"Bundled asset missing or differs from the release source: {name}")
        elif has_assets:
            raise ValueError("The portable package contains local assets.")
        system = Path(os.environ["SystemRoot"])
        environment = {key: value for key, value in os.environ.items()
                       if not key.upper().startswith(("PYTHON", "QT_"))}
        environment["PATH"] = os.pathsep.join(map(str, (system / "System32", system)))
        subprocess.run([str(exe), "--smoke-test-clean"], cwd=bundle, env=environment, timeout=25, check=True)
        copy = root / "test-slot.dat"
        args = ["--smoke-test" if full_theme else "--smoke-test-portable", "--save", str(copy)]
        if save is None:
            game = root / "game-fixture"
            table = game / ITEM_TABLE
            table.parent.mkdir(parents=True)
            metadata = bytearray(46)
            metadata[0], metadata[39] = 0x81, 99
            table.write_bytes(pack("<H", 1) + b"item\0\0\0" + bytes(4) + b"SL\0" + metadata
                              + b"Sample Recovery Item\0Restores health\0")
            snapshot = make_save((0, 2))
            args += ["--game", str(game)]
        else:
            snapshot = save.read_bytes()
        copy.write_bytes(snapshot)
        subprocess.run([str(exe), *args], cwd=bundle, env=environment, timeout=25, check=True)
        if copy.read_bytes() != snapshot or (save is not None and save.read_bytes() != snapshot):
            raise ValueError("A smoke test changed the save or its copy.")
        if full_theme and onefile:
            verify_installer(exe)
    print(f"Verified archive, checksum and startup: {archive.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--full-theme", action="store_true")
    parser.add_argument("--save", type=Path)
    parser.add_argument("--onefile", action="store_true", help="Verify the ZIP contains only the bundled EXE")
    args = parser.parse_args()
    verify(args.directory, full_theme=args.full_theme, save=args.save, onefile=args.onefile)
