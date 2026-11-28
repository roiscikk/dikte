import logging
import os
import subprocess
import sys
import tempfile
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

import httpx

from version import APP_VERSION, GITHUB_RELEASES_API, GITHUB_RELEASES_PAGE

log = logging.getLogger("dikte")


@dataclass
class ReleaseInfo:
    version: str
    tag_name: str
    html_url: str
    asset_name: str
    download_url: str
    notes: str


def is_compiled_exe() -> bool:
    """True when running as a Nuitka or PyInstaller compiled Windows .exe."""
    return bool(getattr(sys, "frozen", False)) or ("__compiled__" in globals()) or (
        Path(sys.executable).name.lower() == "dikte.exe"
    )


def _parse_version(v: str) -> Tuple[int, ...]:
    clean = (v or "0.0.0").strip().lstrip("vV")
    clean = clean.split("-")[0]
    nums = []
    for part in clean.split("."):
        try:
            nums.append(int(part))
        except ValueError:
            nums.append(0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    return _parse_version(latest) > _parse_version(current)


def check_for_update(timeout: float = 8.0) -> Tuple[Optional[ReleaseInfo], Optional[str]]:
    """Query GitHub Releases API for the latest release.
    Returns (ReleaseInfo_if_newer_else_None, error_message_if_failed_else_None)."""
    try:
        r = httpx.get(
            GITHUB_RELEASES_API,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"Dikte/{APP_VERSION}",
            },
            timeout=timeout,
            follow_redirects=True,
        )
        if r.status_code == 404:
            return None, None  # No releases published yet
        r.raise_for_status()
        data = r.json()

        tag = (data.get("tag_name") or "").strip()
        if not tag or not is_newer_version(tag, APP_VERSION):
            return None, None

        # Prefer standalone Windows .exe asset
        asset_name = ""
        download_url = ""
        for asset in data.get("assets", []) or []:
            name = str(asset.get("name") or "")
            url = str(asset.get("browser_download_url") or "")
            if name.lower().endswith(".exe") and url:
                asset_name = name
                download_url = url
                break

        return (
            ReleaseInfo(
                version=tag.lstrip("vV"),
                tag_name=tag,
                html_url=str(data.get("html_url") or GITHUB_RELEASES_PAGE),
                asset_name=asset_name,
                download_url=download_url,
                notes=str(data.get("body") or "").strip(),
            ),
            None,
        )
    except Exception as exc:
        log.warning("Update check failed: %s", exc)
        return None, str(exc)


def download_and_install_update(
    release: ReleaseInfo,
    on_progress: Optional[Callable[[int], None]] = None,
) -> Tuple[bool, str]:
    """Download the new Dikte.exe from GitHub Releases and swap/restart cleanly.
    If running from Python source, opens the release page or pulls via git."""
    if not is_compiled_exe():
        # Running from Python source checkout: try git pull if inside repo, else open release page
        if not release.download_url:
            webbrowser.open(release.html_url)
            return True, "GitHub sürüm sayfası açıldı."
        try:
            webbrowser.open(release.html_url)
            return True, f"v{release.version} için GitHub indirme sayfası açıldı."
        except Exception as exc:
            return False, str(exc)

    if not release.download_url:
        webbrowser.open(release.html_url)
        return False, "Bu sürümde otomatik indirilecek .exe bulunamadı; GitHub sayfası açıldı."

    current_exe = Path(sys.executable).resolve()
    tmp_dir = Path(tempfile.gettempdir())
    staged_exe = tmp_dir / f"Dikte_update_{release.version}.exe"
    updater_bat = tmp_dir / "dikte_self_update.bat"

    try:
        with httpx.stream(
            "GET",
            release.download_url,
            headers={"User-Agent": f"Dikte/{APP_VERSION}"},
            timeout=120.0,
            follow_redirects=True,
        ) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length") or 0)
            downloaded = 0
            with open(staged_exe, "wb") as f:
                for chunk in resp.iter_bytes(chunk_size=65536):
                    if not chunk:
                        continue
                    f.write(chunk)
                    downloaded += len(chunk)
                    if on_progress and total > 0:
                        on_progress(min(99, int(downloaded * 100 / total)))

        if not staged_exe.exists() or staged_exe.stat().st_size < 100_000:
            return False, "İndirilen güncelleme dosyası bozuk görünüyor."

        if on_progress:
            on_progress(100)

        # Write tiny self-deleting batch script to replace running exe & relaunch
        bat_content = (
            "@echo off\r\n"
            "timeout /t 2 /nobreak >nul\r\n"
            ":retry\r\n"
            f'move /y "{staged_exe}" "{current_exe}" >nul 2>&1\r\n'
            "if errorlevel 1 (\r\n"
            "  timeout /t 1 /nobreak >nul\r\n"
            "  goto retry\r\n"
            ")\r\n"
            f'start "" "{current_exe}"\r\n'
            'del "%~f0"\r\n'
        )
        updater_bat.write_text(bat_content, encoding="utf-8")

        subprocess.Popen(
            ["cmd.exe", "/c", str(updater_bat)],
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
            close_fds=True,
        )
        return True, f"v{release.version} indirildi, uygulama yeniden başlatılıyor..."
    except Exception as exc:
        log.exception("Failed to download/install update")
        return False, f"Güncelleme indirilemedi: {exc}"
