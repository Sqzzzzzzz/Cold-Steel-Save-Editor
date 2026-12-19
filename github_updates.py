"""Check stable GitHub releases and stage a verified standalone Windows editor."""

from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPException
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import TemporaryFile
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib


REPOSITORY = "Sqzzzzzzz/Cold-Steel-Save-Editor"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
LATEST_URL = f"{RELEASES}/latest"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
EXE_NAME = "Cold_Steel_I_Inventory_Editor.exe"
MAX_ARCHIVE = 128 * 1024 * 1024
MAX_EXE = 192 * 1024 * 1024
CHUNK_SIZE = 256 * 1024


class UpdateError(Exception):
    """The release could not be retrieved or verified."""


class UpdateCancelled(UpdateError):
    """The user cancelled the download."""


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    digest: str | None = None


@dataclass(frozen=True)
class Release:
    version: str
    archive: Asset
    manifest: Asset
    notes: str = ""


def release_notes(body: str, language: str) -> str:
    """Select the release's localized notes. Unstructured releases use their original text."""
    sections = {"en": [], "ru": [], "other": []}
    current = sections["other"]
    for line in body.splitlines():
        line = line.strip()
        heading = line.casefold()
        if heading in ("## installation", "## установка"):
            break
        if heading in ("## what's new", "## what’s new", "## что нового"):
            current = sections["ru" if heading == "## что нового" else "en"]
            continue
        if heading.startswith("# cold steel i inventory editor "):
            continue
        current.append(line)
    text = next(("\n".join(sections[key]).strip() for key in (language, "en", "ru", "other")
                 if any(sections[key])), "")
    text = re.sub(r"(?m)^#{1,6}\s+", "", text)
    text = re.sub(r"(?m)^[-*] +", "• ", text)
    # Do not rescan the rest of the line for each unmatched opening bracket.
    text = re.sub(r"!?\[([^\[\]\n]*)\]\(https?://[^\[)\n]*\)", r"\1", text)
    return text.replace("**", "").replace("`", "").strip()


class _ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc not in (
            "release-assets.githubusercontent.com", "objects.githubusercontent.com",
        ):
            raise UpdateError("Unexpected GitHub redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _chunks(url, limit, seconds, cancelled=None):
    deadline = monotonic() + seconds
    request = Request(url, headers={"User-Agent": "Cold-Steel-I-Inventory-Editor"})
    with build_opener(_ReleaseRedirect()).open(request, timeout=10) as response:
        if response.status != 200:
            raise UpdateError("Unexpected GitHub response.")
        while True:
            if cancelled and cancelled():
                raise UpdateCancelled()
            if monotonic() > deadline:
                raise UpdateError("GitHub download timed out.")
            block = response.read1(CHUNK_SIZE)
            if not block:
                break
            limit -= len(block)
            if limit < 0:
                raise UpdateError("GitHub response exceeds the expected size.")
            yield block


def _version_numbers(version: str) -> tuple[int, ...]:
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,5}){2}", version):
        raise UpdateError("Invalid version number.")
    return tuple(map(int, version.split(".")))


def _asset(assets: list, tag: str, name: str, limit: int) -> Asset:
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
    if len(matches) != 1:
        raise UpdateError("Missing or duplicate release asset.")
    asset = matches[0]
    size, digest = asset.get("size"), asset.get("digest")
    if (asset.get("state") != "uploaded" or type(size) is not int or not 0 < size <= limit
            or asset.get("browser_download_url") != f"{RELEASES}/download/{tag}/{name}"
            or (digest is not None and not re.fullmatch("sha256:[a-f0-9]{64}", str(digest)))):
        raise UpdateError("Invalid GitHub release asset.")
    return Asset(name, size, digest)


