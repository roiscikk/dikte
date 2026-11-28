"""Fast PyInstaller builder for Dikte (outputs dist/Dikte.dist for Inno Setup in ~20s)."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
ICON_PATH = ROOT / "assets" / "dikte.ico"


def main():
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    target_dist = DIST_DIR / "Dikte.dist"
    raw_dist = DIST_DIR / "Dikte"

    for p in (target_dist, raw_dist):
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "Dikte",
        "--icon",
        str(ICON_PATH),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--collect-binaries",
        "sounddevice",
        "--collect-binaries",
        "_sounddevice_data",
        "--exclude-module",
        "torch",
        "--exclude-module",
        "whisper",
        "--exclude-module",
        "numba",
        "--exclude-module",
        "llvmlite",
        "--exclude-module",
        "scipy",
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "tkinter",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "PySide6.QtWebEngineCore",
        "--exclude-module",
        "PySide6.QtWebEngineWidgets",
        "--exclude-module",
        "PySide6.QtPdf",
        "--exclude-module",
        "PySide6.QtMultimedia",
        "--exclude-module",
        "PySide6.QtQml",
        "--exclude-module",
        "PySide6.QtQuick",
        str(ROOT / "main.py"),
    ]

    print("Running PyInstaller (fast onedir build)...")
    subprocess.run(cmd, check=True)

    if not raw_dist.exists():
        raise SystemExit("PyInstaller build failed: dist/Dikte not found!")

    raw_dist.rename(target_dist)
    exe_path = target_dist / "Dikte.exe"
    if not exe_path.exists():
        raise SystemExit("Dikte.exe not found after build!")
    print(f"SUCCESS: Built {exe_path}")


if __name__ == "__main__":
    main()
