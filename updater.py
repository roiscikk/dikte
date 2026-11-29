import logging
import subprocess
import sys
import tempfile
import threading
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

import httpx

from version import APP_VERSION, GITHUB_RELEASES_API, GITHUB_RELEASES_PAGE

log = logging.getLogger("dikte")
_UPDATE_LOCK = threading.Lock()


@dataclass
class ReleaseInfo:
    version: str
    tag_name: str
    html_url: str
    setup_url: str
    portable_url: str
    notes: str

    @property
    def download_url(self) -> str:
        return self.setup_url or self.portable_url


def is_compiled_exe() -> bool:
    """True when running as a Nuitka-compiled Windows .exe."""
    return bool(getattr(sys, "frozen", False)) or ("__compiled__" in globals()) or (
        Path(sys.executable).name.lower().startswith("dikte") and Path(sys.executable).suffix.lower() == ".exe"
    )


def is_installed_via_setup() -> bool:
    """True when installed via Inno Setup (unins000.exe sits alongside Dikte.exe)."""
    if not is_compiled_exe():
        return False
    exe_dir = Path(sys.executable).resolve().parent
    return (exe_dir / "unins000.exe").exists()


def _parse_version(v: str) -> Tuple[int, ...]:
    clean = (v or "0.0.0").strip().lstrip("vV").split("-")[0]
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
    """Query GitHub Releases API for the latest release."""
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
            return None, None
        r.raise_for_status()
        data = r.json()

        tag = (data.get("tag_name") or "").strip()
        if not tag or not is_newer_version(tag, APP_VERSION):
            return None, None

        setup_url = ""
        portable_url = ""
        fallback_exe = ""

        for asset in data.get("assets", []) or []:
            name = str(asset.get("name") or "")
            low = name.lower()
            url = str(asset.get("browser_download_url") or "")
            if not (low.endswith(".exe") and url):
                continue
            if "setup" in low:
                setup_url = url
            elif "portable" in low:
                portable_url = url
            elif not fallback_exe:
                fallback_exe = url

        if not portable_url and fallback_exe:
            portable_url = fallback_exe

        return (
            ReleaseInfo(
                version=tag.lstrip("vV"),
                tag_name=tag,
                html_url=str(data.get("html_url") or GITHUB_RELEASES_PAGE),
                setup_url=setup_url,
                portable_url=portable_url,
                notes=str(data.get("body") or "").strip(),
            ),
            None,
        )
    except Exception as exc:
        log.warning("Update check failed: %s", exc)
        return None, str(exc)


def _download_file(url: str, dest: Path, on_progress: Optional[Callable[[int], None]] = None) -> None:
    with httpx.stream(
        "GET",
        url,
        headers={"User-Agent": f"Dikte/{APP_VERSION}"},
        timeout=180.0,
        follow_redirects=True,
    ) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("content-length") or 0)
        downloaded = 0
        with open(dest, "wb") as f:
            for chunk in resp.iter_bytes(chunk_size=65536):
                if not chunk:
                    continue
                f.write(chunk)
                downloaded += len(chunk)
                if on_progress and total > 0:
                    on_progress(min(99, int(downloaded * 100 / total)))
    if not dest.exists() or dest.stat().st_size < 100_000:
        raise RuntimeError("İndirilen güncelleme dosyası bozuk görünüyor.")
    if on_progress:
        on_progress(100)


def download_and_install_update(
    release: ReleaseInfo,
    on_progress: Optional[Callable[[int], None]] = None,
) -> Tuple[bool, str]:
    """Download and install the latest release (guarded by _UPDATE_LOCK against double-downloads)."""
    if not _UPDATE_LOCK.acquire(blocking=False):
        return False, "Güncelleme zaten indiriliyor..."
    try:
        return _download_and_install_unlocked(release, on_progress)
    finally:
        _UPDATE_LOCK.release()


def _download_and_install_unlocked(
    release: ReleaseInfo,
    on_progress: Optional[Callable[[int], None]] = None,
) -> Tuple[bool, str]:
    if not is_compiled_exe():
        try:
            webbrowser.open(release.html_url)
            return True, f"v{release.version} için GitHub indirme sayfası açıldı."
        except Exception as exc:
            return False, str(exc)

    tmp_dir = Path(tempfile.gettempdir())

    # 1. Inno Setup silent in-place upgrade
    if is_installed_via_setup() and release.setup_url:
        setup_exe = tmp_dir / f"Dikte_Setup_v{release.version}.exe"
        try:
            _download_file(release.setup_url, setup_exe, on_progress)
            subprocess.Popen(
                [str(setup_exe), "/VERYSILENT", "/NORESTART", "/CLOSEAPPLICATIONS"],
                creationflags=subprocess.DETACHED_PROCESS,
                close_fds=True,
            )
            return True, f"v{release.version} kurulumu başlatıldı, yeniden açılacak..."
        except Exception as exc:
            log.exception("Silent Setup update failed")
            return False, f"Güncelleme başarısız: {exc}"

    # 2. Portable standalone .exe self-swap
    target_url = release.portable_url or release.setup_url
    if not target_url:
        webbrowser.open(release.html_url)
        return False, "Bu sürümde .exe bulunamadı; GitHub sayfası açıldı."

    current_exe = Path(sys.executable).resolve()
    staged_exe = tmp_dir / f"Dikte_update_{release.version}.exe"
    updater_bat = tmp_dir / "dikte_self_update.bat"

    try:
        _download_file(target_url, staged_exe, on_progress)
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
        return True, f"v{release.version} indirildi, yeniden başlatılıyor..."
    except Exception as exc:
        log.exception("Portable self-update failed")
        return False, f"Güncelleme indirilemedi: {exc}"
