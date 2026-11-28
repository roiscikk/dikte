"""Build standalone Windows Dikte.exe using Nuitka.

Usage:
    python build_nuitka.py              # Fast, sleek Dikte.exe (online APIs + DSP + auto-updater)
    python build_nuitka.py --with-local # Also bundle openai-whisper + torch (large exe)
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
    """Generate a crisp multi-size Windows .ico file using PySide6 if not present."""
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

    # Dark rounded badge
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(30, 34, 48))
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 56, 56)

    # Coral-indigo accent ring
    p.setPen(QPen(QColor(99, 102, 241), 10))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(16, 16, 224, 224), 50, 50)

    # Crisp white microphone glyph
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-local", action="store_true", help="Bundle torch + openai-whisper")
    args = parser.parse_args()

    ico = ensure_icon()
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "nuitka",
        "--onefile",
        "--windows-console-mode=disable",
        "--enable-plugin=pyside6",
        f"--windows-icon-from-ico={ico}",
        f"--product-name={APP_NAME}",
        f"--file-version={APP_VERSION}.0",
        f"--product-version={APP_VERSION}.0",
        "--company-name=Dikte",
        "--file-description=Yapay Zeka Destekli Sesli Dikte",
        f"--output-dir={DIST_DIR}",
        "--output-filename=Dikte.exe",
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

    if not args.with_local:
        cmd += [
            "--nofollow-import-to=torch",
            "--nofollow-import-to=whisper",
            "--nofollow-import-to=numba",
            "--nofollow-import-to=llvmlite",
        ]

    cmd.append(str(ROOT / "main.py"))

    print("Running Nuitka build:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    out_exe = DIST_DIR / "Dikte.exe"
    if out_exe.exists():
        mb = out_exe.stat().st_size / (1024 * 1024)
        print(f"SUCCESS: Built {out_exe} ({mb:.1f} MB)")
    else:
        raise SystemExit("Build finished but Dikte.exe not found!")


if __name__ == "__main__":
    main()
