"""
Batch Rename Dialog & Atomic Companion-Safe Rename Engine (`F2` on multi-selection).

Uses the shared Qt-free naming engine in ``src/core/filename_template.py`` for rich
metadata tokens, find/replace, insert/remove/trim, space/case transforms, Windows
reserved-name validation, collision detection, atomic two-phase staging with full
rollback, and companion synchronization (``.xmp``, ``.OriginalFiles/``, and central
``Original Images`` vault references).
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.core.filename_template import (
    BUILTIN_RENAME_PRESETS,
    NamingRuleSet,
    RenamePreset,
    delete_user_rename_preset,
    load_user_rename_presets,
    render_filename,
    save_user_rename_preset,
    validate_rule_regex,
    validate_windows_filename,
)
from src.core.originals_vault import (
    resolve_db_dir_from_repo,
    sync_backup_after_move_or_rename,
)
from src.ui.filename_template_widget import (
    CompactIntLineEdit,
    build_metadata_token_menu,
    insert_token_at_cursor,
)
from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import (
    build_combobox_qss,
    get_theme_tokens,
    is_dark_theme,
    resolve_chevron_svg_url,
    scrollbar_qss,
)

_CUSTOM_SENTINEL = "__custom__"

__all__ = [
    "BatchRenameDialog",
    "build_batch_rename_plan",
    "execute_batch_rename_plan",
    "validate_windows_filename",
]


def _resolve_dialog_theme(parent: QWidget | None) -> tuple[str, bool]:
    for cand in (parent, parent.window() if parent is not None else None):
        if cand is not None:
            tname = getattr(cand, "current_theme", None)
            if tname:
                return str(tname), is_dark_theme(str(tname))
            if hasattr(cand, "_is_dark"):
                dark = bool(cand._is_dark)
                return ("dark_modern" if dark else "wlpg_aero"), dark
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    tname = str(settings.value("theme", "wlpg_aero") or "wlpg_aero")
    return tname, is_dark_theme(tname)


def _apply_dialog_dark_titlebar(dlg: QWidget, is_dark: bool) -> None:
    try:
        from src.ui.win32_frame import apply_windows_dark_titlebar

        apply_windows_dark_titlebar(dlg, bool(is_dark))
        QTimer.singleShot(0, lambda d=dlg, dark=bool(is_dark): apply_windows_dark_titlebar(d, dark))
    except Exception:
        pass


def _find_companions(file_path: Path) -> list[tuple[Path, str]]:
    """
    Find companion files that must move with ``file_path``:
    - ``<stem>.xmp`` and ``<stem><ext>.xmp``
    - ``<folder>/.OriginalFiles/<filename>``
    """
    companions: list[tuple[Path, str]] = []
    ext_xmp = file_path.with_suffix(file_path.suffix + ".xmp")
    if ext_xmp.is_file():
        companions.append((ext_xmp, "ext_xmp"))
    stem_xmp = file_path.with_suffix(".xmp")
    if stem_xmp.is_file() and stem_xmp != ext_xmp:
        companions.append((stem_xmp, "stem_xmp"))
    backup = file_path.parent / ".OriginalFiles" / file_path.name
    if backup.is_file():
        companions.append((backup, "backup"))
    return companions


def _companion_target(new_file_path: Path, kind: str) -> Path:
    if kind == "ext_xmp":
        return new_file_path.with_suffix(new_file_path.suffix + ".xmp")
    if kind == "stem_xmp":
        return new_file_path.with_suffix(".xmp")
    return new_file_path.parent / ".OriginalFiles" / new_file_path.name


def build_batch_rename_plan(
    items: list[dict[str, Any]],
    pattern: str,
    start_num: int = 1,
    digits: int = 3,
    case_mode: str = "keep",
    *,
    rule_set: NamingRuleSet | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """
    Compute a preview/execution plan for ``items``.
    Accepts either legacy positional parameters or a full ``NamingRuleSet``.
    Returns ``(plan_rows, errors)``.
    """
    errors: list[str] = []
    plan: list[dict[str, Any]] = []
    if not items:
        return plan, ["No files selected."]

    if rule_set is not None:
        rules = rule_set
    else:
        pat = (pattern or "").strip() or "{name}_{num}"
        rules = NamingRuleSet(
            template=pat,
            seq_start=max(0, int(start_num)),
            seq_digits=max(1, min(8, int(digits))),
            case_mode=case_mode or "keep",
            ext_case_mode=case_mode if case_mode in ("lower", "upper") else "keep",
        )

    regex_err = validate_rule_regex(rules)
    if regex_err:
        errors.append(regex_err)

    seen_targets: dict[str, int] = {}
    old_paths_lower: set[str] = set()
    for it in items:
        p = Path(it["folder_path"]) / str(it["filename"])
        old_paths_lower.add(str(p).lower())

    folder_counters: dict[str, int] = {}
    for idx, it in enumerate(items):
        mid = int(it["id"])
        folder_p = Path(it["folder_path"])
        old_name = str(it["filename"])
        old_path = folder_p / old_name

        if rules.reset_seq_per_folder:
            fkey = str(folder_p).lower()
            seq_idx = folder_counters.get(fkey, 0)
            folder_counters[fkey] = seq_idx + 1
        else:
            seq_idx = idx

        new_name = render_filename(
            it,
            rules,
            seq_index=seq_idx,
            sanitize_forbidden=False,
        )
        new_path = folder_p / new_name
        companions = _find_companions(old_path) if old_path.exists() else []

        row_err = regex_err or validate_windows_filename(new_name)
        target_key = str(new_path).lower()
        if row_err is None:
            if target_key in seen_targets:
                row_err = f"Duplicate target name '{new_name}' in batch."
            elif (
                target_key != str(old_path).lower()
                and new_path.exists()
                and target_key not in old_paths_lower
            ):
                row_err = f"Target '{new_name}' already exists on disk."
            elif not old_path.exists():
                row_err = "Source file is missing on disk."

        seen_targets[target_key] = mid
        if row_err and row_err != regex_err:
            errors.append(f"{old_name}: {row_err}")

        plan.append(
            {
                "media_id": mid,
                "folder_path": folder_p,
                "old_name": old_name,
                "new_name": new_name,
                "old_path": old_path,
                "new_path": new_path,
                "companions": companions,
                "original_backup_path": it.get("original_backup_path"),
                "error": row_err,
            }
        )

    return plan, errors


def execute_batch_rename_plan(
    plan: list[dict[str, Any]],
    catalog_repo: Any,
    media_meta_lookup: dict[int, Any] | None = None,
) -> tuple[int, list[str]]:
    """
    Execute ``plan`` using two-phase atomic staging so swap/cycle renames succeed and
    any OS error rolls back all filesystem moves cleanly before updating ``catalog.db``.
    Also syncs centralized ``Original Images`` vault backup references.
    """
    to_move = [
        row for row in plan
        if row.get("error") is None and row["old_name"] != row["new_name"]
    ]
    if not to_move:
        return 0, []

    batch_tag = uuid.uuid4().hex[:8]
    final_moves: list[tuple[Path, Path]] = []
    completed_staged: list[tuple[Path, Path]] = []
    completed_final: list[tuple[Path, Path]] = []

    try:
        # Phase 1: move every file + its companions to unique temporary names
        for idx, row in enumerate(to_move):
            old_p: Path = row["old_path"]
            new_p: Path = row["new_path"]
            tmp_p = old_p.with_name(f".__epg_ren_{batch_tag}_{idx}_{old_p.name}")
            old_p.rename(tmp_p)
            completed_staged.append((old_p, tmp_p))
            final_moves.append((tmp_p, new_p))

            for c_idx, (comp_p, comp_kind) in enumerate(row.get("companions") or []):
                comp_tmp = comp_p.with_name(f".__epg_ren_{batch_tag}_{idx}_{c_idx}_{comp_p.name}")
                comp_p.rename(comp_tmp)
                completed_staged.append((comp_p, comp_tmp))
                final_moves.append((comp_tmp, _companion_target(new_p, comp_kind)))

        # Phase 2: move staged temps to final destination names
        for tmp_p, dst_p in final_moves:
            tmp_p.rename(dst_p)
            completed_final.append((tmp_p, dst_p))

    except Exception as exc:
        for tmp_p, dst_p in reversed(completed_final):
            try:
                if dst_p.exists():
                    dst_p.rename(tmp_p)
            except Exception:
                pass
        for orig_p, tmp_p in reversed(completed_staged):
            try:
                if tmp_p.exists():
                    tmp_p.rename(orig_p)
            except Exception:
                pass
        return 0, [f"Batch rename rolled back due to OS error: {exc}"]

    # Phase 3: two-phase atomic filename update in catalog.db (supports swap/cycle renames
    # without hitting UNIQUE(folder_id, filename)), then sync vault/backup references.
    db_dir = resolve_db_dir_from_repo(catalog_repo)
    engine = getattr(catalog_repo, "engine", None)
    use_atomic_db = (
        engine is not None
        and len(to_move) > 1
        and hasattr(engine, "write_lock")
        and hasattr(engine, "catalog_conn")
    )
    renamed = 0
    errors: list[str] = []
    if use_atomic_db:
        try:
            with engine.write_lock:
                conn = engine.catalog_conn()
                for idx, row in enumerate(to_move):
                    mid = int(row["media_id"])
                    staged_name = f".__epg_ren_{batch_tag}_{idx}_{row['old_name']}"
                    conn.execute(
                        "UPDATE media SET filename = ? WHERE id = ?;",
                        (staged_name, mid),
                    )
                for row in to_move:
                    mid = int(row["media_id"])
                    new_ext = Path(row["new_name"]).suffix.lower().lstrip(".")
                    conn.execute(
                        "UPDATE media SET filename = ?, ext = ? WHERE id = ?;",
                        (row["new_name"], new_ext, mid),
                    )
                conn.commit()
        except Exception as exc:
            try:
                engine.catalog_conn().rollback()
            except Exception:
                pass
            errors.append(f"Batch DB rename failed: {exc}")
            return 0, errors

    for row in to_move:
        mid = int(row["media_id"])
        old_p = row["old_path"]
        new_p = row["new_path"]
        try:
            stored_backup = row.get("original_backup_path")
            has_moved_legacy = any(kind == "backup" for _p, kind in (row.get("companions") or []))
            updated_backup = stored_backup
            if stored_backup or not has_moved_legacy:
                updated_backup = sync_backup_after_move_or_rename(
                    stored_backup,
                    old_p,
                    new_p,
                    db_dir=db_dir,
                )
            if not use_atomic_db:
                catalog_repo.rename_media(mid, row["new_name"])
            if updated_backup and updated_backup != stored_backup:
                if engine is not None and hasattr(engine, "write_lock") and hasattr(engine, "catalog_conn"):
                    with engine.write_lock:
                        conn = engine.catalog_conn()
                        conn.execute(
                            "UPDATE media SET original_backup_path = ? WHERE id = ?;",
                            (updated_backup, mid),
                        )
                        conn.commit()
            if media_meta_lookup is not None:
                media_meta_lookup.pop(mid, None)
            renamed += 1
        except Exception as exc:
            errors.append(f"DB update failed for {row['new_name']}: {exc}")
    return renamed, errors


def _build_batch_rename_qss(tok: Any) -> str:
    inp_bg = tok.bg_card if tok.is_dark else "#FFFFFF"
    btn_bg = tok.bg_elevated if tok.is_dark else "#FFFFFF"
    hdr_bg = tok.bg_header or (tok.bg_elevated if tok.is_dark else "#F1F5F9")
    chevron_url = resolve_chevron_svg_url(tok.is_dark)
    return (
        f"""
        QDialog#BatchRenameDialog {{
            background-color: {tok.bg_surface};
            color: {tok.text_primary};
        }}
        QDialog#BatchRenameDialog QGroupBox {{
            border: 1px solid {tok.border_subtle};
            border-radius: 6px;
            margin-top: 9px;
            padding-top: 10px;
            color: {tok.text_primary};
            background: transparent;
            font-weight: 600;
        }}
        QDialog#BatchRenameDialog QGroupBox::title {{
            subcontrol-origin: margin;
            subcontrol-position: top left;
            left: 10px;
            padding: 0 5px;
            color: {tok.text_primary};
        }}
        QDialog#BatchRenameDialog QLabel,
        QDialog#BatchRenameDialog QCheckBox {{
            color: {tok.text_primary};
            background: transparent;
        }}
        QDialog#BatchRenameDialog QLineEdit {{
            background-color: {inp_bg};
            color: {tok.text_primary};
            border: 1px solid {tok.border_subtle};
            border-radius: 4px;
            padding: 3px 6px;
        }}
        QDialog#BatchRenameDialog QLineEdit:focus {{
            border-color: {tok.accent};
        }}
        QDialog#BatchRenameDialog QLineEdit:disabled {{
            color: {tok.text_secondary};
            background-color: {tok.bg_card};
        }}
        QDialog#BatchRenameDialog QPushButton,
        QDialog#BatchRenameDialog QToolButton {{
            background-color: {btn_bg};
            color: {tok.text_primary};
            border: 1px solid {tok.border_subtle};
            border-radius: 4px;
            padding: 4px 10px;
        }}
        QDialog#BatchRenameDialog QPushButton:hover,
        QDialog#BatchRenameDialog QToolButton:hover {{
            background-color: {tok.bg_hover};
            border-color: {tok.accent};
        }}
        QDialog#BatchRenameDialog QPushButton:checked,
        QDialog#BatchRenameDialog QToolButton:checked {{
            background-color: {tok.accent};
            color: {tok.text_on_accent};
            border-color: {tok.accent};
        }}
        QDialog#BatchRenameDialog QPushButton:disabled {{
            background-color: {tok.bg_card};
            color: {tok.text_secondary};
            border-color: {tok.border_subtle};
        }}
        QDialog#BatchRenameDialog QTableWidget {{
            background-color: {inp_bg};
            alternate-background-color: {tok.bg_surface};
            color: {tok.text_primary};
            gridline-color: {tok.border_subtle};
            border: 1px solid {tok.border_subtle};
            border-radius: 5px;
            selection-background-color: {tok.selection_bg};
            selection-color: {tok.selection_text};
        }}
        QDialog#BatchRenameDialog QHeaderView::section {{
            background-color: {hdr_bg};
            color: {tok.text_primary};
            border: none;
            border-right: 1px solid {tok.border_subtle};
            border-bottom: 1px solid {tok.border_subtle};
            padding: 4px 6px;
            font-weight: 600;
        }}
        QDialog#BatchRenameDialog QScrollArea {{
            border: none;
            background: transparent;
        }}
        QDialog#BatchRenameDialog QFrame#AdvContentFrame {{
            border: 1px solid {tok.border_subtle};
            border-radius: 6px;
            background: transparent;
        }}
        QDialog#BatchRenameDialog QPushButton#InsertMetaBtn {{
            padding: 4px 20px 4px 10px;
        }}
        QDialog#BatchRenameDialog QPushButton#InsertMetaBtn::menu-indicator {{
            image: url({chevron_url});
            subcontrol-origin: padding;
            subcontrol-position: center right;
            right: 6px;
            width: 9px;
            height: 9px;
        }}
        QDialog#BatchRenameDialog QToolButton#CompactToggleBtn {{
            padding: 2px 2px;
            font-weight: 600;
        }}
        QDialog#BatchRenameDialog QPushButton#AdvToggleBtn {{
            border: none;
            background: transparent;
            color: {tok.text_primary};
            font-weight: 600;
            text-align: left;
            padding: 4px 2px;
        }}
        QDialog#BatchRenameDialog QPushButton#AdvToggleBtn:hover {{
            color: {tok.accent};
            background: transparent;
        }}
        """
        + build_combobox_qss(tok.is_dark)
        + scrollbar_qss(theme_name=tok.name)
    )


class BatchRenameDialog(QDialog):
    """Unified ACDSee-inspired Batch Rename dialog with live preview and presets."""

    def __init__(
        self,
        items: list[dict[str, Any]],
        parent: QWidget | None = None,
        *,
        presets_path: Path | str | None = None,
        theme_name: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._items = list(items)
        self._presets_path = Path(presets_path) if presets_path is not None else None
        self._plan: list[dict[str, Any]] = []
        self._errors: list[str] = []
        self._applying_preset = False

        resolved_theme, resolved_dark = (
            (theme_name, is_dark_theme(theme_name))
            if theme_name
            else _resolve_dialog_theme(parent)
        )
        tok = get_theme_tokens(resolved_theme, is_dark=resolved_dark)
        self._tokens = tok
        self._is_dark = bool(tok.is_dark)

        self.setObjectName("BatchRenameDialog")
        self.setWindowTitle(f"Batch Rename ({len(self._items)} items)")
        self.setWindowIcon(make_wlpg_icon("gallery", 16))
        self.resize(980, 560)
        self.setMinimumSize(780, 440)
        self.setStyleSheet(_build_batch_rename_qss(tok))

        unique_folders = {str(it.get("folder_path") or "").lower() for it in self._items if it.get("folder_path")}
        self._multi_folder = len(unique_folders) > 1

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # ── Top Preset Bar ──────────────────────────────────────────────
        preset_bar = QHBoxLayout()
        preset_bar.setSpacing(6)
        lbl_preset = QLabel("Preset:", self)
        lbl_preset.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        preset_bar.addWidget(lbl_preset)

        self.combo_preset = QComboBox(self)
        self.combo_preset.setFont(QFont("Segoe UI", 9))
        preset_bar.addWidget(self.combo_preset, 1)

        self.btn_save_preset = QPushButton("Save…", self)
        self.btn_save_preset.setToolTip("Save current template and clean-up rules as a reusable preset")
        self.btn_save_preset.clicked.connect(self._on_save_preset_clicked)
        preset_bar.addWidget(self.btn_save_preset)

        self.btn_delete_preset = QPushButton("Delete", self)
        self.btn_delete_preset.setToolTip("Delete selected user preset")
        self.btn_delete_preset.clicked.connect(self._on_delete_preset_clicked)
        self.btn_delete_preset.setVisible(False)
        preset_bar.addWidget(self.btn_delete_preset)
        root.addLayout(preset_bar)

        # ── Main 2-Column Body ──────────────────────────────────────────
        body = QHBoxLayout()
        body.setSpacing(12)

        # Left Panel: scrollable controls
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(390)
        scroll.setMaximumWidth(450)
        scroll_inner = QWidget()
        scroll_inner.setStyleSheet("background: transparent;")
        left = QVBoxLayout(scroll_inner)
        left.setContentsMargins(0, 0, 6, 0)
        left.setSpacing(10)

        # Card 1: Template & Sequence
        tpl_group = QGroupBox("Template", scroll_inner)
        tpl_v = QVBoxLayout(tpl_group)
        tpl_v.setSpacing(8)

        tpl_row = QHBoxLayout()
        tpl_row.setSpacing(6)
        self.edit_pattern = QLineEdit("{name}_{seq}", tpl_group)
        self.edit_pattern.setPlaceholderText("e.g. {date}_{camera}_{seq}")
        self.edit_pattern.setToolTip("Combine text with metadata tokens such as {name}, {date}, {camera}, {city}, {seq}")
        tpl_row.addWidget(self.edit_pattern, 1)

        self.btn_insert_meta = QPushButton("+ Insert Metadata", tpl_group)
        self.btn_insert_meta.setObjectName("InsertMetaBtn")
        self.btn_insert_meta.setCursor(Qt.CursorShape.PointingHandCursor)
        self._meta_menu = build_metadata_token_menu(
            self.btn_insert_meta,
            lambda token: insert_token_at_cursor(self.edit_pattern, token),
            include_export_tokens=False,
            is_dark=self._is_dark,
            theme_name=tok.name,
        )
        self.btn_insert_meta.setMenu(self._meta_menu)
        tpl_row.addWidget(self.btn_insert_meta)

        self.btn_reset_tpl = QPushButton("Reset", tpl_group)
        self.btn_reset_tpl.setToolTip("Reset template back to {name}")
        self.btn_reset_tpl.clicked.connect(lambda: self.edit_pattern.setText("{name}"))
        tpl_row.addWidget(self.btn_reset_tpl)
        tpl_v.addLayout(tpl_row)

        seq_grid = QGridLayout()
        seq_grid.setHorizontalSpacing(6)
        seq_grid.setVerticalSpacing(6)
        seq_nums_row = QHBoxLayout()
        seq_nums_row.setSpacing(6)
        seq_nums_row.addWidget(QLabel("Start at:", tpl_group))
        self.spin_start = CompactIntLineEdit(0, 999999, 1, tpl_group)
        self.spin_start.setFixedWidth(64)
        seq_nums_row.addWidget(self.spin_start)
        seq_nums_row.addSpacing(12)
        seq_nums_row.addWidget(QLabel("Digits:", tpl_group))
        self.spin_digits = CompactIntLineEdit(1, 8, 3, tpl_group)
        self.spin_digits.setFixedWidth(48)
        seq_nums_row.addWidget(self.spin_digits)
        seq_nums_row.addStretch(1)
        seq_grid.addLayout(seq_nums_row, 0, 0, 1, 4)

        seq_grid.addWidget(QLabel("Format:", tpl_group), 1, 0)
        self.combo_seq_style = QComboBox(tpl_group)
        self.combo_seq_style.addItem("Numbers (001, 002…)", "numbers")
        self.combo_seq_style.addItem("Letters (A, B, C…)", "letters_upper")
        self.combo_seq_style.addItem("Letters (a, b, c…)", "letters_lower")
        seq_grid.addWidget(self.combo_seq_style, 1, 1, 1, 3)
        tpl_v.addLayout(seq_grid)

        self.chk_reset_per_folder = QCheckBox("Reset numbering for each folder", tpl_group)
        self.chk_reset_per_folder.setVisible(self._multi_folder)
        tpl_v.addWidget(self.chk_reset_per_folder)
        left.addWidget(tpl_group)

        # Card 2: Quick Clean-Up (always visible)
        clean_group = QGroupBox("Quick Clean-Up", scroll_inner)
        cg = QGridLayout(clean_group)
        cg.setHorizontalSpacing(6)
        cg.setVerticalSpacing(7)

        cg.addWidget(QLabel("Case:", clean_group), 0, 0)
        self.combo_case = QComboBox(clean_group)
        self.combo_case.addItem("Keep original", "keep")
        self.combo_case.addItem("lowercase", "lower")
        self.combo_case.addItem("UPPERCASE", "upper")
        self.combo_case.addItem("Title Case", "title")
        self.combo_case.addItem("Sentence case", "sentence")
        cg.addWidget(self.combo_case, 0, 1)

        cg.addWidget(QLabel("Extension:", clean_group), 0, 2)
        self.combo_ext_case = QComboBox(clean_group)
        self.combo_ext_case.addItem("Keep", "keep")
        self.combo_ext_case.addItem("lowercase", "lower")
        self.combo_ext_case.addItem("UPPERCASE", "upper")
        cg.addWidget(self.combo_ext_case, 0, 3)

        cg.addWidget(QLabel("Spaces:", clean_group), 1, 0)
        self.combo_spaces = QComboBox(clean_group)
        self.combo_spaces.addItem("Keep", "keep")
        self.combo_spaces.addItem("Replace with _", "underscore")
        self.combo_spaces.addItem("Replace with -", "hyphen")
        self.combo_spaces.addItem("Remove all", "remove")
        self.combo_spaces.addItem("Collapse multiple", "collapse")
        cg.addWidget(self.combo_spaces, 1, 1, 1, 3)

        cg.addWidget(QLabel("Find:", clean_group), 2, 0)
        find_row = QHBoxLayout()
        find_row.setSpacing(4)
        self.edit_find = QLineEdit(clean_group)
        self.edit_find.setPlaceholderText("Text to find")
        find_row.addWidget(self.edit_find, 1)
        self.btn_find_case = QToolButton(clean_group)
        self.btn_find_case.setObjectName("CompactToggleBtn")
        self.btn_find_case.setText("Aa")
        self.btn_find_case.setCheckable(True)
        self.btn_find_case.setToolTip("Case-sensitive match")
        self.btn_find_case.setFixedSize(32, 26)
        find_row.addWidget(self.btn_find_case)
        self.btn_find_regex = QToolButton(clean_group)
        self.btn_find_regex.setObjectName("CompactToggleBtn")
        self.btn_find_regex.setText(".*")
        self.btn_find_regex.setCheckable(True)
        self.btn_find_regex.setToolTip("Use regular expression")
        self.btn_find_regex.setFixedSize(32, 26)
        find_row.addWidget(self.btn_find_regex)
        cg.addLayout(find_row, 2, 1, 1, 3)

        cg.addWidget(QLabel("Replace:", clean_group), 3, 0)
        self.edit_replace = QLineEdit(clean_group)
        self.edit_replace.setPlaceholderText("Replacement text (leave empty to remove)")
        cg.addWidget(self.edit_replace, 3, 1, 1, 3)
        left.addWidget(clean_group)

        # Card 3: Collapsible Advanced (collapsed by default)
        self.btn_adv_toggle = QPushButton("▸ Advanced (Insert, Remove && Trim)", scroll_inner)
        self.btn_adv_toggle.setObjectName("AdvToggleBtn")
        self.btn_adv_toggle.setFlat(True)
        self.btn_adv_toggle.setCheckable(True)
        self.btn_adv_toggle.setChecked(False)
        self.btn_adv_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_adv_toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_adv_toggle.toggled.connect(self._on_toggle_advanced)
        left.addWidget(self.btn_adv_toggle)

        self.adv_panel = QFrame(scroll_inner)
        self.adv_panel.setObjectName("AdvContentFrame")
        self.adv_panel.setVisible(False)
        adv_g = QGridLayout(self.adv_panel)
        adv_g.setContentsMargins(10, 8, 10, 8)
        adv_g.setHorizontalSpacing(6)
        adv_g.setVerticalSpacing(7)

        adv_g.addWidget(QLabel("Insert:", self.adv_panel), 0, 0)
        self.combo_insert_mode = QComboBox(self.adv_panel)
        self.combo_insert_mode.addItem("Off", "none")
        self.combo_insert_mode.addItem("At start (prefix)", "prefix")
        self.combo_insert_mode.addItem("At end (suffix)", "suffix")
        self.combo_insert_mode.addItem("At character position", "at_pos")
        adv_g.addWidget(self.combo_insert_mode, 0, 1, 1, 3)

        adv_g.addWidget(QLabel("Text:", self.adv_panel), 1, 0)
        self.edit_insert_text = QLineEdit(self.adv_panel)
        self.edit_insert_text.setPlaceholderText("Text to insert")
        adv_g.addWidget(self.edit_insert_text, 1, 1)
        adv_g.addWidget(QLabel("Pos:", self.adv_panel), 1, 2)
        self.spin_insert_pos = CompactIntLineEdit(0, 9999, 0, self.adv_panel)
        self.spin_insert_pos.setFixedWidth(48)
        adv_g.addWidget(self.spin_insert_pos, 1, 3)

        adv_g.addWidget(QLabel("Remove:", self.adv_panel), 2, 0)
        self.combo_remove_mode = QComboBox(self.adv_panel)
        self.combo_remove_mode.addItem("Off", "none")
        self.combo_remove_mode.addItem("First N characters", "first_n")
        self.combo_remove_mode.addItem("Last N characters", "last_n")
        self.combo_remove_mode.addItem("Range (start, count)", "range")
        adv_g.addWidget(self.combo_remove_mode, 2, 1, 1, 3)

        adv_g.addWidget(QLabel("Start:", self.adv_panel), 3, 0)
        self.spin_remove_start = CompactIntLineEdit(0, 9999, 0, self.adv_panel)
        self.spin_remove_start.setFixedWidth(56)
        adv_g.addWidget(self.spin_remove_start, 3, 1)
        adv_g.addWidget(QLabel("Count:", self.adv_panel), 3, 2)
        self.spin_remove_count = CompactIntLineEdit(0, 9999, 0, self.adv_panel)
        self.spin_remove_count.setFixedWidth(48)
        adv_g.addWidget(self.spin_remove_count, 3, 3)

        adv_g.addWidget(QLabel("Trim edges:", self.adv_panel), 4, 0)
        self.edit_strip_chars = QLineEdit(self.adv_panel)
        self.edit_strip_chars.setPlaceholderText("Characters to strip, e.g. _ -")
        adv_g.addWidget(self.edit_strip_chars, 4, 1, 1, 3)

        left.addWidget(self.adv_panel)
        left.addStretch(1)
        scroll.setWidget(scroll_inner)
        body.addWidget(scroll, 0)

        # Right Panel: Live Preview Table
        right = QVBoxLayout()
        right.setSpacing(6)
        lbl_preview = QLabel("Preview:", self)
        lbl_preview.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        right.addWidget(lbl_preview)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["Current Name", "New Name", "Companions", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.verticalHeader().setVisible(False)
        right.addWidget(self.table, 1)

        body.addLayout(right, 1)
        root.addLayout(body, 1)

        # ── Footer Status & Actions ─────────────────────────────────────
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.lbl_status = QLabel("", self)
        self.lbl_status.setWordWrap(True)
        footer.addWidget(self.lbl_status, 1)

        self.btn_ok = QPushButton("Rename Files", self)
        self.btn_ok.setDefault(True)
        self.btn_ok.setMinimumWidth(116)
        self.btn_ok.setFixedHeight(30)
        self.btn_ok.setStyleSheet(
            f"QPushButton {{ background-color: {tok.accent}; color: {tok.text_on_accent}; "
            f"border: none; border-radius: 5px; padding: 0 14px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {tok.accent_hover}; }}"
            f"QPushButton:disabled {{ background-color: {tok.bg_card}; color: {tok.text_secondary}; "
            f"border: 1px solid {tok.border_subtle}; }}"
        )
        self.btn_ok.clicked.connect(self._on_accept)
        footer.addWidget(self.btn_ok)

        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setMinimumWidth(82)
        self.btn_cancel.setFixedHeight(30)
        self.btn_cancel.clicked.connect(self.reject)
        footer.addWidget(self.btn_cancel)
        root.addLayout(footer)

        # Populate presets and wire signals
        self._rebuild_presets_combo(select_id="orig_seq")
        self._sync_advanced_enabled()
        self._wire_signals()
        self._refresh_preview()

    def _wire_signals(self) -> None:
        self.combo_preset.currentIndexChanged.connect(self._on_preset_changed)
        for widget in (
            self.edit_pattern,
            self.edit_find,
            self.edit_replace,
            self.edit_insert_text,
            self.edit_strip_chars,
        ):
            widget.textChanged.connect(self._on_control_changed)
        for num_edit in (
            self.spin_start,
            self.spin_digits,
            self.spin_insert_pos,
            self.spin_remove_start,
            self.spin_remove_count,
        ):
            num_edit.valueChanged.connect(self._on_control_changed)
        for combo in (
            self.combo_seq_style,
            self.combo_case,
            self.combo_ext_case,
            self.combo_spaces,
            self.combo_insert_mode,
            self.combo_remove_mode,
        ):
            combo.currentIndexChanged.connect(self._on_control_changed)
        self.chk_reset_per_folder.toggled.connect(self._on_control_changed)
        self.btn_find_case.toggled.connect(self._on_control_changed)
        self.btn_find_regex.toggled.connect(self._on_control_changed)
        self.combo_seq_style.currentIndexChanged.connect(self._sync_advanced_enabled)
        self.combo_insert_mode.currentIndexChanged.connect(self._sync_advanced_enabled)
        self.combo_remove_mode.currentIndexChanged.connect(self._sync_advanced_enabled)

    def _on_toggle_advanced(self, expanded: bool) -> None:
        self.adv_panel.setVisible(bool(expanded))
        arrow = "▾" if expanded else "▸"
        self.btn_adv_toggle.setText(f"{arrow} Advanced (Insert, Remove && Trim)")

    def _sync_advanced_enabled(self) -> None:
        seq_style = str(self.combo_seq_style.currentData() or "numbers")
        self.spin_digits.setEnabled(seq_style == "numbers")

        imode = str(self.combo_insert_mode.currentData() or "none")
        self.edit_insert_text.setEnabled(imode != "none")
        self.spin_insert_pos.setEnabled(imode == "at_pos")

        rmode = str(self.combo_remove_mode.currentData() or "none")
        self.spin_remove_start.setEnabled(rmode == "range")
        self.spin_remove_count.setEnabled(rmode != "none")

    def _rebuild_presets_combo(self, *, select_id: str | None = None) -> None:
        user_presets = load_user_rename_presets(self._presets_path)
        self.combo_preset.blockSignals(True)
        try:
            self.combo_preset.clear()
            for preset in BUILTIN_RENAME_PRESETS:
                self.combo_preset.addItem(preset.name, preset)
            if user_presets:
                self.combo_preset.insertSeparator(self.combo_preset.count())
                for preset in user_presets:
                    self.combo_preset.addItem(preset.name, preset)
            self.combo_preset.insertSeparator(self.combo_preset.count())
            self.combo_preset.addItem("Custom", _CUSTOM_SENTINEL)

            target_idx = 0
            if select_id is not None:
                for i in range(self.combo_preset.count()):
                    data = self.combo_preset.itemData(i)
                    if isinstance(data, RenamePreset) and data.id == select_id:
                        target_idx = i
                        break
                    if select_id == _CUSTOM_SENTINEL and data == _CUSTOM_SENTINEL:
                        target_idx = i
                        break
            self.combo_preset.setCurrentIndex(target_idx)
            self._sync_delete_button()
        finally:
            self.combo_preset.blockSignals(False)

    def _sync_delete_button(self) -> None:
        data = self.combo_preset.currentData()
        is_user = isinstance(data, RenamePreset) and not data.is_builtin
        self.btn_delete_preset.setVisible(is_user)
        self.btn_delete_preset.setEnabled(is_user)

    def _mark_custom(self) -> None:
        if self._applying_preset:
            return
        idx = self.combo_preset.findData(_CUSTOM_SENTINEL)
        if idx >= 0 and self.combo_preset.currentIndex() != idx:
            self.combo_preset.blockSignals(True)
            self.combo_preset.setCurrentIndex(idx)
            self.combo_preset.blockSignals(False)
            self._sync_delete_button()

    def _set_combo_data(self, combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.blockSignals(True)
            combo.setCurrentIndex(idx)
            combo.blockSignals(False)

    def apply_rule_set(self, rules: NamingRuleSet) -> None:
        """Apply a ``NamingRuleSet`` to all controls without marking the preset Custom."""
        self._applying_preset = True
        try:
            self.edit_pattern.setText(rules.template)
            self.spin_start.setValue(rules.seq_start)
            self.spin_digits.setValue(rules.seq_digits)
            self._set_combo_data(self.combo_seq_style, rules.seq_style)
            self.chk_reset_per_folder.setChecked(rules.reset_seq_per_folder)
            self._set_combo_data(self.combo_case, rules.case_mode)
            self._set_combo_data(self.combo_ext_case, rules.ext_case_mode)
            self._set_combo_data(self.combo_spaces, rules.space_mode)
            self.edit_find.setText(rules.find_text)
            self.edit_replace.setText(rules.replace_text)
            self.btn_find_case.setChecked(rules.find_case_sensitive)
            self.btn_find_regex.setChecked(rules.find_regex)
            self._set_combo_data(self.combo_insert_mode, rules.insert_mode)
            self.edit_insert_text.setText(rules.insert_text)
            self.spin_insert_pos.setValue(rules.insert_pos)
            self._set_combo_data(self.combo_remove_mode, rules.remove_mode)
            self.spin_remove_start.setValue(rules.remove_start)
            self.spin_remove_count.setValue(rules.remove_count)
            self.edit_strip_chars.setText(rules.strip_chars)
            self._sync_advanced_enabled()
        finally:
            self._applying_preset = False
        self._refresh_preview()

    def current_rule_set(self) -> NamingRuleSet:
        """Read the current UI controls into an immutable ``NamingRuleSet``."""
        return NamingRuleSet(
            template=self.edit_pattern.text(),
            seq_start=self.spin_start.value(),
            seq_digits=self.spin_digits.value(),
            seq_style=str(self.combo_seq_style.currentData() or "numbers"),
            reset_seq_per_folder=self.chk_reset_per_folder.isChecked(),
            find_text=self.edit_find.text(),
            replace_text=self.edit_replace.text(),
            find_case_sensitive=self.btn_find_case.isChecked(),
            find_regex=self.btn_find_regex.isChecked(),
            insert_text=self.edit_insert_text.text(),
            insert_mode=str(self.combo_insert_mode.currentData() or "none"),
            insert_pos=self.spin_insert_pos.value(),
            remove_mode=str(self.combo_remove_mode.currentData() or "none"),
            remove_start=self.spin_remove_start.value(),
            remove_count=self.spin_remove_count.value(),
            strip_chars=self.edit_strip_chars.text(),
            space_mode=str(self.combo_spaces.currentData() or "keep"),
            case_mode=str(self.combo_case.currentData() or "keep"),
            ext_case_mode=str(self.combo_ext_case.currentData() or "keep"),
        )

    def _on_preset_changed(self) -> None:
        self._sync_delete_button()
        data = self.combo_preset.currentData()
        if isinstance(data, RenamePreset):
            self.apply_rule_set(data.rules)

    def _on_save_preset_clicked(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Rename Preset", "Preset name:")
        if ok and name.strip():
            saved = save_user_rename_preset(
                name.strip(),
                self.current_rule_set(),
                presets_path=self._presets_path,
            )
            self._rebuild_presets_combo(select_id=saved.id)

    def _on_delete_preset_clicked(self) -> None:
        data = self.combo_preset.currentData()
        if not isinstance(data, RenamePreset) or data.is_builtin:
            return
        if delete_user_rename_preset(data.id, presets_path=self._presets_path):
            self._rebuild_presets_combo(select_id="orig_seq")
            self.apply_rule_set(BUILTIN_RENAME_PRESETS[0].rules)

    def _on_control_changed(self, *_args: Any) -> None:
        self._mark_custom()
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        rules = self.current_rule_set()
        self._plan, self._errors = build_batch_rename_plan(
            self._items,
            rules.template,
            start_num=rules.seq_start,
            digits=rules.seq_digits,
            case_mode=rules.case_mode,
            rule_set=rules,
        )
        tok = self._tokens
        changed_tint = QColor(tok.selection_bg)
        changed_tint.setAlpha(70 if self._is_dark else 90)
        err_color = QColor(tok.danger)
        ok_color = QColor(tok.success)
        muted_color = QColor(tok.text_secondary)

        self.table.setRowCount(len(self._plan))
        for i, row in enumerate(self._plan):
            old_it = QTableWidgetItem(row["old_name"])
            old_it.setToolTip(row["old_name"])
            new_it = QTableWidgetItem(row["new_name"])
            new_it.setToolTip(row["new_name"])
            is_changed = row["old_name"] != row["new_name"]
            if is_changed and not row["error"]:
                new_it.setBackground(changed_tint)

            comps = len(row.get("companions") or [])
            comp_it = QTableWidgetItem(f"{comps} sidecar/backup" if comps else "—")
            status = row["error"] if row["error"] else ("Unchanged" if not is_changed else "Ready")
            st_it = QTableWidgetItem(status)
            if row["error"]:
                st_it.setForeground(err_color)
            elif is_changed:
                st_it.setForeground(ok_color)
            else:
                st_it.setForeground(muted_color)

            self.table.setItem(i, 0, old_it)
            self.table.setItem(i, 1, new_it)
            self.table.setItem(i, 2, comp_it)
            self.table.setItem(i, 3, st_it)

        total = len(self._plan)
        if self._errors:
            self.lbl_status.setText(f"⚠ {len(self._errors)} issue(s): {self._errors[0]}")
            self.lbl_status.setStyleSheet(f"color: {tok.danger}; font-weight: 600; background: transparent;")
            self.btn_ok.setEnabled(False)
        else:
            changes = sum(1 for r in self._plan if r["old_name"] != r["new_name"])
            self.lbl_status.setText(f"✓ Ready to rename {changes} of {total} files atomically")
            self.lbl_status.setStyleSheet(f"color: {tok.success}; font-weight: 600; background: transparent;")
            self.btn_ok.setEnabled(changes > 0)

    def _on_accept(self) -> None:
        if self._errors:
            QMessageBox.warning(self, "Batch Rename", self._errors[0])
            return
        self.accept()

    def rename_plan(self) -> list[dict[str, Any]]:
        return list(self._plan)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        _apply_dialog_dark_titlebar(self, self._is_dark)
