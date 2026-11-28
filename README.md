# 🎙️ Dikte — AI-Powered Voice Dictation for Windows

A fast, clean, and distraction-free replacement for Windows' built-in voice typing.  
Runs silently in the system tray; tap **`AltGr`** to summon a sleek, non-focus-stealing floating microphone bar, speak naturally, and once you pause it automatically transcribes, cleans up filler words, pastes at your cursor, and disappears back into the background.

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)
![UI](https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white)
![Providers](https://img.shields.io/badge/Providers-Groq%20%7C%20Gemini%20%7C%20OpenRouter%20%7C%20Local%20Whisper-6366f1)
![Release](https://img.shields.io/github/v/release/roiscikk/dikte?color=5b5ff0)

---

## ✨ Features

- **🚀 Multi-Provider & Offline Fallback Support:**
  - **Groq** (`whisper-large-v3` & `whisper-large-v3-turbo`) — ultra-fast, high-accuracy transcription
  - **Google Gemini** (`gemini-2.5-flash`, `gemini-2.0-flash`, `gemini-2.5-pro`)
  - **OpenRouter** (`google/gemini-2.5-flash`, `openai/gpt-4o-mini-audio-preview`, etc.)
  - **Custom (OpenAI-Compatible)** — connect any `/audio/transcriptions` endpoint or local server
  - **Local OpenAI Whisper (Offline)** — automatic offline fallback when internet drops or API limits hit, or use directly 100% offline with selectable models (`tiny`, `base`, `small`, `medium`, `turbo`, `large-v3`) — **no `ffmpeg` required on Windows**
- **🔑 Multi-API-Key Failover:** Add multiple API keys per provider. If one key hits a rate limit (`429`) or fails, Dikte automatically rotates to the next key.
- **🎯 One-Tap `AltGr` Hotkey & Auto-Stop on Silence:**
  - Tap `AltGr` once and start speaking; after a short pause (default **1.8s**), it stops automatically, transcribes, pastes, and hides.
  - Smart `AltGr` detection preserves symbol shortcuts (`AltGr + Q` for `@`, `AltGr + E` for `€`, etc.).
- **🧹 Noise, Silence & Filler Cleanup:**
  - 85 Hz high-pass filter, spectral background noise suppression, silence trimming, and loudness normalization.
  - Filters out common Whisper silence hallucinations and acoustic tags (`[Music]`, etc.).
  - Optional **Smart Cleanup** removes stutters/fillers and fixes punctuation without changing your meaning.
- **📖 Custom Dictionary / Vocabulary:** Add brand names, technical terms, or exact replacement rules (`grok -> Groq`) so specialized words are always spelled accurately.
- **🪟 Non-Focus-Stealing Floating Pill:** Uses Win32 `WS_EX_NOACTIVATE` so it never steals focus from Chrome, Word, Discord, WhatsApp, or VS Code, with full Unicode paste support.
- **⚡ Windows Startup & Auto-Updater:** Optional silent startup with Windows and automatic background updates from GitHub Releases.

---

## 📦 Installation

### ⚡ One-Line Silent Install (Recommended — No Python, No Wizard)

**PowerShell:**
```powershell
iwr -useb https://raw.githubusercontent.com/roiscikk/dikte/main/install.ps1 | iex
```

**CMD (Command Prompt):**
```cmd
powershell -NoProfile -ExecutionPolicy Bypass -Command "iwr -useb https://raw.githubusercontent.com/roiscikk/dikte/main/install.ps1 | iex"
```

This automatically fetches the latest `Dikte_Setup` from GitHub Releases, installs it silently in the background (no Inno Setup wizard popup), enables Windows Startup, and launches Dikte in your system tray.

### 🖱️ Manual Download (Windows Setup / Portable)
1. Download **`Dikte_Setup_vX.Y.Z.exe`** (or **`Dikte_Portable_vX.Y.Z.exe`**) from the [Latest GitHub Release](https://github.com/roiscikk/dikte/releases/latest).
2. Run the Setup wizard — installs cleanly without admin rights, adds a Start Menu shortcut, and optionally enables Windows Startup.
3. On first launch, paste your API key (e.g., [Groq Console](https://console.groq.com/keys), Google Gemini, OpenRouter, or Custom) into **Settings → Sağlayıcı ve API**.
4. Whenever a new release is published on GitHub, Dikte **automatically downloads and installs the update** in the background.

### 🛠️ Run from Source (Developers)

```bash
git clone https://github.com/roiscikk/dikte.git
cd dikte
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

- **Silent launch (no console window):** Double-click `Dikte_Baslat.vbs`
- **Console launch:** Double-click `Dikte_Baslat.bat` or run `.\.venv\Scripts\python.exe main.py`

### 🏗️ Build Standalone `.exe` with Nuitka

```powershell
pip install nuitka ordered-set zstandard
python build_nuitka.py
```

Outputs `dist/Dikte.exe`. Pushing a version tag (`v*`) automatically builds and publishes `Dikte.exe` via GitHub Actions.

> **Security Note:** Your personal API keys are stored locally in `config.json`, which is excluded via `.gitignore`. See `config.example.json` for the template structure.

---

## ⌨️ Controls

| Action | Shortcut / Control |
|---|---|
| Start Dictation | `AltGr` (single tap, customizable in Settings) |
| Finish & Paste | Pause speaking for ~1.8s *(or tap `AltGr` again)* |
| Cancel Recording | `Esc` or click `×` on the bar |
| Open Settings & History | Click `⚙` on the bar or right-click the system tray icon |
| Move Bar | Drag anywhere on the floating pill (position is saved) |

---

## 📁 Project Structure

```text
dikte/
├── main.py                        # Main application, system tray, and workflow controller
├── audio_engine.py                # 16kHz audio capture, live waveform, DSP noise filter & VAD
├── transcriber.py                 # Groq, Gemini, OpenRouter, Custom & Local OpenAI Whisper
├── hotkey_manager.py              # Win32 RegisterHotKey + smart AltGr / GetAsyncKeyState
├── text_inserter.py               # Win32 SendInput Unicode text injection
├── ui_pill.py                     # Non-focus-stealing floating microphone pill (PySide6)
├── ui_settings.py                 # Settings, multi-provider/key manager, dictionary & history
├── startup_manager.py             # Windows HKCU Startup registry integration
├── updater.py                     # GitHub Releases auto-updater
├── version.py                     # Semantic version & repository metadata
├── build_nuitka.py                # Standalone Windows .exe builder using Nuitka
├── config.py                      # Configuration loader / saver
├── config.example.json            # Example configuration (no API keys)
├── .github/workflows/release.yml  # Automated Nuitka Windows build & GitHub Release
├── Dikte_Baslat.vbs               # Silent one-click launcher
├── Dikte_Baslat.bat               # Console launcher
└── requirements.txt               # Python dependencies
```

---

## 📄 License

MIT License — feel free to use, modify, and share.
