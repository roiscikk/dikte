# Dikte

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)
![UI](https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white)
![Providers](https://img.shields.io/badge/Providers-Groq%20%7C%20Gemini%20%7C%20OpenRouter%20%7C%20Local%20Whisper-2f2f2f)
![Release](https://img.shields.io/github/v/release/roiscikk/dikte?color=0078d4)

Fast voice dictation for Windows. Runs in the system tray, opens on a single keypress (`AltGr`), transcribes speech, pastes at the active cursor, and hides automatically when you stop speaking.

## Install

Run in PowerShell (downloads the latest Windows installer and installs silently in the background):

```powershell
iwr -useb https://raw.githubusercontent.com/roiscikk/dikte/main/install.ps1 | iex
```

Or from Command Prompt (`cmd`):

```cmd
powershell -NoProfile -ExecutionPolicy Bypass -Command "iwr -useb https://raw.githubusercontent.com/roiscikk/dikte/main/install.ps1 | iex"
```

Manual downloads (`Dikte_Setup_vX.Y.Z.exe` and `Dikte_Portable_vX.Y.Z.exe`) are available on the [Releases](https://github.com/roiscikk/dikte/releases/latest) page.

## Features

- **Multiple providers:** Groq (`whisper-large-v3`, `whisper-large-v3-turbo`), Google Gemini, OpenRouter, custom OpenAI-compatible endpoints, and local offline OpenAI Whisper (`tiny`, `base`, `small`, `medium`, `turbo`, `large-v3`).
- **Multi-key failover:** Add multiple API keys per provider; automatically falls back to the next key on rate limits (`429`) or errors.
- **Offline fallback:** Optionally switches to local OpenAI Whisper if the internet drops or API requests fail (no `ffmpeg` required).
- **One-tap trigger & auto-stop:** Tap `AltGr` to start recording; stops automatically after a short pause (default 1.8s). Symbol shortcuts like `AltGr + Q` (`@`) continue working normally.
- **Audio & text cleanup:** High-pass filter (85 Hz), spectral noise reduction, silence trimming, Whisper hallucination filtering, and optional filler/punctuation cleanup.
- **Custom dictionary:** Add technical terms, names, or replacement rules (`wrong -> right`) in Settings.
- **Non-focus-stealing overlay:** Uses `WS_EX_NOACTIVATE` so active windows keep cursor focus while dictating.
- **Windows startup & auto-update:** Optional silent start with Windows and automatic updates from GitHub Releases.

## Controls

| Action | Default |
|---|---|
| Start dictation | Tap `AltGr` (customizable in Settings) |
| Finish & paste | Pause ~1.8s or tap `AltGr` again |
| Cancel | `Esc` or click `×` |
| Settings & history | Click the gear icon on the bar or right-click the tray icon |
| Move bar | Drag anywhere on the bar (position is saved) |

## Run from source

Requires Python 3.10+ on Windows 10/11.

```powershell
git clone https://github.com/roiscikk/dikte.git
cd dikte
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Double-click `Dikte_Baslat.vbs` to launch without a console window.

API keys are stored locally in `config.json` (gitignored). See `config.example.json` for the schema.

## Build executable (Nuitka)

```powershell
pip install nuitka ordered-set zstandard
python build_nuitka.py
```

This builds `dist/Dikte.dist` (packaged into `Dikte_Setup_vX.Y.Z.exe` via `installer/dikte_setup.iss`) and `dist/Dikte_Portable_vX.Y.Z.exe`. Pushing a `v*` tag triggers the GitHub Actions release workflow automatically.

## License

MIT
