import io
import threading
import wave
import winsound
from typing import Callable, List, Optional, Tuple

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
CHANNELS = 1
BLOCK_SIZE = 512  # 32ms at 16kHz -> super responsive waveform (~31 FPS)

# Pre-generate gentle in-memory WAV chimes for winsound (never conflicts with sounddevice InputStream!)
def _build_chime_wav(freqs: Tuple[float, float], dur: float) -> bytes:
    sr = 22050
    segments = []
    for f in freqs:
        t = np.linspace(0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
        env = np.sin(np.pi * t / dur) ** 1.5
        tone = 0.14 * env * np.sin(2.0 * np.pi * f * t)
        segments.append(tone)
    audio = np.concatenate(segments)
    pcm16 = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


_CHIME_CACHE = {
    "start": _build_chime_wav((523.25, 783.99), 0.055),
    "stop": _build_chime_wav((659.25, 440.0), 0.055),
    "cancel": _build_chime_wav((349.23, 261.63), 0.065),
}


def list_input_devices() -> List[Tuple[int, str]]:
    """Return list of (device_index, display_name) for available input microphones."""
    devices = []
    try:
        hostapis = sd.query_hostapis()
        all_devs = sd.query_devices()
        seen_names = set()
        for idx, dev in enumerate(all_devs):
            if dev.get("max_input_channels", 0) > 0:
                api_name = ""
                try:
                    api_name = hostapis[dev["hostapi"]]["name"]
                except Exception:
                    pass
                name = str(dev["name"]).strip()
                key = name.lower()
                if key in seen_names:
                    continue
                seen_names.add(key)
                label = f"{name} ({api_name})" if api_name else name
                devices.append((idx, label))
    except Exception:
        pass
    return devices


def play_chime(kind: str = "start") -> None:
    """Play a subtle chime via Windows winsound (independent of PortAudio/sounddevice)."""
    wav_data = _CHIME_CACHE.get(kind)
    if not wav_data:
        return
    try:
        winsound.PlaySound(wav_data, winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:
        pass


def _highpass_filter(audio: np.ndarray, sr: int = SAMPLE_RATE, cutoff: float = 85.0) -> np.ndarray:
    """Zero-phase FFT high-pass filter (pure NumPy) to remove low-frequency rumble, hum, and pops."""
    n = len(audio)
    if n < 64:
        return audio
    spec = np.fft.rfft(audio)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    # Smooth 8th-order zero-phase Butterworth magnitude response (exact match to sosfiltfilt(butter(4)))
    gain = 1.0 / np.sqrt(1.0 + (cutoff / np.maximum(freqs, 1e-6)) ** 16)
    gain[0] = 0.0
    return np.fft.irfft(spec * gain, n=n).astype(np.float32)


def _spectral_denoise(audio: np.ndarray, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Gentle pure-NumPy overlap-add STFT spectral subtraction to suppress stationary background noise
    without ever attenuating continuous speech."""
    n = len(audio)
    if n < 1024:
        return audio

    n_fft = 512
    hop = 128
    win = np.hanning(n_fft).astype(np.float32)

    # Pad audio for clean edge reconstruction
    pad = n_fft
    padded = np.pad(audio, (pad, pad), mode="reflect")
    n_frames = 1 + (len(padded) - n_fft) // hop
    if n_frames < 6:
        return audio

    # Build framed matrix (n_frames, n_fft)
    idx = np.arange(n_fft)[None, :] + np.arange(n_frames)[:, None] * hop
    frames = padded[idx] * win[None, :]
    Zxx = np.fft.rfft(frames, axis=1)  # shape (n_frames, n_fft//2 + 1)
    mag = np.abs(Zxx)
    phase = np.angle(Zxx)

    frame_energy = np.mean(mag, axis=1)
    if np.percentile(frame_energy, 5) > 0.35 * np.max(frame_energy):
        return audio

    noise_profile = np.percentile(mag, 5, axis=0, keepdims=True)
    snr = np.maximum(mag - 1.2 * noise_profile, 0.0) / (mag + 1e-8)
    gain = np.clip(snr, 0.18, 1.0)
    if gain.shape[0] >= 3:
        gain[1:-1, :] = 0.25 * gain[:-2, :] + 0.5 * gain[1:-1, :] + 0.25 * gain[2:, :]

    cleaned_frames = np.fft.irfft((mag * gain) * np.exp(1j * phase), n=n_fft, axis=1).astype(np.float32)
    cleaned_frames *= win[None, :]

    out = np.zeros(len(padded), dtype=np.float32)
    win_sum = np.zeros(len(padded), dtype=np.float32)
    win_sq = win * win
    for i in range(n_frames):
        s = i * hop
        out[s : s + n_fft] += cleaned_frames[i]
        win_sum[s : s + n_fft] += win_sq

    out /= np.maximum(win_sum, 1e-8)
    return out[pad : pad + n].astype(np.float32)


def _trim_silence_and_check_speech(
    audio: np.ndarray,
    sr: int = SAMPLE_RATE,
    pad_sec: float = 0.22,
) -> Optional[np.ndarray]:
    """Trim leading/trailing silence and return None ONLY if recording is genuinely silent."""
    if len(audio) < int(sr * 0.15):
        return None

    frame_len = int(sr * 0.025)  # 25ms frames
    hop = int(sr * 0.010)  # 10ms hop
    n_frames = 1 + max(0, (len(audio) - frame_len) // hop)
    if n_frames < 5:
        return None

    rms = np.empty(n_frames, dtype=np.float32)
    for i in range(n_frames):
        seg = audio[i * hop : i * hop + frame_len]
        rms[i] = float(np.sqrt(np.mean(seg * seg) + 1e-12))

    peak_rms = float(np.max(rms))
    # Reject truly dead/muted mic only
    if peak_rms < 0.0005:
        return None

    noise_floor = float(np.percentile(rms, 10))
    # Never let threshold exceed 25% of peak_rms (so continuous speech is NEVER rejected!)
    thresh = min(peak_rms * 0.25, max(0.0007, noise_floor * 1.8))
    speech_frames = np.where(rms >= thresh)[0]

    if len(speech_frames) < 6:
        return None

    start_sample = max(0, int(speech_frames[0] * hop - pad_sec * sr))
    end_sample = min(len(audio), int(speech_frames[-1] * hop + frame_len + pad_sec * sr))
    trimmed = audio[start_sample:end_sample]
    if len(trimmed) < int(sr * 0.15):
        return None
    return trimmed


def _normalize_audio(audio: np.ndarray) -> np.ndarray:
    """Normalize speech loudness cleanly to ~ -2 dBFS with soft limiting."""
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-6:
        return audio
    # Support quiet wireless headset mics cleanly (up to 45x gain)
    target_peak = 0.80
    gain = min(target_peak / peak, 45.0)
    boosted = audio * gain
    # Soft tanh limiter for sudden mic pops
    if np.max(np.abs(boosted)) > 0.95:
        boosted = np.tanh(boosted) * 0.92
    return np.clip(boosted, -0.99, 0.99).astype(np.float32)


def process_audio_to_wav(
    raw_audio: np.ndarray,
    noise_reduction: bool = True,
    sr: int = SAMPLE_RATE,
) -> Tuple[Optional[bytes], float]:
    """Run full DSP cleanup pipeline and encode to in-memory 16-bit PCM WAV bytes.
    Returns (wav_bytes_or_None, duration_seconds)."""
    if raw_audio is None or len(raw_audio) == 0:
        return None, 0.0

    audio = raw_audio.astype(np.float32).flatten()

    # 1. Remove DC offset
    audio = audio - float(np.mean(audio))

    # 2. High-pass filter (removes rumble, hum, pops)
    if noise_reduction:
        audio = _highpass_filter(audio, sr=sr, cutoff=85.0)

    # 3. Check speech presence and trim leading/trailing dead silence
    trimmed = _trim_silence_and_check_speech(audio, sr=sr)
    if trimmed is None:
        return None, 0.0

    # 4. Gentle spectral noise reduction
    if noise_reduction:
        trimmed = _spectral_denoise(trimmed, sr=sr)

    # 5. Normalize volume for optimal Whisper recognition
    trimmed = _normalize_audio(trimmed)

    duration = len(trimmed) / float(sr)

    # 6. Encode 16-bit PCM WAV in memory
    pcm16 = (trimmed * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())

    return buf.getvalue(), duration


class AudioRecorder:
    """Thread-safe 16kHz mono microphone recorder with live waveform levels & silence auto-stop VAD."""

    def __init__(
        self,
        on_levels: Optional[Callable[[List[float]], None]] = None,
        on_auto_stop: Optional[Callable[[], None]] = None,
    ):
        self._on_levels = on_levels
        self._on_auto_stop = on_auto_stop
        self._stream: Optional[sd.InputStream] = None
        self._frames: List[np.ndarray] = []
        self._lock = threading.Lock()
        self._recording = False
        self._num_bars = 14
        self._smooth_bars = np.zeros(self._num_bars, dtype=np.float32)

        # Live VAD auto-stop state
        self._auto_stop_sec: float = 1.8
        self._start_ts: float = 0.0
        self._last_speech_ts: float = 0.0
        self._speech_detected: bool = False
        self._speech_streak: int = 0
        self._noise_floor: float = 0.001
        self._noise_samples: int = 0
        self._auto_stop_fired: bool = False

    @property
    def is_recording(self) -> bool:
        return self._recording

    def start(self, device: Optional[int] = None, auto_stop_silence: float = 1.8) -> None:
        with self._lock:
            if self._recording:
                return
            import time as _time
            self._frames = []
            self._smooth_bars = np.zeros(self._num_bars, dtype=np.float32)
            self._auto_stop_sec = float(auto_stop_silence or 0.0)
            self._start_ts = _time.monotonic()
            self._last_speech_ts = self._start_ts
            self._speech_detected = False
            self._speech_streak = 0
            self._noise_floor = 0.001
            self._noise_samples = 0
            self._auto_stop_fired = False
            self._recording = True

            kwargs = dict(
                samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                dtype="float32",
                blocksize=BLOCK_SIZE,
                callback=self._callback,
            )
            if device is not None:
                kwargs["device"] = device

            try:
                self._stream = sd.InputStream(**kwargs)
                self._stream.start()
            except Exception:
                if device is not None:
                    kwargs.pop("device", None)
                    self._stream = sd.InputStream(**kwargs)
                    self._stream.start()
                else:
                    self._recording = False
                    raise

    def _callback(self, indata, frames, time_info, status) -> None:
        if not self._recording:
            return
        import time as _time
        chunk = indata[:, 0].copy()
        self._frames.append(chunk)

        rms = float(np.sqrt(np.mean(chunk * chunk) + 1e-12))
        now = _time.monotonic()

        # Live VAD auto-stop logic (stops automatically after user finishes speaking)
        if self._auto_stop_sec > 0.0 and not self._auto_stop_fired:
            # Calibrate ambient noise floor over the first ~250ms (8 blocks) and track quiet dips
            if self._noise_samples < 8:
                self._noise_floor = (
                    rms if self._noise_samples == 0 else (self._noise_floor * 0.7 + rms * 0.3)
                )
                self._noise_samples += 1
            elif rms < self._noise_floor * 1.4:
                self._noise_floor = self._noise_floor * 0.94 + rms * 0.06

            speech_thresh = max(0.0022, self._noise_floor * 2.5)
            if rms >= speech_thresh:
                self._speech_streak += 1
                if self._speech_streak >= 3:  # ~96ms of real voice
                    self._speech_detected = True
                self._last_speech_ts = now
            else:
                self._speech_streak = 0

            # Auto-stop after silence following speech, OR 6.5s timeout if user never spoke
            if self._speech_detected and (now - self._last_speech_ts) >= self._auto_stop_sec:
                self._auto_stop_fired = True
                if self._on_auto_stop is not None:
                    try:
                        self._on_auto_stop()
                    except Exception:
                        pass
            elif (not self._speech_detected) and (now - self._start_ts) >= 6.5:
                self._auto_stop_fired = True
                if self._on_auto_stop is not None:
                    try:
                        self._on_auto_stop()
                    except Exception:
                        pass

        if self._on_levels is not None:
            # Compute lively multi-band spectrum levels for the pill equalizer
            windowed = chunk * np.hanning(len(chunk))
            spec = np.abs(np.fft.rfft(windowed))
            voice_bins = spec[3:143]
            bins_per_bar = max(1, len(voice_bins) // self._num_bars)
            raw_bars = np.zeros(self._num_bars, dtype=np.float32)
            for i in range(self._num_bars):
                sl = voice_bins[i * bins_per_bar : (i + 1) * bins_per_bar]
                val = float(np.mean(sl)) if len(sl) > 0 else 0.0
                raw_bars[i] = min(1.0, (val * 1.85 + rms * 6.0))

            center_weight = np.sin(np.linspace(0.35, np.pi - 0.35, self._num_bars))
            target = np.clip(raw_bars * (0.55 + 0.65 * center_weight), 0.04, 1.0)
            alpha = np.where(target > self._smooth_bars, 0.55, 0.25)
            self._smooth_bars = self._smooth_bars * (1.0 - alpha) + target * alpha
            try:
                self._on_levels(self._smooth_bars.tolist())
            except Exception:
                pass

    def stop(self) -> Optional[np.ndarray]:
        with self._lock:
            if not self._recording:
                return None
            self._recording = False
            stream = self._stream
            self._stream = None

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        if not self._frames:
            return None
        return np.concatenate(self._frames, axis=0)

    def cancel(self) -> None:
        self.stop()
        with self._lock:
            self._frames = []
