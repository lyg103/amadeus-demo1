"""Custom-painted terminal-style speech bubble for the desktop pet."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import QGraphicsOpacityEffect, QTextBrowser, QWidget


class BubbleTextBrowser(QTextBrowser):
    """Text browser whose blinking cursor is painted, never stored as format."""

    cursor_visible = True

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self.cursor_visible:
            return
        plain = self.toPlainText()
        if not plain.endswith("▌"):
            return
        cursor = QTextCursor(self.document())
        cursor.setPosition(len(plain) - 1)
        rect = self.cursorRect(cursor)
        metrics = QFontMetricsF(cursor.charFormat().font())
        width = max(4.0, metrics.horizontalAdvance("▌"))
        height = max(float(rect.height()), metrics.height())
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.fillRect(QRectF(rect.left(), rect.top(), width, height), QColor(232, 122, 36, 255))


class SpeechBubble(QWidget):
    """Dark terminal card with a breathing status LED and custom 45° leader.

    The chamfered terminal frame, header, orange border, tie-red accent and
    leader follow the supplied Gemini reference.  Everything is painted with
    antialiased QPainter rather than QSS borders, so there are no corner
    seams.  A small QTextBrowser supplies wrapped text and scrolling.
    """

    HEADER_H = 28
    SIDE = 12
    BOTTOM_PAD = 7
    POINTER_EXT = 26

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.body_height = 76
        self._base_text = ""
        self._cursor_on = True
        self._cursor_phase = time.monotonic()
        self._anim: QParallelAnimationGroup | None = None
        self._body_render = True
        self._html_mode = False
        self._cursor_enabled = True

        self.text_browser = BubbleTextBrowser(self)
        self.text_browser.setObjectName("BubbleText")
        self.text_browser.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.text_browser.setReadOnly(True)
        self.text_browser.setOpenExternalLinks(False)
        self.text_browser.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.text_browser.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.text_browser.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.text_browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.text_browser.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.text_browser.document().setDocumentMargin(0)
        self.text_browser.document().setDefaultStyleSheet(
            """
            p { margin-top: 0px; margin-bottom: 5px; }
            h1, h2, h3, h4 { color: #F7C686; margin-top: 5px; margin-bottom: 3px; }
            ul { margin-top: 0px; margin-bottom: 0px; margin-left: 14px; }
            li { margin-bottom: 4px; }
            """
        )
        self.text_browser.setStyleSheet(
            """
            QTextBrowser#BubbleText {
                background: transparent;
                border: none;
                padding: 0px;
                color: #F7C686;
                font-size: 14px;
            }
            QTextBrowser#BubbleText QScrollBar:vertical {
                background: transparent;
                width: 6px;
                margin: 1px 0px 1px 0px;
            }
            QTextBrowser#BubbleText QScrollBar::handle:vertical {
                background: rgba(232, 122, 36, 165);
                border-radius: 3px;
                min-height: 18px;
            }
            QTextBrowser#BubbleText QScrollBar::add-line:vertical,
            QTextBrowser#BubbleText QScrollBar::sub-line:vertical { height: 0px; }
            """
        )

        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(1.0)
        self.setGraphicsEffect(self._opacity)

        self._blink_timer = QTimer(self)
        self._blink_timer.setInterval(50)
        self._blink_timer.timeout.connect(self._blink_tick)

    # ---------- content / scrolling ----------

    def set_base_text(self, text: str, *, reset_blink: bool = False) -> None:
        self._base_text = text
        self._html_mode = False
        self._cursor_enabled = True
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.text_browser.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.text_browser.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.text_browser.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.text_browser.setPlainText(text + "▌")
        if reset_blink:
            self._cursor_on = True
            self._cursor_phase = time.monotonic()
        # setPlainText() inherits the current cursor char format.  Reset the
        # whole body to opaque warm amber after every update, then make the final
        # placeholder glyph transparent.  The blinking block is painted as a
        # separate overlay by BubbleTextBrowser, so blinking never touches
        # document formatting and can never dim the body text.
        body_cursor = QTextCursor(self.text_browser.document())
        body_cursor.select(QTextCursor.SelectionType.Document)
        body_format = QTextCharFormat()
        body_format.setForeground(QColor("#F7C686"))
        body_cursor.mergeCharFormat(body_format)
        self._sync_cursor_overlay()
        cursor = self.text_browser.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.text_browser.setTextCursor(cursor)
        self.text_browser.ensureCursorVisible()

    def set_html_content(self, html_text: str, plain_text: str = "") -> None:
        """Display rich text built by trusted app code (never raw model HTML)."""
        self._base_text = plain_text or html_text
        self._html_mode = True
        self._cursor_enabled = False
        self.text_browser.cursor_visible = False
        # HTML document cards are meant to be read while listening: allow
        # text selection and wheel scrolling inside the bubble.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.text_browser.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.text_browser.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.text_browser.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.text_browser.setHtml(html_text)
        self.text_browser.verticalScrollBar().setValue(0)
        self.text_browser.moveCursor(QTextCursor.MoveOperation.Start)

    def _sync_cursor_overlay(self) -> None:
        doc = self.text_browser.document()
        plain = self.text_browser.toPlainText()
        if not plain:
            return
        cursor = QTextCursor(doc)
        cursor.setPosition(max(0, len(plain) - 1))
        cursor.setPosition(len(plain), QTextCursor.MoveMode.KeepAnchor)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(232, 122, 36, 0))
        cursor.mergeCharFormat(fmt)
        self.text_browser.cursor_visible = self._cursor_on
        self.text_browser.viewport().update()

    def _blink_tick(self) -> None:
        if not self._cursor_enabled:
            return
        phase = (time.monotonic() - self._cursor_phase) % 0.9
        on = phase < 0.45
        if on != self._cursor_on:
            self._cursor_on = on
            self.text_browser.cursor_visible = on
            self.text_browser.viewport().update()
        self.update()

    def fit_to_content(self, max_body_height: int) -> None:
        """Fit the card to its text and keep overflow scrollable."""
        width = max(100, self.width() - 2 * self.SIDE)
        self.text_browser.setGeometry(self.SIDE, self.HEADER_H, width, 20)
        doc_width = max(80, self.text_browser.viewport().width())
        self.text_browser.document().setTextWidth(doc_width)
        content_h = math.ceil(self.text_browser.document().size().height())
        target = self.HEADER_H + content_h + self.BOTTOM_PAD
        self.body_height = int(max(self.HEADER_H + 24 + self.BOTTOM_PAD, min(max_body_height, target)))
        self.setFixedHeight(self.body_height + self.POINTER_EXT)
        text_h = max(12, self.body_height - self.HEADER_H - self.BOTTOM_PAD)
        self.text_browser.setGeometry(self.SIDE, self.HEADER_H, width, text_h)
        if self._cursor_enabled:
            self.text_browser.moveCursor(QTextCursor.MoveOperation.End)
            self.text_browser.ensureCursorVisible()
        self.update()

    def animate_in(self, final_pos: QPoint, distance: int = 6, duration_ms: int = 150) -> None:
        if self._anim is not None:
            self._anim.stop()
        self._opacity.setOpacity(0.0)
        self.move(final_pos.x(), final_pos.y() + distance)
        pos_anim = QPropertyAnimation(self, b"pos", self)
        pos_anim.setDuration(duration_ms)
        pos_anim.setStartValue(QPoint(final_pos.x(), final_pos.y() + distance))
        pos_anim.setEndValue(final_pos)
        pos_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        fade_anim = QPropertyAnimation(self._opacity, b"opacity", self)
        fade_anim.setDuration(duration_ms)
        fade_anim.setStartValue(0.0)
        fade_anim.setEndValue(1.0)
        fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        group = QParallelAnimationGroup(self)
        group.addAnimation(pos_anim)
        group.addAnimation(fade_anim)
        self._anim = group
        group.start()

    def showEvent(self, event) -> None:  # noqa: N802
        self._blink_timer.start()
        self._cursor_phase = time.monotonic()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._blink_timer.stop()
        if self._anim is not None:
            self._anim.stop()
        super().hideEvent(event)

    # ---------- painting ----------

    @staticmethod
    def _chamfer_path(x: float, y: float, w: float, h: float, cut: float) -> QPainterPath:
        """Top-right and bottom-left chamfered terminal card."""
        path = QPainterPath()
        path.moveTo(x, y)
        path.lineTo(x + w - cut, y)
        path.lineTo(x + w, y + cut)
        path.lineTo(x + w, y + h)
        path.lineTo(x + cut, y + h)
        path.lineTo(x, y + h - cut)
        path.closeSubpath()
        return path

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w = float(self.width())
        h = float(self.body_height)
        cut = 11.0
        body = self._chamfer_path(1.5, 1.5, w - 3.0, h - 3.0, cut)

        # Soft nixie halo, then the 93%-opaque charcoal terminal surface.
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(232, 122, 36, 50), 4.0))
        p.drawPath(body)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(18, 17, 16, 238))
        p.drawPath(body)

        # Left tie-red accent bar (from the Gemini reference).
        p.setBrush(QColor("#c83232"))
        p.drawRect(QRectF(1.5, 1.5, 3.0, (h - 3.0) - cut))

        # 1px nixie-orange chamfer border, drawn last for clean joins.
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(232, 122, 36, 195), 1.0))
        p.drawPath(body)

        # Micro status rail: breathing LED + monospaced label + hairline.
        breath = 0.5 + 0.5 * math.sin(time.monotonic() * 2.0 * math.pi / 2.2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(232, 122, 36, int(10 + 46 * breath)))
        p.drawEllipse(QPointF(14.0, 15.0), 6.0, 6.0)
        p.setBrush(QColor(232, 122, 36, int(102 + 153 * breath)))
        dot_radius = 3.0 * (0.85 + 0.15 * breath)
        p.drawEllipse(QPointF(14.0, 15.0), dot_radius, dot_radius)
        font = QFont("Consolas")
        font.setPixelSize(10)
        font.setWeight(QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        p.setFont(font)
        p.setPen(QColor(232, 122, 36, 230))
        p.drawText(QRectF(24.0, 4.0, w - 36.0, 21.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "AMADEUS // MAKISE KURISU")
        p.setPen(QPen(QColor(232, 122, 36, 56), 1.0))
        p.drawLine(QPointF(13.0, self.HEADER_H - 0.5), QPointF(w - 13.0, self.HEADER_H - 0.5))

        # Leader from the Gemini reference: 45° diagonal down-left, a short
        # vertical leg, then a solid dot (plus a soft halo) near the head top.
        leader_left = w * 0.52
        start = QPointF(leader_left + 20.0, h - 1.5)
        elbow = QPointF(leader_left + 6.0, start.y() + 14.0)
        knee = QPointF(elbow.x(), elbow.y() + 7.0)
        dot = QPointF(knee.x(), knee.y() + 1.0)
        p.setPen(QPen(QColor(232, 122, 36, 204), 1.3, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(start, elbow)
        p.drawLine(elbow, knee)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(232, 122, 36, 71))
        p.drawEllipse(dot, 5.0, 5.0)
        p.setBrush(QColor(232, 122, 36, 255))
        p.drawEllipse(dot, 2.4, 2.4)
        p.end()
