import copy
import ctypes
import threading
from typing import Any, Dict, List

import keyboard
import pyperclip
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from audio_engine import list_input_devices
from hotkey_manager import format_hotkey_display
from offline_whisper import download_and_test_model, is_engine_ready, is_model_ready
from startup_manager import is_startup_enabled
from transcriber import MultiProviderTranscriber
from updater import check_for_update, download_and_install_update, is_compiled_exe
from version import APP_VERSION

DARK_QSS = """
QDialog {
    background-color: #18181b;
    color: #f4f4f5;
    font-family: "Segoe UI";
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #2b2b30;
    border-radius: 14px;
    background-color: #202024;
    padding: 6px;
    margin-top: -1px;
}
QTabBar::tab {
    background-color: transparent;
    color: #a1a1aa;
    padding: 9px 16px;
    border-radius: 10px;
    margin-right: 4px;
    margin-bottom: 6px;
    font-weight: 500;
}
QTabBar::tab:hover {
    background-color: #252529;
    color: #e4e4e7;
}
QTabBar::tab:selected {
    background-color: #2c2c32;
    color: #ffffff;
    font-weight: 600;
}
QScrollArea {
    background-color: transparent;
    border: none;
}
QScrollArea > QWidget > QWidget {
    background-color: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 4px 0px;
}
QScrollBar::handle:vertical {
    background: #3a3a42;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #52525b;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
}
QFrame#card {
    background-color: #26262b;
    border: 1px solid #323239;
    border-radius: 12px;
}
QLabel {
    color: #d4d4d8;
    background: transparent;
}
QLabel#sectionTitle {
    color: #ffffff;
    font-size: 12px;
    font-weight: 600;
}
QLabel#mutedHint {
    color: #8f8f99;
    font-size: 11px;
}
QLineEdit, QComboBox, QPlainTextEdit {
    background-color: #18181c;
    color: #f4f4f5;
    border: 1px solid #36363f;
    border-radius: 10px;
    padding: 7px 12px;
}
QLineEdit, QComboBox {
    min-height: 22px;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 1px solid #0078d4;
}
QComboBox::drop-down {
    border: none;
    width: 28px;
}
QComboBox QAbstractItemView {
    background-color: #232328;
    color: #f4f4f5;
    selection-background-color: #0078d4;
    border: 1px solid #383842;
    border-radius: 8px;
    padding: 4px;
    outline: 0;
}
QCheckBox {
    spacing: 10px;
    color: #e4e4e7;
    padding: 4px 2px;
    background: transparent;
}
QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 6px;
    border: 1px solid #4c4c57;
    background-color: #18181c;
}
QCheckBox::indicator:hover {
    border-color: #71717a;
}
QCheckBox::indicator:checked {
    background-color: #0078d4;
    border-color: #0078d4;
}
QPushButton {
    background-color: #2d2d34;
    color: #f4f4f5;
    border: 1px solid #3e3e48;
    border-radius: 10px;
    padding: 7px 15px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #383842;
}
QPushButton#pillBtn {
    border-radius: 10px;
    min-height: 24px;
    padding: 4px 12px;
    font-size: 11px;
    background-color: #222227;
    border: 1px solid #373740;
}
QPushButton#pillBtn:hover {
    background-color: #31313a;
    border-color: #52525e;
}
QPushButton#primaryBtn {
    background-color: #0078d4;
    border: 1px solid #1687df;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#primaryBtn:hover {
    background-color: #1484dc;
}
QPushButton#recordBtn {
    background-color: #2d2d34;
    border: 1px solid #4c4c58;
    color: #ffffff;
}
QPushButton#recordBtn:hover {
    background-color: #3a3a45;
}
QPushButton#dangerBtn {
    background-color: #362225;
    border: 1px solid #6b3538;
    color: #fca5a5;
}
QPushButton#dangerBtn:hover {
    background-color: #492a2e;
}
QListWidget {
    background-color: #18181c;
    border: 1px solid #32323a;
    border-radius: 10px;
    padding: 4px;
    color: #e4e4e7;
    outline: 0;
}
QListWidget::item {
    padding: 8px 10px;
    border-radius: 7px;
    margin: 1px 0px;
}
QListWidget::item:selected {
    background-color: #2f2f38;
}
"""

PROVIDER_ORDER = ["groq", "google", "openrouter", "custom", "local_whisper"]

LOCAL_WHISPER_MODELS = [
    ("tiny — Çok hızlı (~75 MB)", "tiny"),
    ("base — Hızlı (~140 MB)", "base"),
    ("small — Dengeli, Önerilen (~460 MB)", "small"),
    ("medium — Yüksek doğruluk (~1.5 GB)", "medium"),
    ("turbo — Hızlı & yüksek doğruluk (~1.6 GB)", "turbo"),
    ("large-v3 — En yüksek doğruluk (~3 GB)", "large-v3"),
]


