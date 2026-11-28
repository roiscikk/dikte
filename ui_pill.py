import ctypes
import math
import time
from typing import List, Optional

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import QApplication, QWidget

from hotkey_manager import format_hotkey_display

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080


class FloatingDictationPill(QWidget):
    """Minimal native-Windows-11-style floating microphone bar that never steals focus."""

    mic_clicked = Signal()
    cancel_clicked = Signal()
    settings_clicked = Signal()
    hide_clicked = Signal()
    position_changed = Signal(int, int)

    STATE_IDLE = "idle"
    STATE_LISTENING = "listening"
    STATE_TRANSCRIBING = "transcribing"
    STATE_SUCCESS = "success"
    STATE_ERROR = "error"

    def __init__(self, hotkey: str = "altgr", smart_cleanup: bool = True, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)

        self._margin = 10
        self._pill_w = 296
        self._pill_h = 50
        self.setFixedSize(self._pill_w + self._margin * 2, self._pill_h + self._margin * 2)

        self._state = self.STATE_IDLE
        self._hotkey_label = format_hotkey_display(hotkey)
        self._status_text = ""
        self._levels: List[float] = [0.06] * 14
        self._record_start_ts: float = 0.0
        self._anim_phase: float = 0.0
        self._hover_zone: Optional[str] = None

        self._dragging = False
        self._drag_offset = QPoint()

        m = self._margin
        cy = m + self._pill_h / 2.0
        self._rect_mic = QRectF(m + 7, cy - 18, 36, 36)
        self._rect_close = QRectF(m + self._pill_w - 34, cy - 13, 26, 26)
        self._rect_settings = QRectF(m + self._pill_w - 64, cy - 13, 26, 26)
        self._divider_x = m + self._pill_w - 72

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._status_reset_timer = QTimer(self)
        self._status_reset_timer.setSingleShot(True)
        self._status_reset_timer.timeout.connect(self._reset_to_idle)

        self._noactivate_applied = False

    def showEvent(self, event):
        super().showEvent(event)
        if not self._noactivate_applied:
            self._apply_win32_noactivate()
            self._noactivate_applied = True

    def _apply_win32_noactivate(self):
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                ex_style | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW,
            )
        except Exception:
            pass

    def place_default_bottom_center(self):
        screen = QApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + geo.height() - self.height() - 28
        self.move(x, y)

    def place_at(self, x: Optional[int], y: Optional[int]):
        if x is None or y is None:
            self.place_default_bottom_center()
            return
        valid = False
        for scr in QApplication.screens():
            g = scr.availableGeometry()
            if g.contains(x + self.width() // 2, y + self.height() // 2):
                valid = True
                break
        if valid:
            self.move(int(x), int(y))
        else:
            self.place_default_bottom_center()

    def set_hotkey_text(self, hotkey: str):
        self._hotkey_label = format_hotkey_display(hotkey)
        self.update()

    def set_smart_cleanup(self, enabled: bool):
        pass

    def set_levels(self, levels: List[float]):
        self._levels = levels
        if self._state == self.STATE_LISTENING:
            self.update()

    def set_state(self, state: str, message: str = "", auto_reset_ms: int = 0):
        self._status_reset_timer.stop()
        self._state = state
        self._status_text = message

        if state == self.STATE_LISTENING:
            self._record_start_ts = time.monotonic()
            self._levels = [0.08] * 14
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        elif state == self.STATE_TRANSCRIBING:
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._anim_timer.stop()

        if auto_reset_ms > 0:
            self._status_reset_timer.start(auto_reset_ms)

        self.update()

    def _reset_to_idle(self):
        if self._state in (self.STATE_SUCCESS, self.STATE_ERROR):
            self._state = self.STATE_IDLE
            self._status_text = ""
            self.update()

    def _on_anim_tick(self):
        self._anim_phase = (self._anim_phase + 0.16) % (2.0 * math.pi)
        self.update()

    def _zone_at(self, pos) -> Optional[str]:
        if self._rect_mic.contains(pos):
            return "mic"
        if self._rect_close.contains(pos):
            return "close"
        if self._rect_settings.contains(pos):
            return "settings"
        return None

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._dragging:
            new_pos = event.globalPosition().toPoint() - self._drag_offset
            self.move(new_pos)
            return

        zone = self._zone_at(pos)
        if zone != self._hover_zone:
            self._hover_zone = zone
            if zone is not None:
                self.setCursor(QCursor(Qt.PointingHandCursor))
                if zone == "mic":
                    tip = "Bitir ve yazdır" if self._state == self.STATE_LISTENING else f"Dikteyi başlat ({self._hotkey_label})"
                elif zone == "settings":
                    tip = "Ayarlar"
                elif zone == "close":
                    tip = "İptal et (Esc)" if self._state == self.STATE_LISTENING else "Gizle"
                else:
                    tip = ""
                self.setToolTip(tip)
            else:
                self.setCursor(QCursor(Qt.OpenHandCursor))
                self.setToolTip("Taşımak için sürükleyin")
            self.update()

    def leaveEvent(self, event):
        self._hover_zone = None
        self.setCursor(QCursor(Qt.ArrowCursor))
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.position()
            zone = self._zone_at(pos)
            if zone is not None:
                if zone == "mic":
                    self.mic_clicked.emit()
                elif zone == "settings":
                    self.settings_clicked.emit()
                elif zone == "close":
                    if self._state == self.STATE_LISTENING:
                        self.cancel_clicked.emit()
                    else:
                        self.hide_clicked.emit()
                return

            self._dragging = True
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(QCursor(Qt.ClosedHandCursor))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(QCursor(Qt.OpenHandCursor))
            self.position_changed.emit(self.x(), self.y())

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)

        m = self._margin
        pill_rect = QRectF(m, m, self._pill_w, self._pill_h)
        radius = 14.0  # Clean Windows 11 Fluent rounded bar (not overly bubbly)

        # Subtle crisp drop shadow
        for spread, alpha in ((6, 18), (3, 30)):
            sr = pill_rect.adjusted(-spread + 1, -spread + 3, spread - 1, spread + 3)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(sr, radius + 2, radius + 2)

        # Native Windows 11 dark neutral surface
        p.setBrush(QColor(31, 31, 31, 246))
        if self._state == self.STATE_LISTENING:
            border_color = QColor(229, 72, 77, 175)
        elif self._state == self.STATE_SUCCESS:
            border_color = QColor(62, 180, 115, 170)
        elif self._state == self.STATE_ERROR:
            border_color = QColor(218, 165, 52, 170)
        else:
            border_color = QColor(62, 62, 62, 230)

        p.setPen(QPen(border_color, 1.1))
        p.drawRoundedRect(pill_rect, radius, radius)

        # Left microphone button
        self._draw_mic_button(p)

        # Center area
        if self._state == self.STATE_LISTENING:
            self._draw_waveform(p)
        elif self._state == self.STATE_TRANSCRIBING:
            self._draw_transcribing(p)
        elif self._state == self.STATE_SUCCESS:
            self._draw_status_message(p, self._status_text or "Yazıldı", QColor(120, 215, 160))
        elif self._state == self.STATE_ERROR:
            self._draw_status_message(p, self._status_text or "Ses algılanmadı", QColor(235, 195, 95))
        else:
            self._draw_idle_info(p)

        # Divider before Settings & Close
        cy = m + self._pill_h / 2.0
        p.setPen(QPen(QColor(58, 58, 58), 1.0))
        p.drawLine(int(self._divider_x), int(cy - 10), int(self._divider_x), int(cy + 10))

        self._draw_settings_button(p)
        self._draw_close_button(p)

    def _draw_mic_glyph(self, p: QPainter, cx: float, cy: float, color: QColor):
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(cx - 3.4, cy - 8.2, 6.8, 10.8), 3.4, 3.4)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx - 6.2, cy - 3.6, 12.4, 10.0), 190 * 16, 160 * 16)
        p.drawLine(int(cx), int(cy + 6.5), int(cx), int(cy + 9.2))
        p.drawLine(int(cx - 3.4), int(cy + 9.2), int(cx + 3.4), int(cy + 9.2))

    def _draw_mic_button(self, p: QPainter):
        r = self._rect_mic
        cx, cy = r.center().x(), r.center().y()
        p.setPen(Qt.NoPen)

        if self._state == self.STATE_LISTENING:
            p.setBrush(QColor(220, 56, 62))
            p.drawRoundedRect(r, 10, 10)
            self._draw_mic_glyph(p, cx, cy, QColor(255, 255, 255))
            return

        if self._state == self.STATE_TRANSCRIBING:
            p.setBrush(QColor(46, 46, 46))
            p.drawRoundedRect(r, 10, 10)
            pen = QPen(QColor(225, 225, 225), 2.1, Qt.SolidLine, Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            arc_r = r.adjusted(9, 9, -9, -9)
            start_angle = int((-self._anim_phase * 180 / math.pi) * 16)
            p.drawArc(arc_r, start_angle, 210 * 16)
            return

        p.setBrush(QColor(56, 56, 56) if self._hover_zone == "mic" else QColor(42, 42, 42))
        p.drawRoundedRect(r, 10, 10)
        self._draw_mic_glyph(p, cx, cy, QColor(240, 240, 240))

    def _draw_idle_info(self, p: QPainter):
        m = self._margin
        left_x = m + 54
        cy = m + self._pill_h / 2.0
        avail_w = max(80.0, self._divider_x - left_x - 8)

        font_main = QFont("Segoe UI", 9)
        font_main.setWeight(QFont.DemiBold)
        p.setFont(font_main)
        p.setPen(QColor(238, 238, 238))
        p.drawText(QRectF(left_x, cy - 15, avail_w, 16), Qt.AlignVCenter | Qt.AlignLeft, "Dikte hazır")

        font_sub = QFont("Segoe UI", 8)
        p.setFont(font_sub)
        p.setPen(QColor(150, 150, 150))
        p.drawText(QRectF(left_x, cy + 1, avail_w, 15), Qt.AlignVCenter | Qt.AlignLeft, self._hotkey_label)

    def _draw_waveform(self, p: QPainter):
        m = self._margin
        cy = m + self._pill_h / 2.0
        n = len(self._levels)
        bar_w = 3.2
        gap = 4.2
        total_w = n * bar_w + (n - 1) * gap
        start_x = m + 54

        p.setPen(Qt.NoPen)
        for i, lvl in enumerate(self._levels):
            idle_wave = 0.04 * math.sin(self._anim_phase * 1.3 + i * 0.55)
            h = max(4.0, min(24.0, (lvl + abs(idle_wave)) * 24.0))
            x = start_x + i * (bar_w + gap)
            y = cy - h / 2.0
            # Clean neutral white/silver bars
            alpha = int(165 + 85 * min(1.0, lvl))
            p.setBrush(QColor(235, 235, 235, alpha))
            p.drawRoundedRect(QRectF(x, y, bar_w, h), 1.6, 1.6)

        elapsed = max(0, int(time.monotonic() - self._record_start_ts))
        mins, secs = divmod(elapsed, 60)
        font_t = QFont("Segoe UI", 9)
        font_t.setWeight(QFont.Medium)
        p.setFont(font_t)
        p.setPen(QColor(185, 185, 185))
        p.drawText(
            QRectF(start_x + total_w + 10, cy - 10, 42, 20),
            Qt.AlignVCenter | Qt.AlignLeft,
            f"{mins}:{secs:02d}",
        )

    def _draw_transcribing(self, p: QPainter):
        m = self._margin
        cy = m + self._pill_h / 2.0
        left_x = m + 54

        font_main = QFont("Segoe UI", 9)
        font_main.setWeight(QFont.Medium)
        p.setFont(font_main)
        p.setPen(QColor(215, 215, 215))
        p.drawText(
            QRectF(left_x, cy - 14, 130, 17),
            Qt.AlignVCenter | Qt.AlignLeft,
            self._status_text or "Çevriliyor...",
        )

        # Clean minimal neutral progress bar
        bar_rect = QRectF(left_x, cy + 7, max(85.0, self._divider_x - left_x - 14), 3.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(60, 60, 60))
        p.drawRoundedRect(bar_rect, 1.5, 1.5)

        sweep = (math.sin(self._anim_phase * 1.4) + 1.0) / 2.0
        seg_w = bar_rect.width() * 0.35
        seg_x = bar_rect.x() + sweep * (bar_rect.width() - seg_w)
        p.setBrush(QColor(215, 215, 215))
        p.drawRoundedRect(QRectF(seg_x, bar_rect.y(), seg_w, 3.0), 1.5, 1.5)

    def _draw_status_message(self, p: QPainter, text: str, color: QColor):
        m = self._margin
        cy = m + self._pill_h / 2.0
        left_x = m + 54
        avail_w = max(80.0, self._divider_x - left_x - 10)

        font_main = QFont("Segoe UI", 9)
        font_main.setWeight(QFont.Medium)
        p.setFont(font_main)
        p.setPen(color)
        elided = p.fontMetrics().elidedText(text, Qt.ElideRight, int(avail_w))
        p.drawText(QRectF(left_x, cy - 10, avail_w, 20), Qt.AlignVCenter | Qt.AlignLeft, elided)

    def _draw_settings_button(self, p: QPainter):
        r = self._rect_settings
        p.setPen(Qt.NoPen)
        if self._hover_zone == "settings":
            p.setBrush(QColor(58, 58, 58))
            p.drawRoundedRect(r, 7, 7)
        cx, cy = r.center().x(), r.center().y()
        color = QColor(240, 240, 240) if self._hover_zone == "settings" else QColor(160, 160, 160)

        p.setPen(QPen(color, 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(cx - 3.5, cy - 3.5, 7.0, 7.0))
        for i in range(6):
            ang = i * math.pi / 3.0
            x1 = cx + math.cos(ang) * 4.3
            y1 = cy + math.sin(ang) * 4.3
            x2 = cx + math.cos(ang) * 6.3
            y2 = cy + math.sin(ang) * 6.3
            p.drawLine(int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2)))

    def _draw_close_button(self, p: QPainter):
        r = self._rect_close
        hovered = self._hover_zone == "close"
        p.setPen(Qt.NoPen)
        if hovered:
            p.setBrush(QColor(180, 50, 55, 160) if self._state == self.STATE_LISTENING else QColor(58, 58, 58))
            p.drawRoundedRect(r, 7, 7)

        cx, cy = r.center().x(), r.center().y()
        color = QColor(245, 245, 245) if hovered else QColor(155, 155, 155)
        p.setPen(QPen(color, 1.5, Qt.SolidLine, Qt.RoundCap))
        d = 4.0
        p.drawLine(int(cx - d), int(cy - d), int(cx + d), int(cy + d))
        p.drawLine(int(cx + d), int(cy - d), int(cx - d), int(cy + d))
