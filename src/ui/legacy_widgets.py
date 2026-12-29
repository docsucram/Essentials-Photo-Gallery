"""Qt UI widgets extracted from legacy_reference to avoid importing legacy_reference at boot."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QMouseEvent, QPainter, QResizeEvent, QTransform, QUndoCommand, QWheelEvent
from PySide6.QtWidgets import QFrame, QGraphicsView, QMenu

ZOOM_STEP = 0.1
MIN_ZOOM = 0.1
MAX_ZOOM = 8.0


class EditCommand(QUndoCommand):
    """A command for the undo/redo framework for single-view image pixel edits."""

    def __init__(self, viewer_target, before_image, description: str, parent=None):
        super().__init__(description, parent)
        self.viewer_target = viewer_target
        self.before_image = before_image.copy()
        self.after_image = viewer_target.current_pil_image.copy()

    def undo(self) -> None:
        self.viewer_target.current_pil_image = self.before_image.copy()
        self.viewer_target.update_image_display()

    def redo(self) -> None:
        self.viewer_target.current_pil_image = self.after_image.copy()
        self.viewer_target.update_image_display()


class ImageGraphicsView(QGraphicsView):
    """Custom QGraphicsView for smooth panning and zoom control."""

    zoomChanged = Signal(int)
    clicked = Signal()
    mouseMovedInFullscreen = Signal()
    zoomModeSetToCustom = Signal()

    def __init__(self, main_window=None, parent=None):
        super().__init__(parent)
        self.main_window = main_window
        self.setRenderHint(QPainter.Antialiasing)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.zoom_level = 1.0

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self.scene() or self.scene().sceneRect().isEmpty():
            return
        zoom_mode = getattr(self.main_window, "current_zoom_mode", "fit") if self.main_window else "fit"
        if zoom_mode == "fit":
            self.fit_in_view_with_zoom(allow_upscale=False)
        elif zoom_mode == "fit_window":
            self.fit_in_view_with_zoom(allow_upscale=True)
        elif zoom_mode == "fill":
            self.fill_in_view_with_zoom()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if not self.isVisible() or not self.scene() or self.scene().sceneRect().isEmpty():
            return
        zoom_mode = getattr(self.main_window, "current_zoom_mode", "fit") if self.main_window else "fit"
        if zoom_mode == "fit":
            self.fit_in_view_with_zoom(allow_upscale=False)
        elif zoom_mode == "fit_window":
            self.fit_in_view_with_zoom(allow_upscale=True)
        elif zoom_mode == "fill":
            self.fill_in_view_with_zoom()

    def _effective_min_zoom(self) -> float:
        mw = self.main_window
        if mw is not None and hasattr(mw, "compute_fit_scale"):
            fit_scale = float(mw.compute_fit_scale() or 0.0)
            if fit_scale > 0.0:
                return min(MIN_ZOOM, fit_scale * 0.99)
        return MIN_ZOOM

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() == Qt.ControlModifier:
            super().wheelEvent(event)
            return
        if event.angleDelta().y() < 0 and self.main_window is not None and hasattr(self.main_window, "compute_fit_scale"):
            fit_scale = float(self.main_window.compute_fit_scale() or 0.0)
            if fit_scale > 0.0 and self.zoom_level * (1.0 - ZOOM_STEP) <= fit_scale * 1.005:
                if hasattr(self.main_window, "fit_to_window"):
                    self.main_window.fit_to_window()
                else:
                    self.fit_in_view_with_zoom(allow_upscale=False)
                return
        self.zoomModeSetToCustom.emit()
        self.zoom(1 + ZOOM_STEP if event.angleDelta().y() > 0 else 1 - ZOOM_STEP)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self.mouseMovedInFullscreen.emit()
        super().mouseMoveEvent(event)

    def zoom(self, factor: float) -> None:
        self.zoom_level *= factor
        self.set_zoom(self.zoom_level)

    def set_zoom(self, zoom_level: float) -> None:
        self.zoom_level = max(self._effective_min_zoom(), min(zoom_level, MAX_ZOOM))
        transform = QTransform()
        transform.scale(self.zoom_level, self.zoom_level)
        self.setTransform(transform)
        self.zoomChanged.emit(int(self.zoom_level * 100))

    def fit_in_view_with_zoom(self, allow_upscale: bool = False) -> None:
        if not self.scene() or self.scene().sceneRect().isEmpty():
            return
        sr = self.scene().sceneRect()
        vp = self.viewport().rect()
        if vp.width() <= 0 or vp.height() <= 0:
            return
        if (
            not allow_upscale
            and sr.width() <= vp.width()
            and sr.height() <= vp.height()
        ):
            self.setTransform(QTransform())
            self.centerOn(sr.center())
            self.zoom_level = 1.0
            self.zoomChanged.emit(100)
            return
        self.fitInView(sr, Qt.KeepAspectRatio)
        self.zoom_level = self.transform().m11()
        self.zoomChanged.emit(int(self.zoom_level * 100))

    def fill_in_view_with_zoom(self) -> None:
        if not self.scene() or self.scene().sceneRect().isEmpty():
            return
        view_rect = self.viewport().rect()
        scene_rect = self.scene().sceneRect()
        if scene_rect.width() > 0 and scene_rect.height() > 0:
            self.set_zoom(max(view_rect.width() / scene_rect.width(), view_rect.height() / scene_rect.height()))


class FavouritesMenu(QMenu):
    """QMenu supporting right-click removal of favourite folder items."""

    def __init__(self, owner_instance, parent=None):
        super().__init__(parent)
        self.owner = owner_instance

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.RightButton:
            action_under_mouse = self.actionAt(event.pos())
            if action_under_mouse:
                folder_path_to_remove = action_under_mouse.data()
                if isinstance(folder_path_to_remove, str):
                    try:
                        path_obj = Path(folder_path_to_remove)
                        item_context_menu = QMenu(self)
                        remove_action = QAction(f"Remove '{path_obj.name}'", self)
                        remove_action.triggered.connect(
                            lambda checked=False, p=folder_path_to_remove: self.owner._remove_folder_from_favourites(p)
                        )
                        item_context_menu.addAction(remove_action)
                        item_context_menu.exec(event.globalPos())
                        event.accept()
                        return
                    except Exception:
                        pass
        super().mouseReleaseEvent(event)
