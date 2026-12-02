import logging
import sys
import threading
import time
from typing import List

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from audio_engine import AudioRecorder, play_chime, process_audio_to_wav
from config import (
    APP_DIR,
    get_active_api_keys,
    get_active_provider_config,
    load_config,
    save_config,
)
from hotkey_manager import GlobalHotkeyManager, format_hotkey_display
from startup_manager import set_startup_enabled
from text_inserter import get_last_focus_debug, has_active_text_input, insert_text_at_cursor
from transcriber import MultiProviderTranscriber
from ui_pill import FloatingDictationPill
from ui_settings import SettingsDialog
from updater import check_for_update, download_and_install_update, is_compiled_exe
from version import APP_VERSION

logging.basicConfig(
    filename=str(APP_DIR / "dikte.log"),
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    encoding="utf-8",
)
log = logging.getLogger("dikte")


def _install_crash_guards() -> None:
    """Log unhandled exceptions cleanly instead of crashing silently."""
    def _sys_hook(exc_type, exc_value, exc_tb):
        log.error("Unhandled exception", exc_info=(exc_type, exc_value, exc_tb))

    def _thread_hook(args):
        log.error("Unhandled thread exception", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


def make_tray_icon(state: str = "idle") -> QIcon:
    """Create a crisp dynamic microphone icon for the Windows System Tray."""
    size = 64
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    if state == "listening":
        bg = QColor(239, 68, 86)
    elif state == "transcribing":
        bg = QColor(79, 128, 255)
    else:
        bg = QColor(45, 52, 72)

    p.setPen(Qt.NoPen)
    p.setBrush(bg)
    p.drawEllipse(QRectF(4, 4, 56, 56))

    fg = QColor(255, 255, 255)
    p.setBrush(fg)
    p.drawRoundedRect(QRectF(25, 14, 14, 21), 7, 7)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(fg, 4.0, Qt.SolidLine, Qt.RoundCap))
    p.drawArc(QRectF(19, 22, 26, 20), 190 * 16, 160 * 16)
    p.drawLine(32, 43, 32, 50)
    p.drawLine(24, 50, 40, 50)
    p.end()
    return QIcon(pm)


