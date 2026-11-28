"""Build Dikte for Windows using Nuitka (standalone folder for Setup + optional onefile portable).

Usage:
    python build_nuitka.py                 # Build standalone (for Inno Setup) + portable onefile
    python build_nuitka.py --standalone    # Only standalone folder (dist/Dikte.dist)
    python build_nuitka.py --onefile       # Only portable single exe (dist/Dikte_Portable_vX.Y.Z.exe)
    python build_nuitka.py --with-local    # Also bundle torch + openai-whisper (large)
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from version import APP_NAME, APP_VERSION

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist"
ICON_PATH = ROOT / "assets" / "dikte.ico"


def ensure_icon() -> Path:
    """Generate a crisp Windows .ico file using PySide6 if not present."""
    ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
    if ICON_PATH.exists():
        return ICON_PATH

    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap

    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    size = 256
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    p.setPen(Qt.NoPen)
    p.setBrush(QColor(30, 34, 48))
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 56, 56)

    p.setPen(QPen(QColor(99, 102, 241), 10))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(16, 16, 224, 224), 50, 50)

    fg = QColor(255, 255, 255)
    p.setPen(Qt.NoPen)
    p.setBrush(fg)
    p.drawRoundedRect(QRectF(100, 52, 56, 86), 28, 28)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(fg, 14, Qt.SolidLine, Qt.RoundCap))
    p.drawArc(QRectF(76, 86, 104, 82), 190 * 16, 160 * 16)
    p.drawLine(128, 170, 128, 200)
    p.drawLine(96, 200, 160, 200)
    p.end()

    pm.save(str(ICON_PATH), "ICO")
    return ICON_PATH


def _common_flags(ico: Path, with_local: bool):
    cmd = [
        sys.executable,
        "-m",
        "nuitka",
        "--windows-console-mode=disable",
        "--enable-plugin=pyside6",
        f"--windows-icon-from-ico={ico}",
        f"--product-name={APP_NAME}",
        f"--file-version={APP_VERSION}.0",
        f"--product-version={APP_VERSION}.0",
        "--company-name=Dikte",
        "--file-description=AI-Powered Voice Dictation for Windows",
        f"--output-dir={DIST_DIR}",
        "--assume-yes-for-downloads",
        "--include-package=sounddevice",
        "--include-package=scipy.signal",
        "--include-package=groq",
        "--include-package=httpx",
        "--include-package=keyboard",
        "--include-package=pyperclip",
        "--nofollow-import-to=pytest",
        "--nofollow-import-to=tkinter",
        "--nofollow-import-to=matplotlib",
        "--nofollow-import-to=PySide6.QtWebEngineCore",
        "--nofollow-import-to=PySide6.QtWebEngineWidgets",
        "--nofollow-import-to=PySide6.QtPdf",
        "--nofollow-import-to=PySide6.QtMultimedia",
    ]
    if not with_local:
        cmd += [
            "--nofollow-import-to=torch",
            "--nofollow-import-to=whisper",
            "--nofollow-import-to=numba",
            "--nofollow-import-to=llvmlite",
        ]
    return cmd


def build_standalone(ico: Path, with_local: bool) -> Path:
    cmd = _common_flags(ico, with_local) + [
        "--standalone",
        "--output-filename=Dikte.exe",
        str(ROOT / "main.py"),
    ]
    print("Building Nuitka standalone:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    # Nuitka names standalone folder after script stem (main.dist) -> normalize to Dikte.dist
    src_dist = DIST_DIR / "main.dist"
    target_dist = DIST_DIR / "Dikte.dist"
    if src_dist.exists():
        if target_dist.exists():
            shutil.rmtree(target_dist)
        src_dist.rename(target_dist)
    exe_path = target_dist / "Dikte.exe"
    if not exe_path.exists():
        raise SystemExit(f"Standalone build failed: {exe_path} not found!")
    print(f"SUCCESS: Standalone build ready at {target_dist}")
    return target_dist


def build_onefile(ico: Path, with_local: bool) -> Path:
    out_name = f"Dikte_Portable_v{APP_VERSION}.exe"
    cmd = _common_flags(ico, with_local) + [
        "--onefile",
        f"--output-filename={out_name}",
        str(ROOT / "main.py"),
    ]
    print("Building Nuitka onefile portable:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    out_exe = DIST_DIR / out_name
    if not out_exe.exists():
        raise SystemExit(f"Onefile build failed: {out_exe} not found!")
    mb = out_exe.stat().st_size / (1024 * 1024)
    print(f"SUCCESS: Built {out_exe} ({mb:.1f} MB)")
    return out_exe


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--standalone", action="store_true", help="Build standalone folder for Inno Setup")
    parser.add_argument("--onefile", action="store_true", help="Build portable onefile exe")
    parser.add_argument("--with-local", action="store_true", help="Bundle torch + openai-whisper")
    args = parser.parse_args()

    ico = ensure_icon()
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    # Default: build both standalone (for Setup installer) and portable onefile
    do_standalone = args.standalone or (not args.standalone and not args.onefile)
    do_onefile = args.onefile or (not args.standalone and not args.onefile)

    if do_standalone:
        build_standalone(ico, args.with_local)
    if do_onefile:
        build_onefile(ico, args.with_local)


if __name__ == "__main__":
    main()
