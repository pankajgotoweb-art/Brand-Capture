"""Check GitHub Releases and safely install verified Windows updates."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from app_version import APP_VERSION

UPDATES_REPOSITORY = "pankajgotoweb-art/Brand-Capture-Updates"
INSTALLER_ASSET_NAME = "BrandCapture_Setup.exe"
_RELEASES_API_URL = f"https://api.github.com/repos/{UPDATES_REPOSITORY}/releases?per_page=30"
_MAX_INSTALLER_SIZE = 1024 * 1024 * 1024
_VERSION_RE = re.compile(
    r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
UPDATE_CHECK_INTERVAL_SECONDS = 24 * 60 * 60
# GitHub serves release assets from these hosts after redirecting github.com.
_ALLOWED_DOWNLOAD_HOSTS = {
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
}
SILENT_INSTALLER_ARGS = (
    "/SILENT",
    "/SUPPRESSMSGBOXES",
    "/NORESTART",
    "/SP-",
    "/CLOSEAPPLICATIONS",
)


class UpdateError(RuntimeError):
    """Raised when an update cannot be retrieved or safely verified."""


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    release_title: str
    release_notes: str
    download_url: str
    sha256: str


def _version_key(value: str):
    match = _VERSION_RE.fullmatch(value.strip())
    if not match:
        return None

    prerelease = match.group(4)
    prerelease_key = ()
    if prerelease:
        identifiers = []
        for part in prerelease.split("."):
            if not part:
                return None
            if part.isdigit():
                if len(part) > 1 and part.startswith("0"):
                    return None
                identifiers.append((0, int(part)))
            else:
                identifiers.append((1, part))
        prerelease_key = tuple(identifiers)

    return (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        0 if prerelease else 1,
        prerelease_key,
    )


def _update_state_path() -> Path:
    root = Path(os.environ.get("APPDATA") or Path.home()) / "BrandCapture"
    return root / "update_state.json"


def startup_check_due() -> bool:
    """Limit automatic startup checks to once every 24 hours."""
    try:
        state = json.loads(_update_state_path().read_text(encoding="utf-8"))
        last_check = float(state.get("last_check_epoch", 0))
        return (time.time() - last_check) >= UPDATE_CHECK_INTERVAL_SECONDS
    except (OSError, ValueError, TypeError, AttributeError):
        return True


def record_startup_check() -> None:
    """Persist the time of a successful automatic check (separate from GUI settings)."""
    path = _update_state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"last_check_epoch": time.time()}), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        # A failed state write must never block normal application use.
        pass


def _trusted_download_url(value: str) -> bool:
    parsed = urlsplit(value)
    expected_path = f"/{UPDATES_REPOSITORY}/releases/download/"
    return (
        parsed.scheme == "https"
        and parsed.hostname == "github.com"
        and parsed.username is None
        and parsed.password is None
        and parsed.path.startswith(expected_path)
    )


def _fetch_releases() -> list[dict]:
    request = Request(
        _RELEASES_API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Brand-Capture-Updater",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urlopen(request, timeout=8) as response:
            payload = json.load(response)
    except Exception as exc:
        raise UpdateError(f"Could not check GitHub releases: {exc}") from exc

    if not isinstance(payload, list):
        raise UpdateError("GitHub returned an unexpected release list.")
    return [item for item in payload if isinstance(item, dict)]


def check_for_update(current_version: str = APP_VERSION) -> UpdateInfo | None:
    """Return the newest verified release newer than the installed version."""
    current_key = _version_key(current_version)
    if current_key is None:
        raise UpdateError(f"Invalid installed version: {current_version}")

    candidates = []
    for release in _fetch_releases():
        if release.get("draft"):
            continue

        tag = release.get("tag_name")
        if not isinstance(tag, str):
            continue
        version_key = _version_key(tag)
        if version_key is None or version_key <= current_key:
            continue

        # Stable installations receive stable updates; beta installations may
        # receive later beta builds and the eventual stable build.
        if current_key[3] == 1 and version_key[3] == 0:
            continue

        assets = release.get("assets")
        if not isinstance(assets, list):
            continue
        asset = next(
            (
                item
                for item in assets
                if isinstance(item, dict)
                and item.get("name") == INSTALLER_ASSET_NAME
                and item.get("state") == "uploaded"
            ),
            None,
        )
        if asset is None:
            continue

        digest = asset.get("digest")
        if not isinstance(digest, str) or not digest.startswith("sha256:"):
            continue
        expected_sha256 = digest.removeprefix("sha256:").lower()
        if not _SHA256_RE.fullmatch(expected_sha256):
            continue

        download_url = asset.get("browser_download_url")
        if not isinstance(download_url, str) or not _trusted_download_url(download_url):
            continue

        candidates.append(
            (
                version_key,
                UpdateInfo(
                    version=tag.removeprefix("v"),
                    release_title=str(release.get("name") or tag),
                    release_notes=str(release.get("body") or ""),
                    download_url=download_url,
                    sha256=expected_sha256,
                ),
            )
        )

    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def download_and_verify(
    update: UpdateInfo,
    progress_callback: Callable[[int, int], None] | None = None,
) -> Path:
    """Download the installer to a temp folder and verify its GitHub SHA-256 digest."""
    if not _trusted_download_url(update.download_url):
        raise UpdateError("The update download URL is not from the configured GitHub repository.")
    if not _SHA256_RE.fullmatch(update.sha256.lower()):
        raise UpdateError("The release does not contain a valid SHA-256 digest.")

    safe_version = re.sub(r"[^A-Za-z0-9._-]", "_", update.version)
    folder = Path(tempfile.gettempdir()) / "BrandCapture" / "updates"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"BrandCapture_Setup_{safe_version}.exe"
    partial = target.with_suffix(target.suffix + ".part")

    request = Request(
        update.download_url,
        headers={"User-Agent": "Brand-Capture-Updater"},
    )
    digest = hashlib.sha256()
    total = 0

    try:
        with urlopen(request, timeout=30) as response, partial.open("wb") as output:
            geturl = getattr(response, "geturl", None)
            if callable(geturl):
                final_url = urlsplit(str(geturl()))
                if final_url.scheme != "https" or final_url.hostname not in _ALLOWED_DOWNLOAD_HOSTS:
                    raise UpdateError("The installer download redirected to an untrusted location.")

            content_length = response.headers.get("Content-Length")
            expected_total = 0
            if content_length:
                try:
                    expected_total = int(content_length)
                    if expected_total > _MAX_INSTALLER_SIZE:
                        raise UpdateError("The installer exceeds the allowed download size.")
                except ValueError:
                    expected_total = 0

            while True:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > _MAX_INSTALLER_SIZE:
                    raise UpdateError("The installer exceeds the allowed download size.")
                digest.update(chunk)
                output.write(chunk)
                if progress_callback is not None:
                    try:
                        progress_callback(total, expected_total)
                    except Exception:
                        pass  # a UI callback must never abort a verified download

        if total == 0:
            raise UpdateError("The downloaded installer is empty.")
        if digest.hexdigest().lower() != update.sha256.lower():
            raise UpdateError("The installer SHA-256 digest did not match GitHub's release digest.")

        os.replace(partial, target)
        return target
    except UpdateError:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    except Exception as exc:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
        raise UpdateError(f"Could not download the update: {exc}") from exc


def launch_installer(installer_path: Path, silent: bool = True) -> None:
    """Start the verified setup program without invoking a shell.

    With ``silent`` the Inno Setup installer performs a quiet in-place upgrade
    and closes the running application if needed.
    """
    path = Path(installer_path)
    if not path.is_file() or path.suffix.lower() != ".exe":
        raise UpdateError("The verified installer file is missing.")
    command = [str(path)]
    if silent:
        command.extend(SILENT_INSTALLER_ARGS)
    subprocess.Popen(command, cwd=str(path.parent), close_fds=True)
