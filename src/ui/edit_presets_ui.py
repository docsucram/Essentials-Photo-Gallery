"""
UI helpers & ThemeTokens-styled dialogs for Custom User Edit Presets.

Keeps `main_window.py` and `right_tag_dock.py` concise and preserves cold-boot
lazy loading (`edit_presets`, `opencv_engine`, and `numpy` are imported only on
demand when the user opens Fine Tune / Edit tab or invokes a preset action).
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.ui.theme_tokens import (
    button_qss,
    dialog_base_qss,
    get_theme_tokens,
)
from src.ui.win32_frame import apply_windows_dark_titlebar


def _current_theme_mode(widget: Any) -> str:
    return str(
        getattr(widget, "_theme_name", None)
        or getattr(widget, "_theme_mode", None)
        or ("dark" if getattr(widget, "_is_dark", False) else "wlpg_aero")
    )


class PresetNameDialog(QDialog):
    """Compact ThemeTokens-styled dialog for entering or renaming a user preset name."""

    def __init__(
        self,
        title: str,
        prompt: str,
        *,
        initial_name: str = "",
        theme_mode: str = "wlpg_aero",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme_mode = theme_mode
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(320)

        tok = get_theme_tokens(theme_mode)
        self.setStyleSheet(dialog_base_qss(theme_name=theme_mode))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(8)

        lbl = QLabel(prompt, self)
        lbl.setStyleSheet(f"color: {tok.text_primary}; background: transparent;")
        lay.addWidget(lbl)

        self.txt_name = QLineEdit(initial_name, self)
        self.txt_name.setPlaceholderText("e.g. Warm Sunset Film")
        self.txt_name.selectAll()
        lay.addWidget(self.txt_name)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setStyleSheet(button_qss("secondary", theme_name=theme_mode))
        self.btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_cancel)

        self.btn_ok = QPushButton("Save", self)
        self.btn_ok.setDefault(True)
        self.btn_ok.setStyleSheet(button_qss("primary", theme_name=theme_mode))
        self.btn_ok.clicked.connect(self._on_accept)
        btn_row.addWidget(self.btn_ok)
        lay.addLayout(btn_row)

        self.txt_name.returnPressed.connect(self._on_accept)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        tok = get_theme_tokens(self._theme_mode)
        apply_windows_dark_titlebar(self, tok.is_dark)

    def _on_accept(self) -> None:
        if self.txt_name.text().strip():
            self.accept()

    def preset_name(self) -> str:
        return self.txt_name.text().strip()


def prompt_preset_name(
    parent: QWidget | None,
    title: str,
    prompt: str,
    *,
    initial_name: str = "",
    theme_mode: str = "wlpg_aero",
) -> str | None:
    dlg = PresetNameDialog(
        title,
        prompt,
        initial_name=initial_name,
        theme_mode=theme_mode,
        parent=parent,
    )
    if dlg.exec() == QDialog.DialogCode.Accepted:
        val = dlg.preset_name()
        return val if val else None
    return None


def confirm_preset_action(
    parent: QWidget | None,
    title: str,
    message: str,
    *,
    theme_mode: str = "wlpg_aero",
) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(message)
    box.setIcon(QMessageBox.Icon.Question)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    box.setStyleSheet(dialog_base_qss(theme_name=theme_mode))
    tok = get_theme_tokens(theme_mode)
    apply_windows_dark_titlebar(box, tok.is_dark)
    return box.exec() == QMessageBox.StandardButton.Yes


def refresh_user_presets_in_ui(mw: Any) -> list[Any]:
    """Lazily load saved user presets and sync both Fine Tune dock and Ribbon Effects gallery."""
    from src.core.edit_presets import load_user_presets

    presets = load_user_presets()
    dock = getattr(mw, "right_tag_dock", None)
    if dock is not None and hasattr(dock, "set_user_presets"):
        dock.set_user_presets(presets)
    ribbon = getattr(mw, "ribbon", None)
    if ribbon is not None and hasattr(ribbon, "effects_gallery") and hasattr(ribbon.effects_gallery, "set_user_presets"):
        ribbon.effects_gallery.set_user_presets(presets)
    return presets


def handle_save_user_preset(mw: Any) -> None:
    """Prompt for a name and save the active SingleMediaViewer recipe as a reusable user preset."""
    from src.core.edit_presets import load_user_presets, save_user_preset

    if not mw._is_active_lazy_view("_media_viewer"):
        return
    mv = mw.media_viewer
    recipe = mv.current_recipe.copy()
    theme_mode = _current_theme_mode(mw)
    name = prompt_preset_name(
        mw,
        "Save Edit Preset",
        "Enter a name for this reusable edit preset:",
        theme_mode=theme_mode,
    )
    if not name:
        return

    existing = next((p for p in load_user_presets() if p.name.casefold() == name.casefold()), None)
    overwrite_id: str | None = None
    if existing is not None:
        if not confirm_preset_action(
            mw,
            "Overwrite Preset",
            f"A preset named '{existing.name}' already exists. Overwrite it?",
            theme_mode=theme_mode,
        ):
            return
        overwrite_id = existing.id

    saved = save_user_preset(name, recipe, overwrite_id=overwrite_id)
    refresh_user_presets_in_ui(mw)
    if hasattr(mw, "show_status_message"):
        mw.show_status_message(f"✓ Saved preset '{saved.name}'", 3500)


def apply_user_preset_to_viewer(mw: Any, preset_id: str) -> bool:
    """Apply a saved user preset onto the active SingleMediaViewer as one undoable step."""
    from src.core.edit_presets import (
        apply_preset_to_recipe,
        get_user_preset_recipe,
        load_user_presets,
    )
    from src.ui.media_viewer import RecipeUndoCommand

    if not mw._is_active_lazy_view("_media_viewer"):
        return False
    preset_rec = get_user_preset_recipe(preset_id)
    if preset_rec is None:
        return False

    mv = mw.media_viewer
    mv.hydrate_saved_recipe_if_needed()
    before = mv.current_recipe.copy()
    after = apply_preset_to_recipe(before, preset_rec)
    preset_name = next((p.name for p in load_user_presets() if p.id == preset_id), "Preset")
    mv.current_recipe = after.copy()
    mv.undo_stack.push(RecipeUndoCommand(mv, before, mv.current_recipe.copy(), f"Preset: {preset_name}"))
    mv._render_current_recipe()
    mv.recipe_changed.emit(mv.current_recipe)
    return True


def preview_user_preset_in_viewer(mw: Any, preset_id: str) -> bool:
    """Live-preview a saved user preset on the active SingleMediaViewer without touching undo."""
    from src.core.edit_presets import apply_preset_to_recipe, get_user_preset_recipe

    if not mw._is_active_lazy_view("_media_viewer"):
        return False
    preset_rec = get_user_preset_recipe(preset_id)
    if preset_rec is None:
        return False
    mv = mw.media_viewer
    preview_rec = apply_preset_to_recipe(mv.current_recipe, preset_rec)
    mv.preview_recipe(preview_rec)
    return True
