"""Floating flyout overlay controller for collapsed RibbonToolbar tabs."""
from __future__ import annotations

import os
from typing import Any

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLayoutItem,
    QScrollArea,
    QWidget,
)

from src.ui.theme_tokens import get_theme_tokens

_FLYOUT_HEIGHT = 92
_FADE_DURATION_MS = 110


class RibbonFlyoutController(QObject):
    """Manages a floating child overlay that displays a collapsed ribbon tab on single-click."""

    def __init__(self, ribbon: Any) -> None:
        super().__init__(ribbon)
        self._ribbon = ribbon
        self._overlay: QFrame | None = None
        self._inner: QWidget | None = None
        self._overlay_layout: QHBoxLayout | None = None
        self._active_index: int | None = None
        self._borrowed_page: QWidget | None = None
        self._borrowed_items: list[tuple[str, Any]] = []
        self._fade_anim: QPropertyAnimation | None = None
        self._app_filter_installed = False
        self._win_watched: QWidget | None = None
        self._dismiss_pending = False
        self._connect_command_signals()

    @property
    def is_open(self) -> bool:
        return (
            self._overlay is not None
            and self._overlay.isVisible()
            and self._active_index is not None
        )

    def _connect_command_signals(self) -> None:
        sig_names = (
            "action_triggered",
            "arrange_changed",
            "group_by_selected",
            "sort_by_selected",
            "layout_mode_changed",
            "date_filter_selected",
            "rating_filter_selected",
            "tag_filter_selected",
            "media_type_filter_selected",
            "person_quick_find_selected",
        )
        for name in sig_names:
            sig = getattr(self._ribbon, name, None)
            if sig is not None:
                sig.connect(self._schedule_auto_dismiss)

    def _schedule_auto_dismiss(self, *_args: Any) -> None:
        if not self.is_open:
            return
        self._dismiss_pending = True
        QTimer.singleShot(0, self._on_auto_dismiss_tick)

    def _on_auto_dismiss_tick(self) -> None:
        if not self._dismiss_pending or not self.is_open:
            self._dismiss_pending = False
            return
        if QApplication.activePopupWidget() is not None:
            return
        self._dismiss_pending = False
        self.dismiss(animate=True)

    def _ensure_overlay(self) -> QFrame:
        win = self._ribbon.window()
        if self._overlay is None or self._overlay.parentWidget() is not win:
            if self._overlay is not None:
                self._overlay.deleteLater()
            overlay = QFrame(win)
            overlay.setObjectName("RibbonFlyoutOverlay")
            overlay.setAttribute(Qt.WA_StyledBackground, True)
            outer_layout = QHBoxLayout(overlay)
            outer_layout.setContentsMargins(0, 0, 0, 0)
            outer_layout.setSpacing(0)

            inner = QWidget(overlay)
            inner.setObjectName("RibbonToolbar")
            inner.setAttribute(Qt.WA_StyledBackground, False)
            layout = QHBoxLayout(inner)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            outer_layout.addWidget(inner)

            overlay.hide()
            self._overlay = overlay
            self._inner = inner
            self._overlay_layout = layout
        self.apply_theme(getattr(self._ribbon, "_current_theme_mode", "wlpg_aero"))
        return self._overlay

    def apply_theme(self, theme_name: str | None = None) -> None:
        if self._overlay is None:
            return
        tok = get_theme_tokens(
            theme_name or getattr(self._ribbon, "_current_theme_mode", "wlpg_aero")
        )
        bg = (
            f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {tok.bg_surface}, stop:1 {tok.bg_header})"
            if tok.name == "wlpg_aero" and tok.bg_header
            else tok.bg_surface
        )
        border_col = tok.border_subtle if tok.is_dark else (tok.border_strong or tok.border_subtle)
        overlay_qss = (
            f"QFrame#RibbonFlyoutOverlay {{"
            f" background: {bg};"
            f" border-top: none;"
            f" border-left: none;"
            f" border-right: none;"
            f" border-bottom: 1px solid {border_col};"
            f"}}"
        )
        base_qss = self._ribbon.styleSheet() or ""
        self._overlay.setAttribute(Qt.WA_StyledBackground, True)
        self._overlay.setStyleSheet(f"{base_qss}\n{overlay_qss}" if base_qss else overlay_qss)
        if self.is_open:
            st = self._overlay.style()
            st.unpolish(self._overlay)
            st.polish(self._overlay)
            self._overlay.update()

    def show_for_tab(self, index: int) -> None:
        self._stop_fade_and_restore()
        if self._active_index == index and self.is_open:
            self.dismiss(animate=True)
            return
        if self.is_open:
            self._restore_borrowed_items()

        page = self._ribbon.tab_widget.widget(index)
        if page is None:
            return

        self._ribbon.tab_widget.setCurrentIndex(index)
        self._ribbon._apply_responsive_layout(self._ribbon.width(), force=True)

        source_page = (
            page.widget()
            if isinstance(page, QScrollArea) and page.widget() is not None
            else page
        )
        source_layout = source_page.layout()
        if source_layout is None:
            return

        overlay = self._ensure_overlay()
        assert self._overlay_layout is not None
        self._borrowed_page = source_page
        self._borrowed_items.clear()

        while source_layout.count() > 0:
            item: QLayoutItem | None = source_layout.takeAt(0)
            if item is None:
                continue
            w = item.widget()
            if w is not None:
                self._overlay_layout.addWidget(w)
                w.show()
                self._borrowed_items.append(("widget", w))
            elif item.spacerItem() is not None:
                self._overlay_layout.addItem(item)
                self._borrowed_items.append(("item", item))

        self._active_index = index
        self.apply_theme()
        self._reposition_overlay()
        overlay.setGraphicsEffect(None)
        overlay.raise_()
        overlay.show()
        self._install_filters()

    def _reposition_overlay(self) -> None:
        if self._overlay is None:
            return
        win = self._ribbon.window()
        y = self._ribbon.mapTo(win, QPoint(0, self._ribbon.height())).y()
        self._overlay.setGeometry(0, y, max(1, win.width()), _FLYOUT_HEIGHT)

    def dismiss(self, *, animate: bool = True) -> None:
        self._dismiss_pending = False
        if self._fade_anim is not None:
            if not animate:
                self._stop_fade_and_restore()
            return
        if not self.is_open:
            self._restore_borrowed_items()
            self._active_index = None
            self._remove_filters()
            return

        should_animate = animate and not os.environ.get("PYTEST_CURRENT_TEST")
        if not should_animate:
            self._finalize_dismiss()
            return

        assert self._overlay is not None
        effect = QGraphicsOpacityEffect(self._overlay)
        effect.setOpacity(1.0)
        self._overlay.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(_FADE_DURATION_MS)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.OutQuad)
        anim.finished.connect(self._finalize_dismiss)
        self._fade_anim = anim
        anim.start()

    def _stop_fade_and_restore(self) -> None:
        if self._fade_anim is not None:
            self._fade_anim.stop()
            self._fade_anim.deleteLater()
            self._fade_anim = None
            self._finalize_dismiss()

    def _finalize_dismiss(self) -> None:
        if self._fade_anim is not None:
            self._fade_anim.deleteLater()
            self._fade_anim = None
        if self._overlay is not None:
            self._overlay.setGraphicsEffect(None)
            self._overlay.hide()
        self._restore_borrowed_items()
        self._active_index = None
        self._remove_filters()

    def _restore_borrowed_items(self) -> None:
        if self._borrowed_page is None or self._overlay_layout is None:
            self._borrowed_items.clear()
            return
        target_layout = self._borrowed_page.layout()
        while self._overlay_layout.count() > 0:
            item = self._overlay_layout.takeAt(0)
            if item is None or target_layout is None:
                continue
            w = item.widget()
            if w is not None:
                target_layout.addWidget(w)
            elif item.spacerItem() is not None:
                target_layout.addItem(item)
        self._borrowed_items.clear()
        self._borrowed_page = None

    def _install_filters(self) -> None:
        app = QApplication.instance()
        if app is not None and not self._app_filter_installed:
            app.installEventFilter(self)
            self._app_filter_installed = True
        win = self._ribbon.window()
        if win is not self._win_watched:
            if self._win_watched is not None:
                self._win_watched.removeEventFilter(self)
            win.installEventFilter(self)
            self._win_watched = win

    def _remove_filters(self) -> None:
        app = QApplication.instance()
        if app is not None and self._app_filter_installed:
            app.removeEventFilter(self)
            self._app_filter_installed = False
        if self._win_watched is not None:
            self._win_watched.removeEventFilter(self)
            self._win_watched = None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        etype = event.type()
        if watched is self._win_watched:
            if etype == QEvent.Resize and self.is_open:
                self._reposition_overlay()
            elif etype == QEvent.WindowDeactivate and self.is_open:
                self.dismiss(animate=False)
            return False

        if not self.is_open:
            return False

        if etype == QEvent.KeyPress and getattr(event, "key", lambda: None)() == Qt.Key_Escape:
            self.dismiss(animate=True)
            return True

        if etype == QEvent.MouseButtonPress:
            if QApplication.activePopupWidget() is not None:
                return False
            gpos_fn = getattr(event, "globalPosition", None)
            if gpos_fn is None:
                return False
            gpos = gpos_fn().toPoint()
            if self._overlay is not None:
                local_overlay = self._overlay.mapFromGlobal(gpos)
                if self._overlay.rect().contains(local_overlay):
                    return False
            tab_bar = self._ribbon.tab_widget.tabBar()
            local_tab = tab_bar.mapFromGlobal(gpos)
            if tab_bar.rect().contains(local_tab):
                return False
            self.dismiss(animate=True)

        return False
