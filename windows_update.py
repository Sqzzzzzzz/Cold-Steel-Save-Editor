"""Hand a verified one-file build to Windows after the editor agrees to close."""

from contextlib import suppress
from dataclasses import dataclass
from hashlib import file_digest
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import mkdtemp
import time

from github_updates import Release, UpdateCancelled, UpdateError, download_update


HELPER = Path(__file__).with_name("install_update.ps1")


def can_install() -> bool:
    # Only the full single-file build bundles the replacement helper.
    return os.name == "nt" and getattr(sys, "frozen", False) and HELPER.is_file()


def confirm_startup():
    """Acknowledge a restarted build only after Qt starts processing events."""
    name = os.environ.pop("CS1_READY_EVENT", "")
    if not can_install() or not re.fullmatch(r"Local\\CS1-Ready-[a-f0-9]{32}", name):
        return
    import _winapi

    try:
        event = _winapi.OpenEventW(0x0002, False, name)  # EVENT_MODIFY_STATE
        try:
            _winapi.SetEvent(event)
        finally:
            _winapi.CloseHandle(event)
    except OSError:
        # A slow launch can outlive the helper's timeout.
        pass


def _clean_stage(stage: Path):
    # A scanner may briefly lock a cancelled download. Cleanup must not mask the result.
    for name in ("update.exe", "ready"):
        with suppress(OSError):
            (stage / name).unlink(missing_ok=True)
    with suppress(OSError):
        stage.rmdir()


@dataclass
class PendingInstall:
    stage: Path
    process: subprocess.Popen

    def commit(self):
        # An EOF without this message cancels the installation, including on a crash.
        with self.process.stdin as pipe:
            pipe.write(b"install\n")

    def cancel(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        _clean_stage(self.stage)


def prepare_update(release: Release, language: str, progress, cancelled) -> PendingInstall:
    if not can_install():
        raise UpdateError("The standalone Windows build is required.")
    target = Path(sys.executable).resolve()
    stage = Path(mkdtemp(prefix=".cs1-update-", dir=target.parent))
    try:
        with target.open("rb") as stream:
            current_hash = file_digest(stream, "sha256").hexdigest()
        new_hash = download_update(release, stage / "update.exe", progress, cancelled)
        if cancelled():
            raise UpdateCancelled()
        powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        # Only the bundled script is interpreted. Filenames are data, even with spaces or quotes.
        environment = os.environ.copy()
        # PowerShell 7 can export a module path incompatible with Windows PowerShell.
        environment.pop("PSMODULEPATH", None)
        process = subprocess.Popen(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", HELPER.read_text(encoding="utf-8")],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            cwd=target.parent, creationflags=subprocess.CREATE_NO_WINDOW,
            env=dict(environment, CS1_TARGET=str(target), CS1_STAGE=str(stage),
                     CS1_CURRENT_HASH=current_hash, CS1_NEW_HASH=new_hash,
                     CS1_VERSION=release.version, CS1_PID=str(os.getpid()), CS1_LANGUAGE=language,
                     PYINSTALLER_RESET_ENVIRONMENT="1"),
        )
    except Exception:
        _clean_stage(stage)
        raise

    pending = PendingInstall(stage, process)
    try:
        deadline = time.monotonic() + 20
        while not (stage / "ready").exists():
            if cancelled():
                raise UpdateCancelled()
            if process.poll() is not None or time.monotonic() >= deadline:
                raise UpdateError("The Windows update helper could not start.")
            time.sleep(0.1)
        return pending
    except Exception:
        pending.cancel()
        raise
