import io
import logging
import subprocess
import tempfile
import wave
import zipfile
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import httpx
import numpy as np

from config import APP_DIR

log = logging.getLogger("dikte")

OFFLINE_DIR = APP_DIR / "offline"
BIN_DIR = OFFLINE_DIR / "bin"
MODELS_DIR = OFFLINE_DIR / "models"

WHISPER_BIN_ZIP_URL = (
    "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip"
)

MODEL_FILES = {
    "tiny": "ggml-tiny.bin",
    "base": "ggml-base.bin",
    "small": "ggml-small.bin",
    "medium": "ggml-medium.bin",
    "turbo": "ggml-large-v3-turbo.bin",
    "large-v3": "ggml-large-v3.bin",
}

HF_BASE_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main"


def get_cli_exe() -> Optional[Path]:
    """Find whisper-cli.exe (or main.exe) inside BIN_DIR."""
    if not BIN_DIR.exists():
        return None
    for name in ("whisper-cli.exe", "main.exe"):
        direct = BIN_DIR / name
        if direct.exists():
            return direct
        for found in BIN_DIR.rglob(name):
            return found
    return None


def get_model_path(model_name: str) -> Path:
    fname = MODEL_FILES.get((model_name or "small").strip().lower(), "ggml-small.bin")
    return MODELS_DIR / fname


def is_engine_ready() -> bool:
    return get_cli_exe() is not None


def is_model_ready(model_name: str) -> bool:
    p = get_model_path(model_name)
    return p.exists() and p.stat().st_size > 1_000_000


def _stream_download(
    url: str,
    dest: Path,
    on_progress: Optional[Callable[[str, int], None]] = None,
    label: str = "İndiriliyor",
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with httpx.stream(
        "GET",
        url,
        headers={"User-Agent": "Dikte-OfflineWhisper"},
        timeout=300.0,
        follow_redirects=True,
    ) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("content-length") or 0)
        done = 0
        last_pct = -1
        with open(tmp, "wb") as f:
            for chunk in resp.iter_bytes(chunk_size=131072):
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                if on_progress and total > 0:
                    pct = min(99, int(done * 100 / total))
                    if pct != last_pct:
                        last_pct = pct
                        on_progress(label, pct)
    if dest.exists():
        dest.unlink()
    tmp.rename(dest)
    if on_progress:
        on_progress(label, 100)


def ensure_engine(on_progress: Optional[Callable[[str, int], None]] = None) -> Path:
    exe = get_cli_exe()
    if exe is not None:
        return exe

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = OFFLINE_DIR / "whisper-bin-x64.zip"
    log.info("Downloading whisper.cpp Windows x64 binary...")
    _stream_download(WHISPER_BIN_ZIP_URL, zip_path, on_progress=on_progress, label="Whisper motoru indiriliyor")

    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(BIN_DIR)
    try:
        zip_path.unlink()
    except Exception:
        pass

    exe = get_cli_exe()
    if exe is None:
        raise RuntimeError("whisper-cli.exe arşiv içinde bulunamadı!")
    return exe


def ensure_model(
    model_name: str = "small",
    on_progress: Optional[Callable[[str, int], None]] = None,
) -> Path:
    mname = (model_name or "small").strip().lower()
    if mname not in MODEL_FILES:
        mname = "small"
    target = get_model_path(mname)
    if target.exists() and target.stat().st_size > 1_000_000:
        return target

    url = f"{HF_BASE_URL}/{MODEL_FILES[mname]}"
    log.info("Downloading Whisper model '%s' from %s...", mname, url)
    _stream_download(url, target, on_progress=on_progress, label=f"Model indiriliyor ({mname})")
    return target


def transcribe_wav_bytes(
    wav_bytes: bytes,
    model_name: str = "small",
    language: str = "tr",
    terms: Optional[List[str]] = None,
) -> str:
    exe = ensure_engine()
    model_path = ensure_model(model_name)

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tf.write(wav_bytes)
        wav_path = Path(tf.name)

    try:
        cmd = [
            str(exe),
            "-m",
            str(model_path),
            "-f",
            str(wav_path),
            "-nt",
            "-np",
        ]
        if language and language != "auto":
            cmd += ["-l", language]
        else:
            cmd += ["-l", "auto"]
        if terms:
            cmd += ["--prompt", ", ".join(terms[:30])]

        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            cmd,
            cwd=str(exe.parent),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            creationflags=creation_flags,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"Yerel Whisper hata ({proc.returncode}): {err[:180]}")

        lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        return " ".join(lines).strip()
    finally:
        try:
            wav_path.unlink()
        except Exception:
            pass


def download_and_test_model(
    model_name: str = "small",
    on_progress: Optional[Callable[[str, int], None]] = None,
) -> Tuple[bool, str]:
    """Download whisper.cpp engine + chosen model and run a quick real self-test."""
    try:
        ensure_engine(on_progress=on_progress)
        ensure_model(model_name, on_progress=on_progress)
        if on_progress:
            on_progress("Model test ediliyor", 99)

        # Build a tiny 0.6s 16kHz test WAV in memory
        pcm16 = np.zeros(int(16000 * 0.6), dtype=np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(pcm16.tobytes())

        transcribe_wav_bytes(buf.getvalue(), model_name=model_name, language="tr")
        if on_progress:
            on_progress("Hazır", 100)
        return True, f"✓ Yerel Whisper ({model_name}) indirildi ve test edildi!"
    except Exception as exc:
        log.exception("Offline Whisper download/test failed")
        return False, f"Hata: {exc}"
