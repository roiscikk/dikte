"""Fast Nuitka builder for Dikte (Windows standalone folder for Inno Setup).

Usage:
    python build_nuitka.py             # Fast standalone build (dist/Dikte.dist -> for Dikte_Setup)
    python build_nuitka.py --onefile   # Also build portable single exe
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from version import APP_NAME, APP_VERSION

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist"
ICON_PATH = ROOT / "assets" / "dikte.ico"


def ensure_icon() -> Path:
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

    p.setPen(QPen(QColor(0, 120, 212), 10))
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


def _common_flags(ico: Path):
    jobs = max(2, os.cpu_count() or 4)
    return [
        sys.executable,
        "-m",
        "nuitka",
        f"--jobs={jobs}",
        "--lto=no",
        "--include-windows-runtime-dlls=no",
        "--windows-console-mode=disable",
        "--enable-plugin=pyside6",
        f"--windows-icon-from-ico={ico}",
        f"--product-name={APP_NAME}",
        f"--file-version={APP_VERSION}.0",
        f"--product-version={APP_VERSION}.0",
        "--company-name=Dikte",
        "--file-description=Voice Dictation for Windows",
        f"--output-dir={DIST_DIR}",
        "--assume-yes-for-downloads",
        # Exclude tests, unused Qt modules, and optional heavy offline ML libs for fast builds
        "--nofollow-import-to=pytest",
        "--nofollow-import-to=unittest",
        "--nofollow-import-to=tkinter",
        "--nofollow-import-to=matplotlib",
        "--nofollow-import-to=scipy",
        "--nofollow-import-to=numpy.testing",
        "--nofollow-import-to=keyboard._mouse_tests",
        "--nofollow-import-to=PySide6.QtWebEngineCore",
        "--nofollow-import-to=PySide6.QtWebEngineWidgets",
        "--nofollow-import-to=PySide6.QtPdf",
        "--nofollow-import-to=PySide6.QtMultimedia",
        "--nofollow-import-to=torch",
        "--nofollow-import-to=whisper",
        "--nofollow-import-to=numba",
        "--nofollow-import-to=llvmlite",
    ]


def build_standalone(ico: Path) -> Path:
    cmd = _common_flags(ico) + [
        "--standalone",
        "--output-filename=Dikte.exe",
        str(ROOT / "main.py"),
    ]
    print("Building Nuitka standalone...")
    subprocess.run(cmd, check=True)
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


def build_onefile(ico: Path) -> Path:
    out_name = f"Dikte_Portable_v{APP_VERSION}.exe"
    cmd = _common_flags(ico) + [
        "--onefile",
        f"--output-filename={out_name}",
        str(ROOT / "main.py"),
    ]
    print("Building Nuitka portable onefile...")
    subprocess.run(cmd, check=True)
    out_exe = DIST_DIR / out_name
    if not out_exe.exists():
        raise SystemExit(f"Onefile build failed: {out_exe} not found!")
    mb = out_exe.stat().st_size / (1024 * 1024)
    print(f"SUCCESS: Built {out_exe} ({mb:.1f} MB)")
    return out_exe


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--onefile", action="store_true", help="Also build portable onefile exe")
    args = parser.parse_args()

    ico = ensure_icon()
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    build_standalone(ico)
    if args.onefile:
        build_onefile(ico)


if __name__ == "__main__":
    main()
