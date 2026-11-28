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
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

from hotkey_manager import format_hotkey_display

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080


class FloatingDictationPill(QWidget):
    """Sleek, Fluent-style floating microphone bar that NEVER steals keyboard focus."""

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

        self._margin = 12
        self._pill_w = 312
        self._pill_h = 56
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
        self._rect_mic = QRectF(m + 8, cy - 20, 40, 40)
        self._rect_close = QRectF(m + self._pill_w - 36, cy - 14, 28, 28)
        self._rect_settings = QRectF(m + self._pill_w - 68, cy - 14, 28, 28)
        self._divider_x = m + self._pill_w - 76

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(30)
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
                    tip = "Ayarlar ve API"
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

        # Layered soft ambient drop shadow
        for spread, alpha in ((10, 14), (6, 24), (3, 38)):
            sr = pill_rect.adjusted(-spread + 1, -spread + 4, spread - 1, spread + 4)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(sr, radius + spread * 0.5, radius + spread * 0.5)

        # Obsidian dark acrylic pill body
        bg_grad = QLinearGradient(pill_rect.topLeft(), pill_rect.bottomLeft())
        bg_grad.setColorAt(0.0, QColor(34, 37, 48, 248))
        bg_grad.setColorAt(0.5, QColor(23, 25, 34, 250))
        bg_grad.setColorAt(1.0, QColor(17, 19, 26, 252))
        p.setBrush(bg_grad)

        if self._state == self.STATE_LISTENING:
            pulse = 0.55 + 0.45 * math.sin(self._anim_phase * 1.4)
            border_color = QColor(255, 82, 102, int(145 + 95 * pulse))
            pen_w = 1.6
        elif self._state == self.STATE_TRANSCRIBING:
            pulse = 0.55 + 0.45 * math.sin(self._anim_phase * 1.6)
            border_color = QColor(99, 155, 255, int(135 + 95 * pulse))
            pen_w = 1.5
        elif self._state == self.STATE_SUCCESS:
            border_color = QColor(52, 211, 153, 210)
            pen_w = 1.5
        elif self._state == self.STATE_ERROR:
            border_color = QColor(251, 191, 36, 210)
            pen_w = 1.5
        else:
            border_color = QColor(255, 255, 255, 42)
            pen_w = 1.1

        p.setPen(QPen(border_color, pen_w))
        p.drawRoundedRect(pill_rect, radius, radius)

        # Subtle inner top glass highlight
        inner_rect = pill_rect.adjusted(1.5, 1.5, -1.5, -1.5)
        p.setPen(QPen(QColor(255, 255, 255, 18), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(inner_rect, radius - 1.5, radius - 1.5)

        # Left prominent Microphone button
        self._draw_mic_button(p)

        # Center state display (cleanly bounded left of divider)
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

        # Subtle vertical hairline divider before action buttons
        cy = m + self._pill_h / 2.0
        p.setPen(QPen(QColor(255, 255, 255, 24), 1.0))
        p.drawLine(int(self._divider_x), int(cy - 11), int(self._divider_x), int(cy + 11))

        # Always-visible Settings gear & Close/Cancel
        self._draw_settings_button(p)
        self._draw_close_button(p)

    def _draw_mic_glyph(self, p: QPainter, cx: float, cy: float, color: QColor):
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(cx - 3.7, cy - 8.8, 7.4, 11.6), 3.7, 3.7)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(color, 1.85, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx - 6.8, cy - 4.0, 13.6, 10.8), 190 * 16, 160 * 16)
        p.drawLine(int(cx), int(cy + 7.0), int(cx), int(cy + 9.8))
        p.drawLine(int(cx - 3.8), int(cy + 9.8), int(cx + 3.8), int(cy + 9.8))

    def _draw_mic_button(self, p: QPainter):
        r = self._rect_mic
        cx, cy = r.center().x(), r.center().y()

        if self._state == self.STATE_LISTENING:
            pulse = 0.5 + 0.5 * math.sin(self._anim_phase * 1.8)
            glow = QRadialGradient(cx, cy, 24 + 4 * pulse)
            glow.setColorAt(0.55, QColor(255, 71, 87, int(90 + 45 * pulse)))
            glow.setColorAt(1.0, QColor(255, 71, 87, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(r.adjusted(-6, -6, 6, 6))

            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            grad.setColorAt(0.0, QColor(255, 95, 112))
            grad.setColorAt(1.0, QColor(220, 38, 70))
            p.setBrush(grad)
            p.drawEllipse(r)

            self._draw_mic_glyph(p, cx, cy, QColor(255, 255, 255))
            return

        if self._state == self.STATE_TRANSCRIBING:
            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            grad.setColorAt(0.0, QColor(59, 130, 246))
            grad.setColorAt(1.0, QColor(109, 85, 245))
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawEllipse(r)

            pen = QPen(QColor(255, 255, 255, 240), 2.5, Qt.SolidLine, Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            arc_r = r.adjusted(9.5, 9.5, -9.5, -9.5)
            start_angle = int((-self._anim_phase * 180 / math.pi) * 16)
            p.drawArc(arc_r, start_angle, 225 * 16)
            return

        p.setPen(Qt.NoPen)
        if self._hover_zone == "mic":
            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            grad.setColorAt(0.0, QColor(88, 138, 255))
            grad.setColorAt(1.0, QColor(99, 102, 241))
            p.setBrush(grad)
        else:
            p.setBrush(QColor(46, 50, 64))
        p.drawEllipse(r)

        mic_color = QColor(255, 255, 255) if self._hover_zone == "mic" else QColor(232, 236, 246)
        self._draw_mic_glyph(p, cx, cy, mic_color)

    def _draw_idle_info(self, p: QPainter):
        m = self._margin
        left_x = m + 58
        cy = m + self._pill_h / 2.0
        avail_w = max(80.0, self._divider_x - left_x - 8)

        font_main = QFont("Segoe UI", 9)
        font_main.setWeight(QFont.DemiBold)
        p.setFont(font_main)
        p.setPen(QColor(240, 244, 252))
        p.drawText(QRectF(left_x, cy - 17, avail_w, 18), Qt.AlignVCenter | Qt.AlignLeft, "Dikte hazır")

        font_sub = QFont("Segoe UI", 8)
        p.setFont(font_sub)
        p.setPen(QColor(150, 160, 182))
        p.drawText(QRectF(left_x, cy + 1, avail_w, 16), Qt.AlignVCenter | Qt.AlignLeft, f"Kısayol: {self._hotkey_label}")

    def _draw_waveform(self, p: QPainter):
        m = self._margin
        cy = m + self._pill_h / 2.0
        n = len(self._levels)
        bar_w = 3.8
        gap = 4.2
        total_w = n * bar_w + (n - 1) * gap
        start_x = m + 58

        for i, lvl in enumerate(self._levels):
            idle_wave = 0.05 * math.sin(self._anim_phase * 1.3 + i * 0.55)
            h = max(4.5, min(28.0, (lvl + abs(idle_wave)) * 28.0))
            x = start_x + i * (bar_w + gap)
            y = cy - h / 2.0

            t = i / max(1, n - 1)
            r_col = int(255 * (1 - t) + 175 * t)
            g_col = int(90 * (1 - t) + 115 * t)
            b_col = int(112 * (1 - t) + 255 * t)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(r_col, g_col, b_col, 240))
            p.drawRoundedRect(QRectF(x, y, bar_w, h), 2.0, 2.0)

        elapsed = max(0, int(time.monotonic() - self._record_start_ts))
        mins, secs = divmod(elapsed, 60)
        timer_txt = f"{mins}:{secs:02d}"
        font_t = QFont("Segoe UI", 9)
        font_t.setWeight(QFont.DemiBold)
        p.setFont(font_t)
        p.setPen(QColor(222, 228, 242))
        p.drawText(
            QRectF(start_x + total_w + 10, cy - 11, 44, 22),
            Qt.AlignVCenter | Qt.AlignLeft,
            timer_txt,
        )

    def _draw_transcribing(self, p: QPainter):
        m = self._margin
        cy = m + self._pill_h / 2.0
        left_x = m + 58

        font_main = QFont("Segoe UI", 9)
        font_main.setWeight(QFont.DemiBold)
        p.setFont(font_main)
        p.setPen(QColor(186, 214, 255))
        p.drawText(
            QRectF(left_x, cy - 15, 130, 18),
            Qt.AlignVCenter | Qt.AlignLeft,
            self._status_text or "Çevriliyor...",
        )

        # Smooth animated shimmer progress bar underneath
        bar_rect = QRectF(left_x, cy + 7, max(90.0, self._divider_x - left_x - 14), 4.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 24))
        p.drawRoundedRect(bar_rect, 2.0, 2.0)

        sweep = (math.sin(self._anim_phase * 1.4) + 1.0) / 2.0
        seg_w = bar_rect.width() * 0.42
        seg_x = bar_rect.x() + sweep * (bar_rect.width() - seg_w)
        shimmer_grad = QLinearGradient(seg_x, 0, seg_x + seg_w, 0)
        shimmer_grad.setColorAt(0.0, QColor(96, 165, 250, 40))
        shimmer_grad.setColorAt(0.5, QColor(129, 178, 255, 240))
        shimmer_grad.setColorAt(1.0, QColor(167, 139, 250, 40))
        p.setBrush(shimmer_grad)
        p.drawRoundedRect(QRectF(seg_x, bar_rect.y(), seg_w, 4.0), 2.0, 2.0)

    def _draw_status_message(self, p: QPainter, text: str, color: QColor):
        m = self._margin
        cy = m + self._pill_h / 2.0
        left_x = m + 58
        avail_w = max(80.0, self._divider_x - left_x - 10)

        font_main = QFont("Segoe UI", 9)
        font_main.setWeight(QFont.DemiBold)
        p.setFont(font_main)
        p.setPen(color)
        elided = p.fontMetrics().elidedText(text, Qt.ElideRight, int(avail_w))
        p.drawText(QRectF(left_x, cy - 11, avail_w, 22), Qt.AlignVCenter | Qt.AlignLeft, elided)

    def _draw_settings_button(self, p: QPainter):
        r = self._rect_settings
        p.setPen(Qt.NoPen)
        if self._hover_zone == "settings":
            p.setBrush(QColor(255, 255, 255, 32))
            p.drawEllipse(r)
        cx, cy = r.center().x(), r.center().y()
        color = QColor(245, 248, 255) if self._hover_zone == "settings" else QColor(168, 178, 198)

        p.setPen(QPen(color, 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(cx - 3.7, cy - 3.7, 7.4, 7.4))
        for i in range(6):
            ang = i * math.pi / 3.0
            x1 = cx + math.cos(ang) * 4.5
            y1 = cy + math.sin(ang) * 4.5
            x2 = cx + math.cos(ang) * 6.7
            y2 = cy + math.sin(ang) * 6.7
            p.drawLine(int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2)))

    def _draw_close_button(self, p: QPainter):
        r = self._rect_close
        hovered = self._hover_zone == "close"
        p.setPen(Qt.NoPen)
        if hovered:
            bg = QColor(239, 68, 68, 75) if self._state == self.STATE_LISTENING else QColor(255, 255, 255, 32)
            p.setBrush(bg)
            p.drawEllipse(r)

        cx, cy = r.center().x(), r.center().y()
        color = QColor(255, 138, 148) if (hovered and self._state == self.STATE_LISTENING) else (
            QColor(245, 248, 255) if hovered else QColor(162, 172, 192)
        )
        p.setPen(QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap))
        d = 4.4
        p.drawLine(int(cx - d), int(cy - d), int(cx + d), int(cy + d))
        p.drawLine(int(cx + d), int(cy - d), int(cx - d), int(cy + d))
