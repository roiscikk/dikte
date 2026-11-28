import ctypes
import math
import time
from typing import List, Optional

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QLinearGradient,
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
    """Minimal, crisp Windows-style floating microphone bar that NEVER steals focus."""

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
        self._pill_w = 268
        self._pill_h = 52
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
        self._rect_mic = QRectF(m + 7, cy - 19, 38, 38)
        self._rect_close = QRectF(m + self._pill_w - 33, cy - 13, 26, 26)
        self._rect_settings = QRectF(m + self._pill_w - 62, cy - 13, 26, 26)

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
        pass  # Managed cleanly from Settings / System Tray (keeps pill ultra-clean!)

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
        if self._state not in (self.STATE_LISTENING, self.STATE_TRANSCRIBING):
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
                    tip = "Ayarlar ve Geçmiş"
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
        radius = self._pill_h / 2.0

        # Ambient shadow
        for spread, alpha in ((8, 18), (5, 28), (2, 42)):
            sr = pill_rect.adjusted(-spread + 1, -spread + 3, spread - 1, spread + 3)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(sr, radius + spread * 0.5, radius + spread * 0.5)

        # Dark acrylic pill body
        bg_grad = QLinearGradient(pill_rect.topLeft(), pill_rect.bottomLeft())
        bg_grad.setColorAt(0.0, QColor(30, 32, 40, 245))
        bg_grad.setColorAt(1.0, QColor(18, 20, 26, 248))
        p.setBrush(bg_grad)

        if self._state == self.STATE_LISTENING:
            pulse = 0.55 + 0.45 * math.sin(self._anim_phase * 1.4)
            border_color = QColor(255, 78, 98, int(135 + 95 * pulse))
            pen_w = 1.6
        elif self._state == self.STATE_TRANSCRIBING:
            pulse = 0.55 + 0.45 * math.sin(self._anim_phase * 1.6)
            border_color = QColor(96, 165, 250, int(125 + 95 * pulse))
            pen_w = 1.5
        elif self._state == self.STATE_SUCCESS:
            border_color = QColor(52, 211, 153, 200)
            pen_w = 1.4
        elif self._state == self.STATE_ERROR:
            border_color = QColor(251, 191, 36, 200)
            pen_w = 1.4
        else:
            border_color = QColor(255, 255, 255, 36)
            pen_w = 1.1

        p.setPen(QPen(border_color, pen_w))
        p.drawRoundedRect(pill_rect, radius, radius)

        # Left prominent Microphone button (always clearly a microphone!)
        self._draw_mic_button(p)

        # Center area
        if self._state == self.STATE_LISTENING:
            self._draw_waveform(p)
        elif self._state == self.STATE_TRANSCRIBING:
            self._draw_transcribing(p)
        elif self._state == self.STATE_SUCCESS:
            self._draw_status_message(p, self._status_text or "Yazıldı", QColor(74, 222, 128))
        elif self._state == self.STATE_ERROR:
            self._draw_status_message(p, self._status_text or "Ses algılanmadı", QColor(251, 191, 36))
        else:
            self._draw_idle_info(p)

        # Right minimal controls (NO AI sparkle icon!)
        if self._state not in (self.STATE_LISTENING, self.STATE_TRANSCRIBING):
            self._draw_settings_button(p)
        self._draw_close_button(p)

    def _draw_mic_glyph(self, p: QPainter, cx: float, cy: float, color: QColor):
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        # Mic capsule
        p.drawRoundedRect(QRectF(cx - 3.6, cy - 8.6, 7.2, 11.4), 3.6, 3.6)
        # Cradle U-arc
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx - 6.6, cy - 4.0, 13.2, 10.6), 190 * 16, 160 * 16)
        # Stand stem + base
        p.drawLine(int(cx), int(cy + 6.8), int(cx), int(cy + 9.6))
        p.drawLine(int(cx - 3.6), int(cy + 9.6), int(cx + 3.6), int(cy + 9.6))

    def _draw_mic_button(self, p: QPainter):
        r = self._rect_mic
        cx, cy = r.center().x(), r.center().y()

        if self._state == self.STATE_LISTENING:
            pulse = 0.5 + 0.5 * math.sin(self._anim_phase * 1.8)
            glow_r = r.adjusted(-3 - 2 * pulse, -3 - 2 * pulse, 3 + 2 * pulse, 3 + 2 * pulse)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 71, 87, int(48 + 38 * pulse)))
            p.drawEllipse(glow_r)

            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            grad.setColorAt(0.0, QColor(255, 92, 108))
            grad.setColorAt(1.0, QColor(225, 45, 72))
            p.setBrush(grad)
            p.drawEllipse(r)

            # Crisp white Microphone icon inside the red pulsing button!
            self._draw_mic_glyph(p, cx, cy, QColor(255, 255, 255))
            return

        if self._state == self.STATE_TRANSCRIBING:
            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            grad.setColorAt(0.0, QColor(59, 130, 246))
            grad.setColorAt(1.0, QColor(99, 102, 241))
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawEllipse(r)

            pen = QPen(QColor(255, 255, 255, 235), 2.4, Qt.SolidLine, Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            arc_r = r.adjusted(9, 9, -9, -9)
            start_angle = int((-self._anim_phase * 180 / math.pi) * 16)
            p.drawArc(arc_r, start_angle, 220 * 16)
            return

        p.setPen(Qt.NoPen)
        if self._hover_zone == "mic":
            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            grad.setColorAt(0.0, QColor(79, 140, 255))
            grad.setColorAt(1.0, QColor(99, 102, 241))
            p.setBrush(grad)
        else:
            p.setBrush(QColor(48, 52, 66))
        p.drawEllipse(r)

        mic_color = QColor(255, 255, 255) if self._hover_zone == "mic" else QColor(232, 236, 246)
        self._draw_mic_glyph(p, cx, cy, mic_color)

    def _draw_idle_info(self, p: QPainter):
        m = self._margin
        left_x = m + 54
        cy = m + self._pill_h / 2.0

        font_main = QFont("Segoe UI", 9)
        font_main.setWeight(QFont.DemiBold)
        p.setFont(font_main)
        p.setPen(QColor(236, 240, 248))
        p.drawText(QRectF(left_x, cy - 16, 138, 17), Qt.AlignVCenter | Qt.AlignLeft, "Dikte hazır")

        font_sub = QFont("Segoe UI", 8)
        p.setFont(font_sub)
        p.setPen(QColor(148, 158, 178))
        p.drawText(QRectF(left_x, cy + 1, 138, 16), Qt.AlignVCenter | Qt.AlignLeft, self._hotkey_label)

    def _draw_waveform(self, p: QPainter):
        m = self._margin
        cy = m + self._pill_h / 2.0
        n = len(self._levels)
        bar_w = 3.8
        gap = 4.0
        total_w = n * bar_w + (n - 1) * gap
        start_x = m + 56

        for i, lvl in enumerate(self._levels):
            idle_wave = 0.05 * math.sin(self._anim_phase * 1.3 + i * 0.55)
            h = max(4.0, min(26.0, (lvl + abs(idle_wave)) * 26.0))
            x = start_x + i * (bar_w + gap)
            y = cy - h / 2.0

            t = i / max(1, n - 1)
            r_col = int(255 * (1 - t) + 210 * t)
            g_col = int(88 * (1 - t) + 110 * t)
            b_col = int(106 * (1 - t) + 255 * t)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(r_col, g_col, b_col, 235))
            p.drawRoundedRect(QRectF(x, y, bar_w, h), 1.9, 1.9)

        elapsed = max(0, int(time.monotonic() - self._record_start_ts))
        mins, secs = divmod(elapsed, 60)
        timer_txt = f"{mins}:{secs:02d}"
        font_t = QFont("Segoe UI", 9)
        font_t.setWeight(QFont.Medium)
        p.setFont(font_t)
        p.setPen(QColor(215, 222, 236))
        p.drawText(
            QRectF(start_x + total_w + 10, cy - 11, 46, 22),
            Qt.AlignVCenter | Qt.AlignLeft,
            timer_txt,
        )

    def _draw_transcribing(self, p: QPainter):
        m = self._margin
        cy = m + self._pill_h / 2.0
        left_x = m + 56

        font_main = QFont("Segoe UI", 9)
        font_main.setWeight(QFont.DemiBold)
        p.setFont(font_main)
        p.setPen(QColor(186, 214, 255))
        p.drawText(
            QRectF(left_x, cy - 11, 130, 22),
            Qt.AlignVCenter | Qt.AlignLeft,
            self._status_text or "Çevriliyor...",
        )

        for i in range(3):
            phase = self._anim_phase * 1.5 - i * 0.7
            scale = 0.55 + 0.45 * math.sin(phase)
            r_dot = 2.0 + 1.3 * scale
            dx = left_x + 114 + i * 10
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(129, 178, 255, int(110 + 145 * scale)))
            p.drawEllipse(QRectF(dx - r_dot, cy - r_dot, r_dot * 2, r_dot * 2))

    def _draw_status_message(self, p: QPainter, text: str, color: QColor):
        m = self._margin
        cy = m + self._pill_h / 2.0
        left_x = m + 54

        font_main = QFont("Segoe UI", 9)
        font_main.setWeight(QFont.DemiBold)
        p.setFont(font_main)
        p.setPen(color)
        elided = p.fontMetrics().elidedText(text, Qt.ElideRight, 145)
        p.drawText(QRectF(left_x, cy - 11, 148, 22), Qt.AlignVCenter | Qt.AlignLeft, elided)

    def _draw_settings_button(self, p: QPainter):
        r = self._rect_settings
        p.setPen(Qt.NoPen)
        if self._hover_zone == "settings":
            p.setBrush(QColor(255, 255, 255, 28))
            p.drawEllipse(r)
        cx, cy = r.center().x(), r.center().y()
        color = QColor(235, 240, 250) if self._hover_zone == "settings" else QColor(156, 165, 184)

        p.setPen(QPen(color, 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(cx - 3.6, cy - 3.6, 7.2, 7.2))
        for i in range(6):
            ang = i * math.pi / 3.0
            x1 = cx + math.cos(ang) * 4.4
            y1 = cy + math.sin(ang) * 4.4
            x2 = cx + math.cos(ang) * 6.4
            y2 = cy + math.sin(ang) * 6.4
            p.drawLine(int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2)))

    def _draw_close_button(self, p: QPainter):
        r = self._rect_close
        hovered = self._hover_zone == "close"
        p.setPen(Qt.NoPen)
        if hovered:
            bg = QColor(239, 68, 68, 65) if self._state == self.STATE_LISTENING else QColor(255, 255, 255, 28)
            p.setBrush(bg)
            p.drawEllipse(r)

        cx, cy = r.center().x(), r.center().y()
        color = QColor(255, 130, 140) if (hovered and self._state == self.STATE_LISTENING) else (
            QColor(240, 244, 252) if hovered else QColor(150, 158, 176)
        )
        p.setPen(QPen(color, 1.6, Qt.SolidLine, Qt.RoundCap))
        d = 4.2
        p.drawLine(int(cx - d), int(cy - d), int(cx + d), int(cy + d))
        p.drawLine(int(cx + d), int(cy - d), int(cx - d), int(cy + d))