def _mask_key(k: str) -> str:
    s = k.strip()
    if len(s) <= 10:
        return "•" * len(s)
    return f"{s[:7]}••••••••{s[-4:]}"


def _make_card() -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(10)
    return card, lay


class SettingsDialog(QDialog):
    """Modern rounded dark settings dialog with clean card layout and zero overlap."""

    _hotkey_captured = Signal(str)
    _api_test_finished = Signal(bool, str)
    _update_check_done = Signal(object, object)
    _update_install_done = Signal(bool, str)
    _offline_progress = Signal(str, int)
    _offline_done = Signal(bool, str)
    update_restart_requested = Signal()

    def __init__(
        self,
        config: Dict[str, Any],
        history: List[str],
        on_pause_hotkey=None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"Dikte Ayarları — v{APP_VERSION}")
        self.setMinimumSize(580, 620)
        self.resize(600, 660)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setStyleSheet(DARK_QSS)

        self._config = copy.deepcopy(config)
        self._providers = copy.deepcopy(self._config.get("providers", {}))
        self._current_pid = self._config.get("active_provider", "groq")
        if self._current_pid not in self._providers:
            self._current_pid = "groq"

        self._history = list(history)
        self._on_pause_hotkey = on_pause_hotkey
        self._capturing_hotkey = False
        self._hotkey_value = self._config.get("hotkey", "altgr")

        self._hotkey_captured.connect(self._on_hotkey_captured)
        self._api_test_finished.connect(self._on_api_test_result)
        self._update_check_done.connect(self._on_update_check_done)
        self._update_install_done.connect(self._on_update_install_done)
        self._offline_progress.connect(self._on_offline_progress)
        self._offline_done.connect(self._on_offline_done)

        self._build_ui()
        self._load_provider_fields(self._current_pid)
        self._center_on_screen()

    def _center_on_screen(self):
        screen = QApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + (geo.height() - self.height()) // 2
        self.move(max(geo.x(), x), max(geo.y(), y))

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(20, self._force_bring_to_front)

    def _force_bring_to_front(self):
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_SHOWWINDOW = 0x0040
            HWND_TOPMOST = -1
            SW_RESTORE = 9

            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
            fg_hwnd = user32.GetForegroundWindow()
            cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
            if fg_tid and fg_tid != cur_tid:
                user32.AttachThreadInput(fg_tid, cur_tid, True)
                user32.SetForegroundWindow(hwnd)
                user32.BringWindowToTop(hwnd)
                user32.AttachThreadInput(fg_tid, cur_tid, False)
            else:
                user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
        self.raise_()
        self.activateWindow()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header row with version badge
        hdr_row = QHBoxLayout()
        header = QLabel("Dikte Ayarları")
        header.setFont(QFont("Segoe UI", 14, QFont.Bold))
        header.setStyleSheet("color: #ffffff;")
        ver_badge = QLabel(f"v{APP_VERSION}")
        ver_badge.setStyleSheet(
            "background-color: #2b2b33; color: #a1a1aa; border-radius: 10px; "
            "padding: 3px 10px; font-size: 11px; font-weight: 600;"
        )
        hdr_row.addWidget(header)
        hdr_row.addSpacing(8)
        hdr_row.addWidget(ver_badge)
        hdr_row.addStretch(1)
        root.addLayout(hdr_row)

        tabs = QTabWidget()
        root.addWidget(tabs, 1)

        # --- TAB 1: Genel ve Kısayol (inside smooth QScrollArea so nothing ever overlaps!) ---
        scroll_g = QScrollArea()
        scroll_g.setWidgetResizable(True)
        tab_general = QWidget()
        lay_g = QVBoxLayout(tab_general)
        lay_g.setContentsMargins(8, 10, 8, 10)
        lay_g.setSpacing(12)

        # Card 1: Kısayol & Tetikleme
        card_hk, c_hk = _make_card()
        lbl_hk_title = QLabel("Kısayol ve Kapanma")
        lbl_hk_title.setObjectName("sectionTitle")
        c_hk.addWidget(lbl_hk_title)

        hk_row = QHBoxLayout()
        hk_row.setSpacing(8)
        self.lbl_hotkey = QLineEdit(format_hotkey_display(self._hotkey_value))
        self.lbl_hotkey.setReadOnly(True)
        self.lbl_hotkey.setFixedHeight(36)
        self.btn_record_hk = QPushButton("Kısayol Kaydet")
        self.btn_record_hk.setObjectName("recordBtn")
        self.btn_record_hk.setFixedHeight(36)
        self.btn_record_hk.clicked.connect(self._start_hotkey_capture)
        hk_row.addWidget(self.lbl_hotkey, 1)
        hk_row.addWidget(self.btn_record_hk)
        c_hk.addLayout(hk_row)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        for label, val in [
            ("AltGr (Önerilen)", "altgr"),
            ("Alt+X", "alt+x"),
            ("F8", "f8"),
            ("Ctrl+Alt+Space", "ctrl+alt+space"),
        ]:
            b = QPushButton(label)
            b.setObjectName("pillBtn")
            b.clicked.connect(lambda checked=False, v=val: self._set_hotkey(v))
            preset_row.addWidget(b)
        c_hk.addLayout(preset_row)

        # Clean QGridLayout for Auto-Stop, Kayıt Modu, Dil, Mikrofon (guaranteed zero overlap!)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)

        grid.addWidget(QLabel("Susunca Otomatik Kapanma:"), 0, 0, 1, 2)
        self.cmb_autostop = QComboBox()
        self.cmb_autostop.setFixedHeight(36)
        self.cmb_autostop.addItem("1.2 saniye (Çok hızlı)", 1.2)
        self.cmb_autostop.addItem("1.8 saniye (Önerilen)", 1.8)
        self.cmb_autostop.addItem("2.5 saniye (Rahat)", 2.5)
        self.cmb_autostop.addItem("Kapalı (Tekrar kısayola basarak durdur)", 0.0)
        saved_as = float(self._config.get("auto_stop_silence", 1.8))
        idx_as = self.cmb_autostop.findData(saved_as)
        self.cmb_autostop.setCurrentIndex(idx_as if idx_as >= 0 else 1)
        grid.addWidget(self.cmb_autostop, 1, 0, 1, 2)

        grid.setRowMinimumHeight(2, 6)

        grid.addWidget(QLabel("Kayıt Modu:"), 3, 0)
        grid.addWidget(QLabel("Dil:"), 3, 1)

        self.cmb_mode = QComboBox()
        self.cmb_mode.setFixedHeight(36)
        self.cmb_mode.addItem("Tek Basış (Aç/Kapat)", "toggle")
        self.cmb_mode.addItem("Basılı Tut-Konuş", "hold")
        idx_mode = self.cmb_mode.findData(self._config.get("mode", "toggle"))
        if idx_mode >= 0:
            self.cmb_mode.setCurrentIndex(idx_mode)
        grid.addWidget(self.cmb_mode, 4, 0)

        self.cmb_lang = QComboBox()
        self.cmb_lang.setFixedHeight(36)
        self.cmb_lang.addItem("Türkçe (Önerilen)", "tr")
        self.cmb_lang.addItem("Otomatik Algıla", "auto")
        self.cmb_lang.addItem("İngilizce", "en")
        idx_lang = self.cmb_lang.findData(self._config.get("language", "tr"))
        if idx_lang >= 0:
            self.cmb_lang.setCurrentIndex(idx_lang)
        grid.addWidget(self.cmb_lang, 4, 1)

        grid.setRowMinimumHeight(5, 6)

        grid.addWidget(QLabel("Mikrofon:"), 6, 0, 1, 2)
        self.cmb_mic = QComboBox()
        self.cmb_mic.setFixedHeight(36)
        self.cmb_mic.addItem("Varsayılan Sistem Mikrofonu", None)
        saved_dev = self._config.get("input_device", None)
        for dev_idx, dev_name in list_input_devices():
            self.cmb_mic.addItem(dev_name, dev_idx)
        idx_dev = self.cmb_mic.findData(saved_dev)
        if idx_dev >= 0:
            self.cmb_mic.setCurrentIndex(idx_dev)
        grid.addWidget(self.cmb_mic, 7, 0, 1, 2)

        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        c_hk.addLayout(grid)
        lay_g.addWidget(card_hk)

        # Card 2: Davranış & Temizleme Seçenekleri
        card_opt, c_opt = _make_card()
        lbl_opt_title = QLabel("Ses, Temizleme ve Sistem")
        lbl_opt_title.setObjectName("sectionTitle")
        c_opt.addWidget(lbl_opt_title)
        c_opt.setSpacing(6)

        self.chk_startup = QCheckBox("Windows açıldığında otomatik başlat (arka planda sessizce)")
        self.chk_startup.setChecked(is_startup_enabled())
        c_opt.addWidget(self.chk_startup)

        self.chk_auto_update = QCheckBox("Yeni sürüm çıkınca GitHub'dan otomatik indir ve güncelle")
        self.chk_auto_update.setChecked(bool(self._config.get("auto_update", True)))
        c_opt.addWidget(self.chk_auto_update)

        self.chk_noise = QCheckBox("Gürültü ve sessizlik temizleyici (uğultu ve dip sesleri atar)")
        self.chk_noise.setChecked(bool(self._config.get("noise_reduction", True)))
        c_opt.addWidget(self.chk_noise)

        self.chk_smart = QCheckBox("Akıllı metin temizleme (ııı/eee dolgu seslerini ve noktalamayı düzeltir)")
        self.chk_smart.setChecked(bool(self._config.get("smart_cleanup", True)))
        c_opt.addWidget(self.chk_smart)

        self.chk_self_corr = QCheckBox("Fikir değiştirme düzeltmesi ('pardon 4'te', 'onu sil pazartesi olsun' gibi)")
        self.chk_self_corr.setChecked(bool(self._config.get("self_correction", True)))
        c_opt.addWidget(self.chk_self_corr)

        self.chk_period_only = QCheckBox("Sade noktalama modu (virgül, tırnak vb. koyma; sadece nokta kullan)")
        self.chk_period_only.setChecked(bool(self._config.get("period_only_punctuation", False)))
        c_opt.addWidget(self.chk_period_only)

        self.chk_sounds = QCheckBox("Başlat / durdur ses efekti")
        self.chk_sounds.setChecked(bool(self._config.get("sound_effects", True)))
        c_opt.addWidget(self.chk_sounds)

        self.chk_autohide = QCheckBox("Arka planda gizli çalış (sadece kısayola basınca mikrofon çıksın)")
        self.chk_autohide.setChecked(bool(self._config.get("auto_hide", True)))
        c_opt.addWidget(self.chk_autohide)

        self.chk_req_input = QCheckBox("Metin alanı seçili değilse uyar (yazı kutusu seçmeden kaydı başlatma)")
        self.chk_req_input.setChecked(bool(self._config.get("require_text_input", True)))
        c_opt.addWidget(self.chk_req_input)

        self.chk_space = QCheckBox("Yazdırılan cümlenin sonuna boşluk ekle")
        self.chk_space.setChecked(bool(self._config.get("add_trailing_space", True)))
        c_opt.addWidget(self.chk_space)

        lay_g.addWidget(card_opt)
        lay_g.addStretch(1)

        scroll_g.setWidget(tab_general)
        tabs.addTab(scroll_g, "Genel ve Kısayol")

        # --- TAB 2: Sağlayıcı ve API ---
        tab_api = QWidget()
        lay_a = QVBoxLayout(tab_api)
        lay_a.setContentsMargins(8, 10, 8, 10)
        lay_a.setSpacing(12)

        card_prov, c_prov = _make_card()
        lbl_p_title = QLabel("Yapay Zeka Sağlayıcısı")
        lbl_p_title.setObjectName("sectionTitle")
        c_prov.addWidget(lbl_p_title)

        grid_p = QGridLayout()
        grid_p.setHorizontalSpacing(12)
        grid_p.setVerticalSpacing(6)
        grid_p.addWidget(QLabel("Aktif Sağlayıcı:"), 0, 0)
        grid_p.addWidget(QLabel("Model:"), 0, 1)

        self.cmb_provider = QComboBox()
        self.cmb_provider.setFixedHeight(36)
        for pid in PROVIDER_ORDER:
            if pid in self._providers:
                self.cmb_provider.addItem(self._providers[pid].get("name", pid), pid)
        for pid, pdata in self._providers.items():
            if pid not in PROVIDER_ORDER:
                self.cmb_provider.addItem(pdata.get("name", pid), pid)
        idx_prov = self.cmb_provider.findData(self._current_pid)
        if idx_prov >= 0:
            self.cmb_provider.setCurrentIndex(idx_prov)
        self.cmb_provider.currentIndexChanged.connect(self._on_provider_changed)
        grid_p.addWidget(self.cmb_provider, 1, 0)

        self.cmb_model = QComboBox()
        self.cmb_model.setEditable(True)
        self.cmb_model.setFixedHeight(36)
        grid_p.addWidget(self.cmb_model, 1, 1)
        grid_p.setColumnStretch(0, 1)
        grid_p.setColumnStretch(1, 1)
        c_prov.addLayout(grid_p)

        self.lbl_base_url = QLabel("Base URL (Özel sunucu / API adresi):")
        self.txt_base_url = QLineEdit()
        self.txt_base_url.setFixedHeight(36)
        self.txt_base_url.setPlaceholderText("https://api.openai.com/v1")
        c_prov.addWidget(self.lbl_base_url)
        c_prov.addWidget(self.txt_base_url)
        lay_a.addWidget(card_prov)

        card_keys, c_keys = _make_card()
        self.lbl_keys_hdr = QLabel("API Anahtarları (limit dolunca otomatik sıradakine geçer)")
        self.lbl_keys_hdr.setObjectName("sectionTitle")
        c_keys.addWidget(self.lbl_keys_hdr)

        add_key_row = QHBoxLayout()
        add_key_row.setSpacing(8)
        self.txt_new_key = QLineEdit()
        self.txt_new_key.setFixedHeight(36)
        self.txt_new_key.setEchoMode(QLineEdit.Password)
        self.txt_new_key.setPlaceholderText("Yeni API anahtarını buraya yapıştırın...")
        self.btn_toggle_eye = QPushButton("Göster")
        self.btn_toggle_eye.setFixedHeight(36)
        self.btn_toggle_eye.clicked.connect(self._toggle_key_visibility)
        self.btn_add_key = QPushButton("+ Ekle")
        self.btn_add_key.setObjectName("primaryBtn")
        self.btn_add_key.setFixedHeight(36)
        self.btn_add_key.clicked.connect(self._add_api_key)
        add_key_row.addWidget(self.txt_new_key, 1)
        add_key_row.addWidget(self.btn_toggle_eye)
        add_key_row.addWidget(self.btn_add_key)
        c_keys.addLayout(add_key_row)

        self.lst_keys = QListWidget()
        self.lst_keys.setMaximumHeight(115)
        c_keys.addWidget(self.lst_keys)

        key_actions = QHBoxLayout()
        self.btn_del_key = QPushButton("Seçili Anahtarı Sil")
        self.btn_del_key.setObjectName("dangerBtn")
        self.btn_del_key.clicked.connect(self._delete_selected_key)
        self.btn_test_api = QPushButton("Bağlantıyı Test Et")
        self.btn_test_api.clicked.connect(self._test_api)
        key_actions.addWidget(self.btn_del_key)
        key_actions.addStretch(1)
        key_actions.addWidget(self.btn_test_api)
        c_keys.addLayout(key_actions)

        self.lbl_api_status = QLabel("")
        self.lbl_api_status.setWordWrap(True)
        c_keys.addWidget(self.lbl_api_status)

        lay_a.addWidget(card_keys)
        lay_a.addStretch(1)
        tabs.addTab(tab_api, "Sağlayıcı ve API")

        # --- TAB 3: Sözlük ve Offline ---
        tab_dict = QWidget()
        lay_d = QVBoxLayout(tab_dict)
        lay_d.setContentsMargins(8, 10, 8, 10)
        lay_d.setSpacing(12)

        card_dict, c_dict = _make_card()
        lbl_d_title = QLabel("Kişisel Sözlük / Özel Terimler")
        lbl_d_title.setObjectName("sectionTitle")
        c_dict.addWidget(lbl_d_title)
        lbl_d_hint = QLabel("Her satıra bir terim ('PySide6') veya kesin düzeltme kuralı ('grok -> Groq') yazın:")
        lbl_d_hint.setObjectName("mutedHint")
        c_dict.addWidget(lbl_d_hint)

        self.txt_dictionary = QPlainTextEdit()
        self.txt_dictionary.setPlaceholderText(
            "Groq\nPySide6\nOpenRouter\ngrok -> Groq\npay sayd -> PySide6"
        )
        saved_dict = self._config.get("custom_dictionary", [])
        if isinstance(saved_dict, list) and saved_dict:
            self.txt_dictionary.setPlainText("\n".join(str(x) for x in saved_dict))
        self.txt_dictionary.setMinimumHeight(130)
        c_dict.addWidget(self.txt_dictionary)
        lay_d.addWidget(card_dict)

        card_off, c_off = _make_card()
        lbl_off_title = QLabel("Çevrimdışı (Offline) Yedek Modu")
        lbl_off_title.setObjectName("sectionTitle")
        c_off.addWidget(lbl_off_title)

        self.chk_offline_fallback = QCheckBox(
            "İnternet kesilirse veya API hata verirse yerel Whisper ile devam et"
        )
        self.chk_offline_fallback.setChecked(bool(self._config.get("offline_fallback", True)))
        c_off.addWidget(self.chk_offline_fallback)

        c_off.addWidget(QLabel("Yerel Whisper Modeli:"))
        off_row = QHBoxLayout()
        off_row.setSpacing(8)
        self.cmb_offline_model = QComboBox()
        self.cmb_offline_model.setFixedHeight(36)
        for label, val in LOCAL_WHISPER_MODELS:
            self.cmb_offline_model.addItem(label, val)
        saved_om = self._config.get("offline_whisper_model", "small")
        idx_om = self.cmb_offline_model.findData(saved_om)
        self.cmb_offline_model.setCurrentIndex(idx_om if idx_om >= 0 else 2)
        self.cmb_offline_model.currentIndexChanged.connect(self._refresh_offline_status)

        self.btn_dl_offline = QPushButton("İndir ve Test Et")
        self.btn_dl_offline.setObjectName("primaryBtn")
        self.btn_dl_offline.setFixedHeight(36)
        self.btn_dl_offline.clicked.connect(self._start_offline_download_test)
        off_row.addWidget(self.cmb_offline_model, 1)
        off_row.addWidget(self.btn_dl_offline)
        c_off.addLayout(off_row)

        self.lbl_offline_status = QLabel("")
        self.lbl_offline_status.setWordWrap(True)
        c_off.addWidget(self.lbl_offline_status)
        self._refresh_offline_status()

        lay_d.addWidget(card_off)
        lay_d.addStretch(1)
        tabs.addTab(tab_dict, "Sözlük ve Offline")

        # --- TAB 4: Geçmiş ---
        tab_hist = QWidget()
        lay_h = QVBoxLayout(tab_hist)
        lay_h.setContentsMargins(8, 10, 8, 10)
        lay_h.setSpacing(10)

        card_hist, c_hist = _make_card()
        lbl_h_title = QLabel("Son Dikte Edilen Metinler")
        lbl_h_title.setObjectName("sectionTitle")
        c_hist.addWidget(lbl_h_title)
        lbl_h_hint = QLabel("Kopyalamak için herhangi bir satıra çift tıklayın.")
        lbl_h_hint.setObjectName("mutedHint")
        c_hist.addWidget(lbl_h_hint)

        self.lst_history = QListWidget()
        for item_text in self._history:
            self.lst_history.addItem(QListWidgetItem(item_text))
        self.lst_history.itemDoubleClicked.connect(self._copy_history_item)
        c_hist.addWidget(self.lst_history, 1)

        h_btn_row = QHBoxLayout()
        self.lbl_copy_status = QLabel("")
        btn_copy = QPushButton("Seçili Metni Kopyala")
        btn_copy.clicked.connect(self._copy_selected_history)
        h_btn_row.addWidget(self.lbl_copy_status, 1)
        h_btn_row.addWidget(btn_copy)
        c_hist.addLayout(h_btn_row)

        lay_h.addWidget(card_hist, 1)
        tabs.addTab(tab_hist, f"Geçmiş ({len(self._history)})")

        # Bottom action bar
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.btn_check_update = QPushButton("Güncelleme Kontrol Et")
        self.btn_check_update.setFixedHeight(36)
        self.btn_check_update.clicked.connect(self._check_update_clicked)
        self.lbl_update_status = QLabel("")
        self.lbl_update_status.setStyleSheet("font-size: 11px; color: #94a3b8;")
        bottom.addWidget(self.btn_check_update)
        bottom.addWidget(self.lbl_update_status, 1)

        btn_cancel = QPushButton("İptal")
        btn_cancel.setFixedHeight(36)
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Kaydet")
        btn_save.setObjectName("primaryBtn")
        btn_save.setFixedHeight(36)
        btn_save.clicked.connect(self.accept)
        bottom.addWidget(btn_cancel)
        bottom.addWidget(btn_save)
        root.addLayout(bottom)

    def _save_current_provider_fields(self):
        pdata = self._providers.get(self._current_pid)
        if not pdata:
            return
        pdata["model"] = self.cmb_model.currentText().strip()
        pdata["base_url"] = self.txt_base_url.text().strip()

    def _load_provider_fields(self, pid: str):
        self._current_pid = pid
        pdata = self._providers.get(pid, {})

        self.cmb_model.blockSignals(True)
        self.cmb_model.clear()
        presets = list(pdata.get("preset_models", []))
        cur_model = (pdata.get("model") or "").strip()
        if cur_model and cur_model not in presets:
            presets.insert(0, cur_model)
        for m in presets:
            self.cmb_model.addItem(m)
        if cur_model:
            self.cmb_model.setCurrentText(cur_model)
        self.cmb_model.blockSignals(False)

        is_local = pid == "local_whisper"
        is_custom = pid == "custom"

        self.lbl_base_url.setVisible(not is_local)
        self.txt_base_url.setVisible(not is_local)
        self.txt_base_url.setText(pdata.get("base_url", ""))
        self.txt_base_url.setReadOnly(not is_custom)
        self.txt_base_url.setStyleSheet(
            "" if is_custom else "color: #8c96ad; background-color: #16161a;"
        )

        for w in (self.lbl_keys_hdr, self.txt_new_key, self.btn_toggle_eye, self.btn_add_key, self.lst_keys, self.btn_del_key):
            w.setVisible(not is_local)

        self._refresh_keys_list()
        self.lbl_api_status.setText(
            "Yerel Whisper internet veya API anahtarı gerektirmez." if is_local else ""
        )
        self.lbl_api_status.setStyleSheet("color: #93c5fd;" if is_local else "")

    def _on_provider_changed(self):
        self._save_current_provider_fields()
        new_pid = self.cmb_provider.currentData()
        if new_pid:
            self._load_provider_fields(new_pid)

    def _refresh_keys_list(self):
        self.lst_keys.clear()
        keys = self._providers.get(self._current_pid, {}).get("api_keys", [])
        for i, k in enumerate(keys, 1):
            item = QListWidgetItem(f"{i}.  {_mask_key(k)}")
            item.setData(Qt.UserRole, k)
            self.lst_keys.addItem(item)

    def _add_api_key(self):
        new_k = self.txt_new_key.text().strip()
        if not new_k:
            return
        pdata = self._providers.setdefault(self._current_pid, {})
        keys = pdata.setdefault("api_keys", [])
        if new_k not in keys:
            keys.append(new_k)
        self.txt_new_key.clear()
        self._refresh_keys_list()
        self.lbl_api_status.setText(f"✓ Anahtar eklendi (Toplam {len(keys)} anahtar)")
        self.lbl_api_status.setStyleSheet("color: #4ade80;")

    def _delete_selected_key(self):
        row = self.lst_keys.currentRow()
        if row < 0:
            return
        keys = self._providers.get(self._current_pid, {}).get("api_keys", [])
        if 0 <= row < len(keys):
            keys.pop(row)
            self._refresh_keys_list()

    def _toggle_key_visibility(self):
        if self.txt_new_key.echoMode() == QLineEdit.Password:
            self.txt_new_key.setEchoMode(QLineEdit.Normal)
            self.btn_toggle_eye.setText("Gizle")
        else:
            self.txt_new_key.setEchoMode(QLineEdit.Password)
            self.btn_toggle_eye.setText("Göster")

    def _set_hotkey(self, combo: str):
        self._hotkey_value = combo.strip().lower()
        self.lbl_hotkey.setText(format_hotkey_display(self._hotkey_value))

    def _start_hotkey_capture(self):
        if self._capturing_hotkey:
            return
        self._capturing_hotkey = True
        if self._on_pause_hotkey:
            self._on_pause_hotkey(True)
        self.btn_record_hk.setText("Tuşlara basın...")
        self.btn_record_hk.setEnabled(False)

        def _capture_worker():
            try:
                combo = keyboard.read_hotkey(suppress=False)
                self._hotkey_captured.emit(combo)
            except Exception:
                self._hotkey_captured.emit("")

        threading.Thread(target=_capture_worker, daemon=True).start()

    def _on_hotkey_captured(self, combo: str):
        self._capturing_hotkey = False
        if self._on_pause_hotkey:
            self._on_pause_hotkey(False)
        self.btn_record_hk.setText("Kısayol Kaydet")
        self.btn_record_hk.setEnabled(True)
        if combo and combo.lower() != "esc":
            low = combo.strip().lower()
            if low in ("right alt", "alt gr"):
                low = "altgr"
            self._set_hotkey(low)

    def _test_api(self):
        self._save_current_provider_fields()
        if self._current_pid != "local_whisper" and self.txt_new_key.text().strip():
            self._add_api_key()

        pid = self._current_pid
        pdata = copy.deepcopy(self._providers.get(pid, {}))
        self.btn_test_api.setEnabled(False)
        self.lbl_api_status.setText("Test ediliyor...")
        self.lbl_api_status.setStyleSheet("color: #93c5fd;")

        def _worker():
            tr = MultiProviderTranscriber(pid, pdata)
            ok, msg = tr.test_connection(
                provider_id=pid,
                base_url=pdata.get("base_url"),
                model=pdata.get("model"),
            )
            self._api_test_finished.emit(ok, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_api_test_result(self, ok: bool, msg: str):
        self.btn_test_api.setEnabled(True)
        self.lbl_api_status.setText(msg)
        self.lbl_api_status.setStyleSheet("color: #4ade80;" if ok else "color: #f87171;")

    def _copy_history_item(self, item: QListWidgetItem):
        if item:
            pyperclip.copy(item.text())
            self.lbl_copy_status.setText("✓ Panoya kopyalandı")
            self.lbl_copy_status.setStyleSheet("color: #4ade80;")

    def _copy_selected_history(self):
        item = self.lst_history.currentItem()
        if item:
            self._copy_history_item(item)

    def _refresh_offline_status(self):
        mname = self.cmb_offline_model.currentData() or "small"
        if is_engine_ready() and is_model_ready(mname):
            self.lbl_offline_status.setText(f"✓ Yerel Whisper ({mname}) kurulu ve çevrimdışı kullanıma hazır.")
            self.lbl_offline_status.setStyleSheet("color: #4ade80;")
            self.btn_dl_offline.setText("Test Et")
        else:
            self.lbl_offline_status.setText(
                f"Seçili model ({mname}) henüz indirilmedi. 'İndir ve Test Et' ile otomatik kurabilirsiniz."
            )
            self.lbl_offline_status.setStyleSheet("color: #9e9e9e;")
            self.btn_dl_offline.setText("İndir ve Test Et")

    def _start_offline_download_test(self):
        mname = self.cmb_offline_model.currentData() or "small"
        self.btn_dl_offline.setEnabled(False)
        self.cmb_offline_model.setEnabled(False)
        self.lbl_offline_status.setText(f"Başlatılıyor ({mname})...")
        self.lbl_offline_status.setStyleSheet("color: #93c5fd;")

        def _worker():
            ok, msg = download_and_test_model(
                model_name=mname,
                on_progress=lambda lbl, pct: self._offline_progress.emit(lbl, pct),
            )
            self._offline_done.emit(ok, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_offline_progress(self, label: str, pct: int):
        self.lbl_offline_status.setText(f"{label}... %{pct}")
        self.lbl_offline_status.setStyleSheet("color: #93c5fd;")

    def _on_offline_done(self, ok: bool, msg: str):
        self.btn_dl_offline.setEnabled(True)
        self.cmb_offline_model.setEnabled(True)
        self.lbl_offline_status.setText(msg)
        self.lbl_offline_status.setStyleSheet("color: #4ade80;" if ok else "color: #f87171;")
        if ok:
            self.btn_dl_offline.setText("Test Et")

    def _check_update_clicked(self):
        self.btn_check_update.setEnabled(False)
        self.lbl_update_status.setText("Kontrol ediliyor...")
        self.lbl_update_status.setStyleSheet("font-size: 11px; color: #93c5fd;")

        def _worker():
            rel, err = check_for_update()
            self._update_check_done.emit(rel, err)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_check_done(self, rel, err):
        if err:
            self.btn_check_update.setEnabled(True)
            self.lbl_update_status.setText("Kontrol edilemedi.")
            self.lbl_update_status.setStyleSheet("font-size: 11px; color: #fbbf24;")
            return
        if rel is None:
            self.btn_check_update.setEnabled(True)
            self.lbl_update_status.setText(f"✓ Güncel (v{APP_VERSION})")
            self.lbl_update_status.setStyleSheet("font-size: 11px; color: #4ade80;")
            return

        self.lbl_update_status.setText(f"v{rel.version} indiriliyor...")
        self.lbl_update_status.setStyleSheet("font-size: 11px; color: #93c5fd;")

        def _dl_worker():
            ok, msg = download_and_install_update(rel)
            self._update_install_done.emit(ok, msg)

        threading.Thread(target=_dl_worker, daemon=True).start()

    def _on_update_install_done(self, ok: bool, msg: str):
        self.btn_check_update.setEnabled(True)
        self.lbl_update_status.setText(msg)
        self.lbl_update_status.setStyleSheet(
            "font-size: 11px; color: #4ade80;" if ok else "font-size: 11px; color: #f87171;"
        )
        if ok and is_compiled_exe():
            self.accept()
            self.update_restart_requested.emit()

    def get_updated_config(self) -> Dict[str, Any]:
        if self._current_pid != "local_whisper" and self.txt_new_key.text().strip():
            self._add_api_key()
        self._save_current_provider_fields()

        raw_dict_lines = self.txt_dictionary.toPlainText().splitlines()
        dict_entries = [ln.strip() for ln in raw_dict_lines if ln.strip()]

        cfg = copy.deepcopy(self._config)
        cfg["active_provider"] = self._current_pid
        cfg["providers"] = copy.deepcopy(self._providers)
        cfg["language"] = self.cmb_lang.currentData()
        cfg["hotkey"] = self._hotkey_value
        cfg["auto_stop_silence"] = float(self.cmb_autostop.currentData())
        cfg["mode"] = self.cmb_mode.currentData()
        cfg["input_device"] = self.cmb_mic.currentData()
        cfg["start_with_windows"] = self.chk_startup.isChecked()
        cfg["auto_update"] = self.chk_auto_update.isChecked()
        cfg["noise_reduction"] = self.chk_noise.isChecked()
        cfg["smart_cleanup"] = self.chk_smart.isChecked()
        cfg["self_correction"] = self.chk_self_corr.isChecked()
        cfg["period_only_punctuation"] = self.chk_period_only.isChecked()
        cfg["sound_effects"] = self.chk_sounds.isChecked()
        cfg["auto_hide"] = self.chk_autohide.isChecked()
        cfg["require_text_input"] = self.chk_req_input.isChecked()
        cfg["add_trailing_space"] = self.chk_space.isChecked()
        cfg["custom_dictionary"] = dict_entries
        cfg["offline_fallback"] = self.chk_offline_fallback.isChecked()
        cfg["offline_whisper_model"] = self.cmb_offline_model.currentData()
        return cfg

    def closeEvent(self, event):
        if self._capturing_hotkey and self._on_pause_hotkey:
            self._on_pause_hotkey(False)
        super().closeEvent(event)