def check_for_update(current_version: str) -> Release | None:
    try:
        data = json.loads(b"".join(_chunks(API_URL, 1024 * 1024, 20)))
    except (HTTPException, OSError, ValueError, RecursionError) as exc:
        raise UpdateError("Could not check the latest release.") from exc
    if not isinstance(data, dict):
        raise UpdateError("Invalid release metadata.")
    if data.get("draft") is True or data.get("prerelease") is True:
        return None
    tag = data.get("tag_name")
    if (data.get("draft") is not False or data.get("prerelease") is not False
            or not isinstance(tag, str) or not tag.startswith("v")):
        raise UpdateError("Invalid release metadata.")
    version = tag[1:]
    if _version_numbers(version) <= _version_numbers(current_version):
        return None
    assets = data.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("Invalid release assets.")
    name = f"Cold-Steel-I-Inventory-Editor-{tag}-windows-x64-onefile.zip"
    notes = data.get("body")
    return Release(version, _asset(assets, tag, name, MAX_ARCHIVE), _asset(assets, tag, "SHA256SUMS.txt", 4096),
                   notes if isinstance(notes, str) else "")


def _download_asset(version, asset, output, cancelled, progress=None):
    if cancelled():
        raise UpdateCancelled()
    url = f"{RELEASES}/download/v{version}/{asset.name}"
    digest = sha256()
    received = 0
    reported = 0
    for block in _chunks(url, asset.size, 300 if progress else 20, cancelled):
        digest.update(block)
        output.write(block)
        received += len(block)
        if progress and (received == asset.size or received - reported >= CHUNK_SIZE):
            progress(received, asset.size)
            reported = received
    if received != asset.size or (asset.digest and asset.digest != f"sha256:{digest.hexdigest()}"):
        raise UpdateError("Release asset size or checksum mismatch.")
    return digest.hexdigest()


def _copy_exe(source, destination, size, cancelled):
    digest = sha256()
    output = destination.open("xb")
    try:
        with output:
            while block := source.read(CHUNK_SIZE):
                if cancelled():
                    raise UpdateCancelled()
                if not output.tell():
                    pe = int.from_bytes(block[60:64], "little")
                    if (block[:2] != b"MZ" or block[pe:pe + 6] != b"PE\0\0\x64\x86"
                            or block[pe + 92:pe + 94] != b"\x02\x00"):
                        raise UpdateError("Expected a Windows x64 GUI executable.")
                output.write(block)
                digest.update(block)
            if output.tell() != size:
                raise UpdateError("Truncated executable.")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return digest.hexdigest()


def _extract_exe(archive, destination, cancelled):
    with ZipFile(archive) as files:
        if files.namelist() != [EXE_NAME]:
            raise UpdateError("Unexpected files in the release archive.")
        info = files.getinfo(EXE_NAME)
        if (info.orig_filename != EXE_NAME or not 0 < info.file_size <= MAX_EXE
                or info.compress_type not in (ZIP_DEFLATED, ZIP_STORED) or info.flag_bits & 1):
            raise UpdateError("Invalid executable in the release archive.")
        with files.open(info) as source:
            return _copy_exe(source, destination, info.file_size, cancelled)


def download_update(release: Release, destination: Path, progress, cancelled) -> str:
    """Stage a new EXE at an unused path and return its SHA-256 for the installer."""
    try:
        with BytesIO() as manifest, TemporaryFile() as archive:
            _download_asset(release.version, release.manifest, manifest, cancelled)
            expected, _, name = manifest.getvalue().decode("ascii").strip().partition("  ")
            if name != release.archive.name or not re.fullmatch("[a-f0-9]{64}", expected):
                raise UpdateError("Invalid SHA-256 manifest.")
            digest = _download_asset(release.version, release.archive, archive, cancelled, progress)
            if digest != expected:
                raise UpdateError("Release archive checksum mismatch.")
            return _extract_exe(archive, destination, cancelled)
    except (HTTPException, OSError, ValueError, BadZipFile, EOFError, zlib.error, NotImplementedError) as exc:
        raise UpdateError("Could not download or unpack the release.") from exc