class DictationController(QObject):
    """Coordinates audio recording, multi-provider transcription, text injection, pill UI & tray."""

    _levels_ready = Signal(list)
    _auto_stop_ready = Signal()
    _status_update = Signal(str)
    _transcription_done = Signal(str, float)
    _transcription_error = Signal(str)
    _update_ready = Signal(object)
    _update_installed = Signal(bool, str)

    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.history: List[str] = []
        self._busy_transcribing = False
        self._settings_open = False

        pid = self.cfg.get("active_provider", "groq")
        self.transcriber = MultiProviderTranscriber(pid, get_active_provider_config(self.cfg))
        self.recorder = AudioRecorder(
            on_levels=lambda lvls: self._levels_ready.emit(lvls),
            on_auto_stop=lambda: self._auto_stop_ready.emit(),
        )
        self.hotkeys = GlobalHotkeyManager(self)

        # Floating minimal microphone pill
        self.pill = FloatingDictationPill(
            hotkey=self.cfg.get("hotkey", "altgr"),
            smart_cleanup=bool(self.cfg.get("smart_cleanup", True)),
        )
        self.pill.place_at(self.cfg.get("window_x"), self.cfg.get("window_y"))

        # Connect pill signals
        self.pill.mic_clicked.connect(self.toggle_recording)
        self.pill.cancel_clicked.connect(self.cancel_recording)
        self.pill.settings_clicked.connect(self.open_settings)
        self.pill.hide_clicked.connect(self.pill.hide)
        self.pill.position_changed.connect(self._on_pill_moved)

        # Connect worker signals
        self._levels_ready.connect(self.pill.set_levels)
        self._auto_stop_ready.connect(self._on_auto_stop_silence)
        self._status_update.connect(lambda msg: self.pill.set_state(FloatingDictationPill.STATE_TRANSCRIBING, msg))
        self._transcription_done.connect(self._on_transcription_done)
        self._transcription_error.connect(self._on_transcription_error)
        self._update_ready.connect(self._on_background_update_found)
        self._update_installed.connect(self._on_background_update_installed)

        # Connect global hotkeys
        self.hotkeys.toggle_triggered.connect(self.toggle_recording)
        self.hotkeys.hold_started.connect(self.start_recording)
        self.hotkeys.hold_released.connect(self.stop_and_transcribe)
        self.hotkeys.cancel_pressed.connect(self.cancel_recording)

        # Setup System Tray
        self._setup_tray()

        if not self.cfg.get("auto_hide", True):
            self.pill.show()

        self.hotkeys.set_hwnd(int(self.pill.winId()))
        hk = self.cfg.get("hotkey", "altgr")
        mode = self.cfg.get("mode", "toggle")
        ok_hk = self.hotkeys.configure(hotkey=hk, mode=mode)
        log.info(
            "Dikte started (provider=%s, hotkey=%s, mode=%s, auto_hide=%s, auto_stop=%s, win32_ok=%s)",
            pid,
            hk,
            mode,
            self.cfg.get("auto_hide", True),
            self.cfg.get("auto_stop_silence", 1.8),
            ok_hk,
        )

        hk_disp = format_hotkey_display(hk)
        self.tray.showMessage(
            f"Dikte v{APP_VERSION} Arka Planda Çalışıyor",
            f"Konuşmak için {hk_disp} tuşuna bir kez basın. Susunca otomatik yazıp kapanır.",
            QSystemTrayIcon.Information,
            4000,
        )

        # Silent background GitHub update check 5s after startup
        if self.cfg.get("auto_update", True):
            QTimer.singleShot(5000, self._check_updates_background)

        # Friendly first-run setup: if no API key configured yet (fresh install), open Settings automatically
        if pid != "local_whisper" and not get_active_api_keys(self.cfg):
            QTimer.singleShot(900, self.open_settings)

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(make_tray_icon("idle"), self)
        self._update_tray_tooltip()

        menu = QMenu()
        self.act_toggle_rec = QAction("Dikteyi Başlat / Durdur", self)
        self.act_toggle_rec.triggered.connect(self.toggle_recording)
        menu.addAction(self.act_toggle_rec)

        self.act_show_pill = QAction("Mikrofon Çubuğunu Göster / Gizle", self)
        self.act_show_pill.triggered.connect(self._toggle_pill_visibility)
        menu.addAction(self.act_show_pill)

        menu.addSeparator()

        self.act_smart = QAction("Akıllı Temizleme (Dolgu/Noktalama)", self)
        self.act_smart.setCheckable(True)
        self.act_smart.setChecked(bool(self.cfg.get("smart_cleanup", True)))
        self.act_smart.triggered.connect(self.toggle_smart_cleanup)
        menu.addAction(self.act_smart)

        act_settings = QAction("Ayarlar ve API Sağlayıcıları...", self)
        act_settings.triggered.connect(self.open_settings)
        menu.addAction(act_settings)

        act_update = QAction("Güncellemeleri Kontrol Et...", self)
        act_update.triggered.connect(self._manual_update_check)
        menu.addAction(act_update)

        menu.addSeparator()

        act_quit = QAction("Çıkış", self)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _update_tray_tooltip(self):
        hk_disp = format_hotkey_display(self.cfg.get("hotkey", "altgr"))
        pcfg = get_active_provider_config(self.cfg)
        pname = pcfg.get("name", self.cfg.get("active_provider", "Groq"))
        model = pcfg.get("model", "")
        self.tray.setToolTip(f"Dikte ({pname} · {model})\nKısayol: {hk_disp}")

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._toggle_pill_visibility()

    def _toggle_pill_visibility(self):
        if self.pill.isVisible():
            self.pill.hide()
        else:
            self.pill.show()
            self.pill.raise_()

    def _on_pill_moved(self, x: int, y: int):
        self.cfg["window_x"] = x
        self.cfg["window_y"] = y
        save_config(self.cfg)

    def toggle_smart_cleanup(self):
        new_val = not bool(self.cfg.get("smart_cleanup", True))
        self.cfg["smart_cleanup"] = new_val
        save_config(self.cfg)
        self.act_smart.setChecked(new_val)
        label = "Akıllı temizleme: Açık" if new_val else "Akıllı temizleme: Kapalı"
        self.pill.set_state(FloatingDictationPill.STATE_SUCCESS, label, auto_reset_ms=1300)

    def toggle_recording(self):
        log.info("toggle_recording called (is_recording=%s, busy=%s)", self.recorder.is_recording, self._busy_transcribing)
        if self._settings_open:
            return
        if self.recorder.is_recording:
            self.stop_and_transcribe()
        else:
            self.start_recording()

    def start_recording(self):
        if self._settings_open or self.recorder.is_recording or self._busy_transcribing:
            return

        # Warn if user hasn't clicked inside a text input / editable field yet
        if self.cfg.get("require_text_input", True) and not has_active_text_input():
            log.info("Dictation blocked: no active text input focused (%s)", get_last_focus_debug())
            if not self.pill.isVisible():
                self.pill.show()
            self.pill.raise_()
            self.pill.set_state(
                FloatingDictationPill.STATE_ERROR,
                "Önce metin alanı seçin",
                auto_reset_ms=2200,
            )
            if self.cfg.get("sound_effects", True):
                play_chime("cancel")
            if self.cfg.get("auto_hide", True):
                QTimer.singleShot(2250, self._hide_if_idle)
            return

        pid = self.cfg.get("active_provider", "groq")
        has_offline = bool(self.cfg.get("offline_fallback", True))
        if pid != "local_whisper" and not get_active_api_keys(self.cfg) and not has_offline:
            self.pill.show()
            self.pill.set_state(FloatingDictationPill.STATE_ERROR, "API anahtarı eksik!", auto_reset_ms=2500)
            self.open_settings()
            return

        try:
            auto_stop = float(self.cfg.get("auto_stop_silence", 1.8))
            self.recorder.start(device=self.cfg.get("input_device"), auto_stop_silence=auto_stop)
            log.info("Recording started (device=%s, auto_stop=%.1fs)", self.cfg.get("input_device"), auto_stop)
        except Exception as e:
            log.exception("Failed to start microphone")
            self.pill.show()
            self.pill.set_state(FloatingDictationPill.STATE_ERROR, "Mikrofon açılamadı", auto_reset_ms=2600)
            self.tray.showMessage("Mikrofon Hatası", str(e), QSystemTrayIcon.Warning, 3000)
            return

        self.hotkeys.set_recording_active(True)
        if not self.pill.isVisible():
            self.pill.show()
        self.pill.raise_()
        self.pill.set_state(FloatingDictationPill.STATE_LISTENING)
        self.tray.setIcon(make_tray_icon("listening"))

        if self.cfg.get("sound_effects", True):
            play_chime("start")

    def _on_auto_stop_silence(self):
        if self.recorder.is_recording:
            log.info("Auto-stop triggered by silence VAD")
            self.stop_and_transcribe()

    def cancel_recording(self):
        if not self.recorder.is_recording:
            return
        self.recorder.cancel()
        self.hotkeys.set_recording_active(False)
        self.tray.setIcon(make_tray_icon("idle"))
        if self.cfg.get("sound_effects", True):
            play_chime("cancel")
        self.pill.set_state(FloatingDictationPill.STATE_ERROR, "İptal edildi", auto_reset_ms=1100)
        if self.cfg.get("auto_hide", True):
            QTimer.singleShot(1150, self._hide_if_idle)

    def stop_and_transcribe(self):
        if not self.recorder.is_recording:
            return

        raw_audio = self.recorder.stop()
        self.hotkeys.set_recording_active(False)

        if self.cfg.get("sound_effects", True):
            play_chime("stop")

        if raw_audio is None or len(raw_audio) == 0:
            self.tray.setIcon(make_tray_icon("idle"))
            self.pill.set_state(FloatingDictationPill.STATE_ERROR, "Ses algılanmadı", auto_reset_ms=1400)
            if self.cfg.get("auto_hide", True):
                QTimer.singleShot(1450, self._hide_if_idle)
            return

        self._busy_transcribing = True
        self.pill.set_state(FloatingDictationPill.STATE_TRANSCRIBING, "Çevriliyor...")
        self.tray.setIcon(make_tray_icon("transcribing"))

        noise_red = bool(self.cfg.get("noise_reduction", True))
        lang = self.cfg.get("language", "tr")
        smart_clean = bool(self.cfg.get("smart_cleanup", True))
        self_corr = bool(self.cfg.get("self_correction", True))
        period_only = bool(self.cfg.get("period_only_punctuation", False))
        custom_dict = list(self.cfg.get("custom_dictionary", []))
        offline_fb = bool(self.cfg.get("offline_fallback", True))
        offline_model = str(self.cfg.get("offline_whisper_model", "small"))

        def _worker():
            t0 = time.monotonic()
            try:
                import numpy as np
                raw_peak = float(np.max(np.abs(raw_audio)))
                raw_rms = float(np.sqrt(np.mean(raw_audio * raw_audio)))
                log.info("Recording stopped: samples=%d dur=%.2fs peak=%.5f rms=%.5f",
                         len(raw_audio), len(raw_audio) / 16000.0, raw_peak, raw_rms)

                wav_bytes, duration = process_audio_to_wav(raw_audio, noise_reduction=noise_red)
                if wav_bytes is None:
                    log.warning("Audio rejected as silence/too quiet (peak=%.5f rms=%.5f)", raw_peak, raw_rms)
                    self._transcription_error.emit("Ses çok kısık / yok")
                    return

                text = self.transcriber.transcribe(
                    wav_bytes=wav_bytes,
                    language=lang,
                    smart_cleanup=smart_clean,
                    self_correction=self_corr,
                    period_only_punctuation=period_only,
                    custom_dictionary=custom_dict,
                    offline_fallback=offline_fb,
                    offline_whisper_model=offline_model,
                    on_status=lambda s: self._status_update.emit(s),
                )
                elapsed = time.monotonic() - t0
                log.info("Transcription result (%.2fs): %r", elapsed, text)
                if not text:
                    self._transcription_error.emit("Konuşma algılanmadı")
                    return
                self._transcription_done.emit(text, elapsed)
            except Exception as exc:
                log.exception("Transcription failed")
                err_str = str(exc)
                if "401" in err_str or "403" in err_str or "invalid_api_key" in err_str.lower():
                    self._transcription_error.emit("Geçersiz API anahtarı!")
                elif "429" in err_str or "rate" in err_str.lower():
                    self._transcription_error.emit("API hız limiti (429)")
                elif "connection" in err_str.lower() or "timeout" in err_str.lower():
                    self._transcription_error.emit("İnternet bağlantı hatası")
                else:
                    self._transcription_error.emit("Çeviri hatası")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_transcription_done(self, text: str, elapsed: float):
        self._busy_transcribing = False
        self.tray.setIcon(make_tray_icon("idle"))

        self.history.insert(0, text)
        if len(self.history) > 25:
            self.history = self.history[:25]

        if self.cfg.get("auto_paste", True):
            insert_text_at_cursor(
                text,
                add_trailing_space=bool(self.cfg.get("add_trailing_space", True)),
            )

        preview = text if len(text) <= 22 else text[:20] + "…"
        self.pill.set_state(
            FloatingDictationPill.STATE_SUCCESS,
            f"✓ {preview}",
            auto_reset_ms=1400,
        )
        if self.cfg.get("auto_hide", True):
            QTimer.singleShot(1450, self._hide_if_idle)

    def _on_transcription_error(self, msg: str):
        self._busy_transcribing = False
        self.tray.setIcon(make_tray_icon("idle"))
        self.pill.set_state(FloatingDictationPill.STATE_ERROR, msg, auto_reset_ms=1800)
        if self.cfg.get("auto_hide", True):
            QTimer.singleShot(1850, self._hide_if_idle)

    def _hide_if_idle(self):
        if not self.recorder.is_recording and not self._busy_transcribing:
            self.pill.hide()

    def open_settings(self):
        if self._settings_open:
            return
        # If user clicked the gear icon on the pill while listening, cleanly cancel recording first
        if self.recorder.is_recording:
            self.recorder.cancel()
            self.hotkeys.set_recording_active(False)
            self.tray.setIcon(make_tray_icon("idle"))
            self.pill.set_state(FloatingDictationPill.STATE_IDLE)

        self._settings_open = True
        dlg = SettingsDialog(
            config=self.cfg,
            history=self.history,
            on_pause_hotkey=self.hotkeys.set_paused,
        )
        dlg.update_restart_requested.connect(self.quit_app)
        accepted = dlg.exec()
        self._settings_open = False

        if accepted:
            new_cfg = dlg.get_updated_config()
            self.cfg = new_cfg
            save_config(self.cfg)

            set_startup_enabled(bool(self.cfg.get("start_with_windows", False)))

            pid = self.cfg.get("active_provider", "groq")
            self.transcriber.configure(pid, get_active_provider_config(self.cfg))
            self.hotkeys.configure(
                hotkey=self.cfg.get("hotkey", "altgr"),
                mode=self.cfg.get("mode", "toggle"),
            )
            self.pill.set_hotkey_text(self.cfg.get("hotkey", "altgr"))
            self.act_smart.setChecked(bool(self.cfg.get("smart_cleanup", True)))
            self._update_tray_tooltip()

            if self.cfg.get("auto_hide", True):
                self._hide_if_idle()
            else:
                self.pill.show()

    def _check_updates_background(self):
        def _worker():
            rel, _ = check_for_update()
            if rel is not None:
                self._update_ready.emit(rel)

        threading.Thread(target=_worker, daemon=True).start()

    def _manual_update_check(self):
        def _worker():
            rel, err = check_for_update()
            if err:
                self.tray.showMessage("Güncelleme", f"Kontrol edilemedi: {err}", QSystemTrayIcon.Warning, 3000)
            elif rel is None:
                self.tray.showMessage("Dikte Güncel", f"En son sürümü (v{APP_VERSION}) kullanıyorsunuz.", QSystemTrayIcon.Information, 3000)
            else:
                self._update_ready.emit(rel)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_background_update_found(self, rel):
        log.info("New release found on GitHub: v%s", rel.version)
        if is_compiled_exe() and rel.download_url and self.cfg.get("auto_update", True):
            self.tray.showMessage(
                f"Yeni Güncelleme: v{rel.version}",
                "Yeni sürüm arka planda indiriliyor, bitince otomatik güncellenecek...",
                QSystemTrayIcon.Information,
                4000,
            )

            def _dl():
                ok, msg = download_and_install_update(rel)
                self._update_installed.emit(ok, msg)

            threading.Thread(target=_dl, daemon=True).start()
        else:
            self.tray.showMessage(
                f"Yeni Sürüm Mevcut: v{rel.version}",
                "Güncellemek için Ayarlar'dan 'Güncelleme Kontrol Et' butonuna tıklayın.",
                QSystemTrayIcon.Information,
                5000,
            )

    def _on_background_update_installed(self, ok: bool, msg: str):
        if ok:
            self.tray.showMessage("Dikte Güncellendi", msg, QSystemTrayIcon.Information, 3000)
            QTimer.singleShot(800, self.quit_app)
        else:
            log.warning("Auto-update failed: %s", msg)

    def quit_app(self):
        self.recorder.cancel()
        self.hotkeys.stop()
        self.tray.hide()
        self.pill.close()
        QApplication.quit()


def main():
    _install_crash_guards()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Dikte")

    controller = DictationController()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
