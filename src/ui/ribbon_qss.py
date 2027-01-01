"""Pure QSS stylesheet builders extracted from ribbon_toolbar.py."""

from __future__ import annotations


def build_file_menu_qss(is_dark: bool, theme_mode: str | None = None) -> str:
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(theme_mode or ("dark" if is_dark else "wlpg_aero"))
    brd = tok.border_strong or tok.border_subtle
    is_modern = tok.style_family == "modern"
    r_outer = 6 if is_modern else 2
    r_item = 4 if is_modern else 2
    sel_bg = (
        tok.bg_hover
        if (tok.is_dark or is_modern)
        else "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F0F6FD, stop:1 #D9E8F8)"
    )
    sel_brd = tok.accent if (tok.is_dark or is_modern) else "#A8CEF5"
    return (
        f"QMenu {{"
        f" background-color: {tok.bg_elevated}; border: 1px solid {brd}; border-radius: {r_outer}px;"
        f" padding: 4px 2px; font-family: 'Segoe UI', sans-serif; font-size: 9pt; color: {tok.text_primary};"
        f"}}"
        f"QMenu::item {{"
        f" padding: 5px 18px 5px 8px; background-color: transparent; border: 1px solid transparent;"
        f" border-radius: {r_item}px; margin: 1px 3px; color: {tok.text_primary};"
        f"}}"
        f"QMenu::item:selected {{ background: {sel_bg}; border: 1px solid {sel_brd}; color: {tok.text_primary}; }}"
        f"QMenu::item:disabled {{ color: {tok.text_secondary}; }}"
        f"QMenu::icon {{ padding-left: 6px; }}"
        f"QMenu::indicator {{ width: 14px; height: 14px; padding-left: 6px; }}"
        f"QMenu::separator {{ height: 1px; background: {tok.border_subtle}; margin: 4px 8px; }}"
        f"QMenu#RibbonFileMenu {{"
        f" background-color: {tok.bg_elevated}; border: 1px solid {brd};"
        f" border-top-left-radius: 0px; border-top-right-radius: {r_outer}px;"
        f" border-bottom-left-radius: {r_outer}px; border-bottom-right-radius: {r_outer}px;"
        f" padding: 5px 4px; icon-size: 24px 24px;"
        f"}}"
        f"QMenu#RibbonFileMenu::item {{"
        f" padding: 7px 18px 7px 12px; background-color: transparent; border: 1px solid transparent;"
        f" border-radius: {r_item}px; margin: 1px 4px; color: {tok.text_primary};"
        f"}}"
        f"QMenu#RibbonFileMenu::item:selected {{ background: {sel_bg}; border: 1px solid {sel_brd}; color: {tok.text_primary}; }}"
        f"QMenu#RibbonFileMenu::item:disabled {{ color: {tok.text_secondary}; }}"
        f"QMenu#RibbonFileMenu::icon {{ padding-left: 8px; }}"
        f"QMenu#RibbonFileMenu::separator {{ height: 1px; background: {tok.border_subtle}; margin: 4px 10px; }}"
    )


def build_aero_ribbon_qss(icon_check: str, arrow_drop_down: str) -> str:
    return (
            """
            RibbonToolbar {
                background: #E3EDF8;
            }
            QTabWidget#RibbonTabs {
                border: none;
                background: transparent;
            }
            QTabWidget#RibbonTabs > QTabBar {
                qproperty-drawBase: 0;
                border: none;
                background: transparent;
            }
            QTabWidget#RibbonTabs::pane {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #F4F8FD, stop:0.55 #EBF2FA, stop:1 #DDE8F5);
                border-top: 1px solid #9EB6CE;
                border-bottom: 1px solid #A8BDD4;
                border-left: none;
                border-right: none;
                top: -1px;
            }
            QTabWidget#RibbonTabs > QTabBar::tab {
                background: transparent;
                border: 1px solid transparent;
                border-bottom: none;
                border-top-left-radius: 3px;
                border-top-right-radius: 3px;
                padding: 3px 14px;
                margin-top: 2px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }
            QTabWidget#RibbonTabs > QTabBar::tab:hover {
                background: rgba(255, 255, 255, 140);
                border-color: #B2C7DE;
            }
            QTabWidget#RibbonTabs > QTabBar::tab:selected {
                background: #F4F8FD;
                border: 1px solid #9EB6CE;
                border-bottom: 1px solid #F4F8FD;
                margin-bottom: -1px;
                font-weight: 600;
            }
            QPushButton#CornerOptionsBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 2px 8px;
                margin-right: 6px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
            }
            QPushButton#CornerOptionsBtn:hover {
                background: #E4F0FC;
                border-color: #9CB8D6;
            }
            QFrame#RibbonGroupBox {
                border: none;
                border-right: 1px solid #C5D5E6;
                background: transparent;
            }
            QFrame#RibbonGroupBox QLabel {
                color: #55687C;
                font-size: 8pt;
                font-family: 'Segoe UI';
                border: none;
                background: transparent;
                padding-bottom: 1px;
            }
            QFrame#FaceCarouselContainer,
            QFrame#RibbonArrangeBox {
                background: #FFFFFF;
                border: 1px solid #ABBFD3;
                border-radius: 2px;
            }
            QPushButton#LargeRibbonBtn,
            QToolButton#LargeRibbonBtn,
            QToolButton#LargeRibbonToolBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 0px 1px 2px 1px;
                margin: 0px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8pt;
                text-align: center;
            }
            QPushButton#CompactRibbonBtn,
            QToolButton#CompactRibbonBtn,
            QToolButton#CompactRibbonToolBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 2px;
                padding: 1px 4px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                text-align: left;
            }
            QPushButton#LargeRibbonBtn:hover,
            QToolButton#LargeRibbonBtn:hover,
            QToolButton#LargeRibbonToolBtn:hover,
            QPushButton#CompactRibbonBtn:hover,
            QToolButton#CompactRibbonBtn:hover,
            QToolButton#CompactRibbonToolBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FFFDF5, stop:1 #FCE7A2);
                border: 1px solid #D9B152;
            }
            QPushButton#LargeRibbonBtn:pressed,
            QToolButton#LargeRibbonBtn:pressed,
            QPushButton#CompactRibbonBtn:pressed,
            QToolButton#CompactRibbonBtn:pressed,
            QToolButton#LargeRibbonToolBtn:pressed,
            QToolButton#CompactRibbonToolBtn:pressed {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FCE293, stop:1 #F7CE65);
                border: 1px solid #C28B10;
            }
            QPushButton#LargeRibbonBtn:checked,
            QToolButton#LargeRibbonBtn:checked,
            QToolButton#LargeRibbonToolBtn:checked,
            QPushButton#CompactRibbonBtn:checked,
            QToolButton#CompactRibbonBtn:checked,
            QToolButton#CompactRibbonToolBtn:checked {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #EAF4FD, stop:1 #BBDDF7);
                border: 1px solid #7DA2CE;
            }
            QPushButton#LargeRibbonBtn:checked:hover,
            QToolButton#LargeRibbonBtn:checked:hover,
            QToolButton#LargeRibbonToolBtn:checked:hover,
            QPushButton#CompactRibbonBtn:checked:hover,
            QToolButton#CompactRibbonBtn:checked:hover,
            QToolButton#CompactRibbonToolBtn:checked:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #F0F7FE, stop:1 #A8D3F5);
                border: 1px solid #6BA0D6;
            }
            QCheckBox {
                spacing: 4px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8pt;
            }
            QCheckBox::indicator {
                width: 12px;
                height: 12px;
                border: 1px solid #8E9CAE;
                border-radius: 1px;
                background: #FFFFFF;
            }
            QCheckBox::indicator:hover {
                border-color: #3399FF;
                background: #F0F7FE;
            }
            QCheckBox::indicator:checked {
                border-color: #2468A8;
                background: #E5F1FB;
                image: url({icon_check});
            }
            QToolButton#LargeRibbonToolBtn,
            QToolButton#LargeRibbonBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 0px 2px 1px 2px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8pt;
                text-align: center;
            }
            QToolButton#CompactRibbonBtn,
            QToolButton#CompactRibbonToolBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 2px;
                padding: 1px 4px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                text-align: left;
            }
            QToolButton#CompactRibbonToolBtn,
            QToolButton#CompactRibbonBtn[has_menu="true"] {
                padding: 1px 13px 1px 4px;
            }
            QToolButton#LargeRibbonToolBtn:hover,
            QToolButton#LargeRibbonBtn:hover,
            QToolButton#CompactRibbonToolBtn:hover,
            QToolButton#CompactRibbonBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FFFDF5, stop:1 #FCE7A2);
                border: 1px solid #D9B152;
            }
            QToolButton::menu-indicator,
            QToolButton#CompactRibbonBtn::menu-indicator,
            QToolButton#CompactRibbonToolBtn::menu-indicator {
                image: url({arrow_drop_down});
                width: 7px;
                height: 4px;
                subcontrol-position: center right;
                subcontrol-origin: padding;
                right: 3px;
                top: 1px;
            }
            QToolButton#LargeRibbonBtn::menu-indicator,
            QToolButton#LargeRibbonToolBtn::menu-indicator {
                image: none;
                width: 0px;
                height: 0px;
            }
            QWidget#SlideshowSplitContainer,
            QWidget#TagDescSplitContainer,
            QWidget#PhotoGroupingSplitContainer,
            QWidget#BadgesSplitContainer,
            QWidget#MosaicLayoutSplitContainer,
            QWidget#SaveCopySplitContainer {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
            }
            QToolButton#SlideshowTopBtn,
            QToolButton#TagDescTopBtn,
            QToolButton#PhotoGroupingTopBtn,
            QToolButton#BadgesTopBtn,
            QToolButton#MosaicLayoutTopBtn,
            QToolButton#SaveCopyTopBtn,
            QToolButton#MarkupSplitTopBtn {
                background: transparent;
                border: 1px solid transparent;
                border-top-left-radius: 3px;
                border-top-right-radius: 3px;
                border-bottom-left-radius: 0px;
                border-bottom-right-radius: 0px;
                padding: 1px;
            }
            QToolButton#SlideshowTopBtn:hover,
            QToolButton#TagDescTopBtn:hover,
            QToolButton#PhotoGroupingTopBtn:hover,
            QToolButton#BadgesTopBtn:hover,
            QToolButton#MosaicLayoutTopBtn:hover,
            QToolButton#SaveCopyTopBtn:hover,
            QToolButton#MarkupSplitTopBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FFFDF5, stop:1 #FCE7A2);
                border: 1px solid #D9B152;
            }
            QToolButton#SlideshowTopBtn:pressed,
            QToolButton#TagDescTopBtn:pressed,
            QToolButton#PhotoGroupingTopBtn:pressed,
            QToolButton#BadgesTopBtn:pressed,
            QToolButton#MosaicLayoutTopBtn:pressed,
            QToolButton#SaveCopyTopBtn:pressed,
            QToolButton#MarkupSplitTopBtn:pressed {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FCE293, stop:1 #F7CE65);
                border: 1px solid #C28B10;
            }
            QToolButton#PhotoGroupingTopBtn:checked,
            QToolButton#BadgesTopBtn:checked,
            QToolButton#MosaicLayoutTopBtn:checked,
            QToolButton#MarkupSplitTopBtn:checked {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #EAF3FD, stop:0.5 #D2E7FA, stop:1 #BBDDF7);
                border: 1px solid #7DA2CE;
            }
            QToolButton#PhotoGroupingTopBtn:checked:hover,
            QToolButton#BadgesTopBtn:checked:hover,
            QToolButton#MosaicLayoutTopBtn:checked:hover,
            QToolButton#MarkupSplitTopBtn:checked:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #F3F8FE, stop:0.5 #DCECFB, stop:1 #C7E3F9);
                border: 1px solid #5B8BC2;
            }
            QToolButton#SlideshowBottomBtn,
            QToolButton#TagDescBottomBtn,
            QToolButton#PhotoGroupingBottomBtn,
            QToolButton#BadgesBottomBtn,
            QToolButton#MosaicLayoutBottomBtn,
            QToolButton#SaveCopyBottomBtn,
            QToolButton#MarkupSplitBottomBtn {
                background: transparent;
                border: 1px solid transparent;
                border-top-left-radius: 0px;
                border-top-right-radius: 0px;
                border-bottom-left-radius: 3px;
                border-bottom-right-radius: 3px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8pt;
                text-align: center;
                padding: 0px 1px 1px 1px;
            }
            QToolButton#SlideshowBottomBtn:hover,
            QToolButton#TagDescBottomBtn:hover,
            QToolButton#PhotoGroupingBottomBtn:hover,
            QToolButton#BadgesBottomBtn:hover,
            QToolButton#MosaicLayoutBottomBtn:hover,
            QToolButton#SaveCopyBottomBtn:hover,
            QToolButton#MarkupSplitBottomBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FFFDF5, stop:1 #FCE7A2);
                border: 1px solid #D9B152;
            }
            QToolButton#SlideshowBottomBtn:pressed,
            QToolButton#TagDescBottomBtn:pressed,
            QToolButton#PhotoGroupingBottomBtn:pressed,
            QToolButton#BadgesBottomBtn:pressed,
            QToolButton#MosaicLayoutBottomBtn:pressed,
            QToolButton#MosaicLayoutBottomBtn:checked,
            QToolButton#SaveCopyBottomBtn:pressed,
            QToolButton#MarkupSplitBottomBtn:pressed {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FCE293, stop:1 #F7CE65);
                border: 1px solid #C28B10;
            }
            QToolButton#SlideshowBottomBtn::menu-indicator,
            QToolButton#TagDescBottomBtn::menu-indicator,
            QToolButton#PhotoGroupingBottomBtn::menu-indicator,
            QToolButton#BadgesBottomBtn::menu-indicator,
            QToolButton#MosaicLayoutBottomBtn::menu-indicator,
            QToolButton#SaveCopyBottomBtn::menu-indicator,
            QToolButton#MarkupSplitBottomBtn::menu-indicator {
                image: none;
                width: 0px;
                height: 0px;
            }
            QToolButton#CompactRibbonSplitBtn {
                background: transparent;
                border: none;
                padding: 0px;
            }
            QToolButton#CompactRibbonSplitBtn::menu-button {
                border: none;
                background: transparent;
                width: 13px;
            }
            QToolButton#CompactRibbonSplitBtn::menu-arrow {
                image: none;
                width: 0px;
                height: 0px;
            }
            QToolButton::menu-button {
                border: none;
                border-left: 1px solid transparent;
                background: transparent;
                width: 14px;
            }
            QToolButton::menu-button:hover {
                border-left: 1px solid #C4D5E8;
                background: rgba(255, 255, 255, 0.45);
            }
            QToolButton::menu-arrow {
                image: url({arrow_drop_down});
                width: 7px;
                height: 4px;
            }
            QPushButton#RibbonModeToggleBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 2px;
                padding: 1px 4px;
                color: #33557A;
                font-family: 'Segoe UI';
                font-size: 8pt;
                text-align: left;
            }
            QPushButton#RibbonModeToggleBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FFFDF5, stop:1 #FCE7A2);
                border: 1px solid #D9B152;
            }
            QPushButton#RibbonModeToggleBtn:checked {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #EAF3FD, stop:0.5 #D2E7FA, stop:1 #BBDDF7);
                border: 1px solid #7DA2CE;
                font-weight: 600;
                color: #1E395B;
            }
            QFrame#SearchScopeBar {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #F7FAFE, stop:1 #EAF1F9);
                border-bottom: 1px solid #C5D5E6;
            }
            QLineEdit#ScopeSearchInput {
                background: #FFFFFF;
                border: 1px solid #9CB4CC;
                border-radius: 2px;
                padding: 1px 6px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                color: #1E395B;
            }
            QLineEdit#ScopeSearchInput:focus {
                border: 1px solid #3380CC;
            }
            QWidget#RibbonBelowQAT {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F4F8FC, stop:1 #E4ECF5);
                border-bottom: 1px solid #C4D3E3;
            }
            QToolButton#QATCircleBtn {
                border: none;
                border-radius: 11px;
                background: transparent;
                padding: 0px;
            }
            QToolButton#QATCircleBtn:hover {
                background: rgba(255, 255, 255, 160);
            }
            QToolButton#QATCircleBtn:pressed {
                background: rgba(0, 100, 200, 50);
            }
            QToolButton#QATBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 1px;
            }
            QToolButton#QATBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FDFEFE, stop:1 #E5F1FC);
                border: 1px solid #A8C8E8;
            }
            QToolButton#QATBtn:disabled {
                opacity: 0.35;
            }
            QToolButton#QATBtn::menu-indicator {
                image: none;
                width: 0px;
                height: 0px;
            }
            QPushButton#RibbonFileBtn {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2A79C6, stop:1 #175B9E);
                color: #FFFFFF;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: bold;
                border: 1px solid #104C85;
                border-top-left-radius: 3px;
                border-top-right-radius: 3px;
                padding: 3px 14px;
                margin-left: 2px;
                margin-right: 4px;
            }
            QPushButton#RibbonFileBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3B8BD8, stop:1 #1C67B0);
            }
            QPushButton#RibbonFileBtn::menu-indicator {
                image: none;
                width: 0px;
            }
            QWidget#RibbonTopHeader {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F0F6FC, stop:0.5 #E1EDF9, stop:1 #D2E4F6);
                border-bottom: none;
            }
            QLabel#RibbonAppTitle {
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                font-weight: 500;
                margin-left: 4px;
            }
            QFrame#RibbonHeaderDiv {
                background: #B6CEE8;
                border: none;
            }
            QPushButton#WinMinBtn, QPushButton#WinMaxBtn {
                border: none;
                background: transparent;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }
            QPushButton#WinMinBtn:hover, QPushButton#WinMaxBtn:hover {
                background: #CFE3F7;
            }
            QPushButton#WinMinBtn:pressed, QPushButton#WinMaxBtn:pressed {
                background: #B8D6F2;
            }
            QPushButton#WinCloseBtn {
                border: none;
                background: transparent;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 9.5pt;
            }
            QPushButton#WinCloseBtn:hover {
                background: #E81123;
                color: #FFFFFF;
            }
            QPushButton#WinCloseBtn:pressed {
                background: #C42B1C;
                color: #FFFFFF;
            }
            """.replace("{icon_check}", icon_check).replace("{arrow_drop_down}", arrow_drop_down)
    )


def build_dark_ribbon_qss(icon_check: str, arrow_drop_down: str, extra_qss: str = "") -> str:
    return (
            """
            RibbonToolbar {
                background: #1F242D;
            }
            QTabWidget#RibbonTabs {
                border: none;
                background: transparent;
            }
            QTabWidget#RibbonTabs > QTabBar {
                qproperty-drawBase: 0;
                border: none;
                background: transparent;
            }
            QTabWidget#RibbonTabs::pane {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #20242B, stop:0.55 #1B1E24, stop:1 #16191E);
                border-top: 1px solid #333A45;
                border-bottom: 1px solid #2D333D;
                border-left: none;
                border-right: none;
                top: -1px;
            }
            QTabWidget#RibbonTabs > QTabBar::tab {
                background: transparent;
                border: 1px solid transparent;
                border-bottom: none;
                border-top-left-radius: 3px;
                border-top-right-radius: 3px;
                padding: 3px 14px;
                margin-top: 2px;
                color: #D8E0EA;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }
            QTabWidget#RibbonTabs > QTabBar::tab:hover {
                background: #282E38;
                border-color: #3E4756;
                color: #FFFFFF;
            }
            QTabWidget#RibbonTabs > QTabBar::tab:selected {
                background: #20242B;
                border: 1px solid #3E4756;
                border-bottom: 1px solid #20242B;
                margin-bottom: -1px;
                color: #60A5FA;
                font-weight: 600;
            }
            QPushButton#CornerOptionsBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 2px 8px;
                margin-right: 6px;
                color: #D8E0EA;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
            }
            QPushButton#CornerOptionsBtn:hover {
                background: #2A313C;
                border-color: #475569;
            }
            QFrame#RibbonGroupBox {
                border: none;
                border-right: 1px solid #2E3440;
                background: transparent;
            }
            QFrame#RibbonGroupBox QLabel {
                color: #94A3B8;
                font-size: 8pt;
                font-family: 'Segoe UI';
                border: none;
                background: transparent;
                padding-bottom: 1px;
            }
            QFrame#FaceCarouselContainer,
            QFrame#RibbonArrangeBox {
                background: #14171C;
                border: 1px solid #3B4252;
                border-radius: 2px;
            }
            QPushButton#LargeRibbonBtn,
            QToolButton#LargeRibbonBtn,
            QToolButton#LargeRibbonToolBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 0px 1px 2px 1px;
                margin: 0px;
                color: #E2E8F0;
                font-family: 'Segoe UI';
                font-size: 8pt;
                text-align: center;
            }
            QPushButton#CompactRibbonBtn,
            QToolButton#CompactRibbonBtn,
            QToolButton#CompactRibbonToolBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 2px;
                padding: 1px 4px;
                color: #E2E8F0;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                text-align: left;
            }
            QToolButton#CompactRibbonToolBtn,
            QToolButton#CompactRibbonBtn[has_menu="true"] {
                padding: 1px 13px 1px 4px;
            }
            QPushButton#LargeRibbonBtn:disabled,
            QToolButton#LargeRibbonBtn:disabled,
            QPushButton#CompactRibbonBtn:disabled,
            QToolButton#CompactRibbonBtn:disabled,
            QToolButton#LargeRibbonToolBtn:disabled,
            QToolButton#CompactRibbonToolBtn:disabled {
                color: #64748B;
            }
            QPushButton#LargeRibbonBtn:hover,
            QToolButton#LargeRibbonBtn:hover,
            QToolButton#LargeRibbonToolBtn:hover,
            QPushButton#CompactRibbonBtn:hover,
            QToolButton#CompactRibbonBtn:hover,
            QToolButton#CompactRibbonToolBtn:hover {
                background: #2A323D;
                border: 1px solid #475569;
                color: #FFFFFF;
            }
            QPushButton#LargeRibbonBtn:pressed,
            QToolButton#LargeRibbonBtn:pressed,
            QPushButton#CompactRibbonBtn:pressed,
            QToolButton#CompactRibbonBtn:pressed,
            QToolButton#LargeRibbonToolBtn:pressed,
            QToolButton#CompactRibbonToolBtn:pressed {
                background: #1E293B;
                border: 1px solid #3B82F6;
            }
            QPushButton#LargeRibbonBtn:checked,
            QToolButton#LargeRibbonBtn:checked,
            QPushButton#CompactRibbonBtn:checked,
            QToolButton#CompactRibbonBtn:checked,
            QToolButton#CompactRibbonToolBtn:checked {
                background: #1E3A5F;
                border: 1px solid #2F5D99;
                color: #FFFFFF;
            }
            QCheckBox {
                spacing: 4px;
                color: #E2E8F0;
                font-family: 'Segoe UI';
                font-size: 8pt;
            }
            QCheckBox::indicator {
                width: 12px;
                height: 12px;
                border: 1px solid #64748B;
                border-radius: 1px;
                background: #1E2228;
            }
            QCheckBox::indicator:hover {
                border-color: #60A5FA;
                background: #262B33;
            }
            QCheckBox::indicator:checked {
                border-color: #3B82F6;
                background: #2563EB;
                image: url({icon_check});
            }
            QToolButton::menu-indicator,
            QToolButton#CompactRibbonBtn::menu-indicator,
            QToolButton#CompactRibbonToolBtn::menu-indicator {
                image: url({arrow_drop_down});
                width: 7px;
                height: 4px;
                subcontrol-position: center right;
                subcontrol-origin: padding;
                right: 3px;
                top: 1px;
            }
            QToolButton#LargeRibbonBtn::menu-indicator,
            QToolButton#LargeRibbonToolBtn::menu-indicator {
                image: none;
                width: 0px;
                height: 0px;
            }
            QWidget#SlideshowSplitContainer,
            QWidget#TagDescSplitContainer,
            QWidget#PhotoGroupingSplitContainer,
            QWidget#BadgesSplitContainer,
            QWidget#MosaicLayoutSplitContainer,
            QWidget#SaveCopySplitContainer {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
            }
            QToolButton#SlideshowTopBtn,
            QToolButton#TagDescTopBtn,
            QToolButton#PhotoGroupingTopBtn,
            QToolButton#BadgesTopBtn,
            QToolButton#MosaicLayoutTopBtn,
            QToolButton#SaveCopyTopBtn,
            QToolButton#MarkupSplitTopBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 1px;
            }
            QToolButton#SlideshowTopBtn:hover,
            QToolButton#SlideshowBottomBtn:hover,
            QToolButton#TagDescTopBtn:hover,
            QToolButton#TagDescBottomBtn:hover,
            QToolButton#PhotoGroupingTopBtn:hover,
            QToolButton#PhotoGroupingBottomBtn:hover,
            QToolButton#BadgesTopBtn:hover,
            QToolButton#BadgesBottomBtn:hover,
            QToolButton#MosaicLayoutTopBtn:hover,
            QToolButton#MosaicLayoutBottomBtn:hover,
            QToolButton#SaveCopyTopBtn:hover,
            QToolButton#SaveCopyBottomBtn:hover,
            QToolButton#MarkupSplitTopBtn:hover,
            QToolButton#MarkupSplitBottomBtn:hover {
                background: #2A323D;
                border: 1px solid #475569;
            }
            QToolButton#PhotoGroupingTopBtn:checked,
            QToolButton#BadgesTopBtn:checked,
            QToolButton#MosaicLayoutTopBtn:checked,
            QToolButton#MosaicLayoutBottomBtn:checked,
            QToolButton#MarkupSplitTopBtn:checked {
                background: #2A3A50;
                border: 1px solid #60A5FA;
            }
            QToolButton#SlideshowBottomBtn,
            QToolButton#TagDescBottomBtn,
            QToolButton#PhotoGroupingBottomBtn,
            QToolButton#BadgesBottomBtn,
            QToolButton#MosaicLayoutBottomBtn,
            QToolButton#SaveCopyBottomBtn,
            QToolButton#MarkupSplitBottomBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                color: #E2E8F0;
                font-family: 'Segoe UI';
                font-size: 8pt;
                text-align: center;
                padding: 0px 1px 1px 1px;
            }
            QToolButton#SlideshowBottomBtn::menu-indicator,
            QToolButton#TagDescBottomBtn::menu-indicator,
            QToolButton#PhotoGroupingBottomBtn::menu-indicator,
            QToolButton#BadgesBottomBtn::menu-indicator,
            QToolButton#MosaicLayoutBottomBtn::menu-indicator,
            QToolButton#SaveCopyBottomBtn::menu-indicator,
            QToolButton#MarkupSplitBottomBtn::menu-indicator {
                image: none;
                width: 0px;
                height: 0px;
            }
            QToolButton#CompactRibbonSplitBtn {
                background: transparent;
                border: none;
                padding: 0px;
            }
            QToolButton#CompactRibbonSplitBtn::menu-button {
                border: none;
                background: transparent;
                width: 13px;
            }
            QToolButton#CompactRibbonSplitBtn::menu-arrow {
                image: none;
                width: 0px;
                height: 0px;
            }
            QToolButton::menu-button {
                border: none;
                border-left: 1px solid transparent;
                background: transparent;
                width: 14px;
            }
            QToolButton::menu-button:hover {
                border-left: 1px solid #333A45;
                background: rgba(255, 255, 255, 0.1);
            }
            QToolButton::menu-arrow {
                image: url({arrow_drop_down});
                width: 7px;
                height: 4px;
            }
            QPushButton#RibbonModeToggleBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 2px;
                padding: 1px 4px;
                color: #CBD5E1;
                font-family: 'Segoe UI';
                font-size: 8pt;
                text-align: left;
            }
            QPushButton#RibbonModeToggleBtn:hover {
                background: #2A323D;
                border: 1px solid #475569;
            }
            QPushButton#RibbonModeToggleBtn:checked {
                background: #1E3A5F;
                border: 1px solid #3B82F6;
                font-weight: 600;
                color: #FFFFFF;
            }
            QFrame#SearchScopeBar {
                background: #1A1D23;
                border-bottom: 1px solid #2E3440;
            }
            QLineEdit#ScopeSearchInput {
                background: #14161A;
                border: 1px solid #3E4756;
                border-radius: 2px;
                padding: 1px 6px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                color: #F1F5F9;
            }
            QLineEdit#ScopeSearchInput:focus {
                border: 1px solid #3B82F6;
            }
            QWidget#RibbonBelowQAT {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1C2026, stop:1 #16191E);
                border-bottom: 1px solid #2D333D;
            }
            QToolButton#QATCircleBtn {
                border: none;
                border-radius: 11px;
                background: transparent;
                padding: 0px;
            }
            QToolButton#QATCircleBtn:hover {
                background: rgba(255, 255, 255, 35);
            }
            QToolButton#QATBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 1px;
            }
            QToolButton#QATBtn:hover {
                background: #2A323D;
                border: 1px solid #475569;
            }
            QToolButton#QATBtn::menu-indicator {
                image: none;
                width: 0px;
                height: 0px;
            }
            QPushButton#RibbonFileBtn {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2563EB, stop:1 #1D4ED8);
                color: #FFFFFF;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: bold;
                border: 1px solid #1E40AF;
                border-top-left-radius: 3px;
                border-top-right-radius: 3px;
                padding: 3px 14px;
                margin-left: 2px;
                margin-right: 4px;
            }
            QPushButton#RibbonFileBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3B82F6, stop:1 #2563EB);
            }
            QPushButton#RibbonFileBtn::menu-indicator {
                image: none;
                width: 0px;
            }
            QWidget#RibbonTopHeader {
                background: #1B1E24;
                border-bottom: none;
            }
            QLabel#RibbonAppTitle {
                color: #94A3B8;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                font-weight: 500;
                margin-left: 4px;
            }
            QFrame#RibbonHeaderDiv {
                background: #333A45;
                border: none;
            }
            QPushButton#WinMinBtn, QPushButton#WinMaxBtn {
                border: none;
                background: transparent;
                color: #CBD5E1;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }
            QPushButton#WinMinBtn:hover, QPushButton#WinMaxBtn:hover {
                background: #2E3642;
            }
            QPushButton#WinMinBtn:pressed, QPushButton#WinMaxBtn:pressed {
                background: #3B4452;
            }
            QPushButton#WinCloseBtn {
                border: none;
                background: transparent;
                color: #CBD5E1;
                font-family: 'Segoe UI';
                font-size: 9.5pt;
            }
            QPushButton#WinCloseBtn:hover {
                background: #E81123;
                color: #FFFFFF;
            }
            QPushButton#WinCloseBtn:pressed {
                background: #C42B1C;
                color: #FFFFFF;
            }
            """.replace("{icon_check}", icon_check).replace("{arrow_drop_down}", arrow_drop_down)
            + extra_qss
    )


def build_fluent_ribbon_qss(arrow_drop_down: str) -> str:
    return (
            """
            QWidget#RibbonTopHeader {
                background: #F3F4F6;
                border-bottom: none;
            }
            QLabel#RibbonAppTitle {
                color: #374151;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                font-weight: 500;
                margin-left: 4px;
            }
            QFrame#RibbonHeaderDiv {
                background: #E5E7EB;
                border: none;
            }
            QPushButton#WinMinBtn, QPushButton#WinMaxBtn {
                border: none;
                background: transparent;
                color: #1F2937;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }
            QPushButton#WinMinBtn:hover, QPushButton#WinMaxBtn:hover {
                background: #E5E7EB;
            }
            QPushButton#WinMinBtn:pressed, QPushButton#WinMaxBtn:pressed {
                background: #D1D5DB;
            }
            QPushButton#WinCloseBtn {
                border: none;
                background: transparent;
                color: #1F2937;
                font-family: 'Segoe UI';
                font-size: 9.5pt;
            }
            QPushButton#WinCloseBtn:hover {
                background: #E81123;
                color: #FFFFFF;
            }
            QPushButton#WinCloseBtn:pressed {
                background: #C42B1C;
                color: #FFFFFF;
            }
            RibbonToolbar {
                background: #F3F4F6;
            }
            QTabWidget#RibbonTabs {
                border: none;
                background: transparent;
            }
            QTabWidget#RibbonTabs > QTabBar {
                qproperty-drawBase: 0;
                border: none;
                background: transparent;
            }
            QTabWidget#RibbonTabs::pane {
                background: #FFFFFF;
                border-top: 1px solid #E5E7EB;
                border-bottom: 1px solid #E5E7EB;
                border-left: none;
                border-right: none;
                top: -1px;
            }
            QTabWidget#RibbonTabs > QTabBar::tab {
                background: transparent;
                border: none;
                padding: 4px 14px;
                margin-top: 2px;
                margin-bottom: 0px;
                color: #4B5563;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: 500;
            }
            QTabWidget#RibbonTabs > QTabBar::tab:hover {
                background: #F3F4F6;
                border-radius: 4px;
                color: #111827;
            }
            QTabWidget#RibbonTabs > QTabBar::tab:selected {
                background: #FFFFFF;
                border: none;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                border-bottom-left-radius: 0px;
                border-bottom-right-radius: 0px;
                color: #0F6CBD;
                font-weight: 600;
            }
            QTabWidget#RibbonTabs > QTabBar::tab:selected:hover {
                background: #FFFFFF;
                border: none;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                border-bottom-left-radius: 0px;
                border-bottom-right-radius: 0px;
            }
            QPushButton#RibbonFileBtn {
                background: #0F6CBD;
                color: #FFFFFF;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: 600;
                border: 1px solid #0F6CBD;
                border-radius: 4px;
                padding: 3px 14px;
                margin-left: 2px;
                margin-right: 4px;
                margin-top: 1px;
            }
            QPushButton#RibbonFileBtn:hover {
                background: #115EA3;
                border-color: #115EA3;
            }
            QPushButton#RibbonFileBtn::menu-indicator {
                image: none;
                width: 0px;
            }
            QFrame#RibbonGroupBox {
                border: none;
                border-right: 1px solid #E5E7EB;
                background: transparent;
            }
            QFrame#RibbonGroupBox QLabel {
                color: #6B7280;
                font-size: 8pt;
                font-family: 'Segoe UI';
                border: none;
                background: transparent;
                padding-bottom: 1px;
            }
            QFrame#FaceCarouselContainer,
            QFrame#RibbonArrangeBox {
                background: #FFFFFF;
                border: 1px solid #E5E7EB;
                border-radius: 4px;
            }
            QFrame#FaceCarouselContainer QToolButton {
                border: 1px solid #E5E7EB;
                border-radius: 3px;
                background: transparent;
                padding: 0px;
            }
            QFrame#FaceCarouselContainer QToolButton:hover {
                border: 1px solid #0F6CBD;
                background: #EFF6FF;
            }
            QPushButton#LargeRibbonBtn,
            QToolButton#LargeRibbonBtn,
            QToolButton#LargeRibbonToolBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 0px 1px 2px 1px;
                margin: 0px;
                color: #1F2937;
                font-family: 'Segoe UI';
                font-size: 8pt;
                text-align: center;
            }
            QPushButton#LargeRibbonBtn:hover,
            QToolButton#LargeRibbonBtn:hover,
            QToolButton#LargeRibbonToolBtn:hover {
                background: #E5E7EB;
                border: 1px solid #D1D5DB;
                color: #111827;
            }
            QPushButton#LargeRibbonBtn:pressed,
            QToolButton#LargeRibbonBtn:pressed,
            QToolButton#LargeRibbonToolBtn:pressed {
                background: #D1D5DB;
                border: 1px solid #9CA3AF;
            }
            QPushButton#LargeRibbonBtn:checked,
            QToolButton#LargeRibbonBtn:checked,
            QToolButton#LargeRibbonToolBtn:checked {
                background: #EFF6FF;
                border: 1px solid #BFDBFE;
                color: #0F6CBD;
            }
            QPushButton#LargeRibbonBtn:checked:hover,
            QToolButton#LargeRibbonBtn:checked:hover,
            QToolButton#LargeRibbonToolBtn:checked:hover {
                background: #DBEAFE;
                border: 1px solid #93C5FD;
                color: #0F6CBD;
            }
            QPushButton#LargeRibbonBtn:disabled,
            QToolButton#LargeRibbonBtn:disabled,
            QToolButton#LargeRibbonToolBtn:disabled {
                color: #9CA3AF;
            }
            QPushButton#CompactRibbonBtn,
            QToolButton#CompactRibbonBtn,
            QToolButton#CompactRibbonToolBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 1px 4px;
                color: #1F2937;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                text-align: left;
            }
            QPushButton#RibbonModeToggleBtn,
            QToolButton#RibbonModeToggleBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 0px 4px 1px 4px;
                color: #1F2937;
                font-family: 'Segoe UI';
                font-size: 8pt;
                text-align: left;
            }
            QPushButton#CompactRibbonBtn:hover,
            QToolButton#CompactRibbonBtn:hover,
            QToolButton#CompactRibbonToolBtn:hover,
            QPushButton#RibbonModeToggleBtn:hover,
            QToolButton#RibbonModeToggleBtn:hover {
                background: #E5E7EB;
                border: 1px solid #D1D5DB;
                color: #111827;
            }
            QPushButton#CompactRibbonBtn:pressed,
            QToolButton#CompactRibbonBtn:pressed,
            QToolButton#CompactRibbonToolBtn:pressed,
            QPushButton#RibbonModeToggleBtn:pressed,
            QToolButton#RibbonModeToggleBtn:pressed {
                background: #D1D5DB;
                border: 1px solid #9CA3AF;
            }
            QPushButton#CompactRibbonBtn:checked,
            QToolButton#CompactRibbonBtn:checked,
            QToolButton#CompactRibbonToolBtn:checked,
            QPushButton#RibbonModeToggleBtn:checked,
            QToolButton#RibbonModeToggleBtn:checked {
                background: #EFF6FF;
                border: 1px solid #BFDBFE;
                color: #0F6CBD;
                font-weight: 600;
            }
            QPushButton#CompactRibbonBtn:checked:hover,
            QToolButton#CompactRibbonBtn:checked:hover,
            QToolButton#CompactRibbonToolBtn:checked:hover,
            QPushButton#RibbonModeToggleBtn:checked:hover,
            QToolButton#RibbonModeToggleBtn:checked:hover {
                background: #DBEAFE;
                border: 1px solid #93C5FD;
                color: #0F6CBD;
            }
            QPushButton#CompactRibbonBtn:disabled,
            QToolButton#CompactRibbonBtn:disabled,
            QToolButton#CompactRibbonToolBtn:disabled,
            QPushButton#RibbonModeToggleBtn:disabled,
            QToolButton#RibbonModeToggleBtn:disabled {
                color: #9CA3AF;
            }
            QToolButton#CompactRibbonBtn[has_menu="true"],
            QToolButton#CompactRibbonToolBtn[has_menu="true"] {
                padding: 1px 13px 1px 4px;
            }
            QToolButton#CompactRibbonBtn::menu-indicator,
            QToolButton#CompactRibbonToolBtn::menu-indicator {
                image: url({arrow_drop_down});
                width: 7px;
                height: 4px;
                subcontrol-position: center right;
                subcontrol-origin: padding;
                right: 3px;
                top: 1px;
            }
            QToolButton#LargeRibbonBtn::menu-indicator,
            QToolButton#LargeRibbonToolBtn::menu-indicator {
                image: none;
                width: 0px;
                height: 0px;
            }
            QWidget#TagDescSplitContainer,
            QWidget#PhotoGroupingSplitContainer,
            QWidget#BadgesSplitContainer,
            QWidget#SlideshowSplitContainer,
            QWidget#MosaicLayoutSplitContainer,
            QWidget#SaveCopySplitContainer {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 4px;
            }
            QToolButton#SlideshowTopBtn,
            QToolButton#TagDescTopBtn,
            QToolButton#PhotoGroupingTopBtn,
            QToolButton#BadgesTopBtn,
            QToolButton#MosaicLayoutTopBtn,
            QToolButton#SaveCopyTopBtn,
            QToolButton#MarkupSplitTopBtn {
                background: transparent;
                border: 1px solid transparent;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                border-bottom-left-radius: 0px;
                border-bottom-right-radius: 0px;
                padding: 1px;
            }
            QToolButton#SlideshowTopBtn:hover,
            QToolButton#TagDescTopBtn:hover,
            QToolButton#PhotoGroupingTopBtn:hover,
            QToolButton#BadgesTopBtn:hover,
            QToolButton#MosaicLayoutTopBtn:hover,
            QToolButton#SaveCopyTopBtn:hover,
            QToolButton#MarkupSplitTopBtn:hover {
                background: #E5E7EB;
                border: 1px solid #D1D5DB;
            }
            QToolButton#SlideshowTopBtn:pressed,
            QToolButton#TagDescTopBtn:pressed,
            QToolButton#PhotoGroupingTopBtn:pressed,
            QToolButton#BadgesTopBtn:pressed,
            QToolButton#MosaicLayoutTopBtn:pressed,
            QToolButton#SaveCopyTopBtn:pressed,
            QToolButton#MarkupSplitTopBtn:pressed {
                background: #D1D5DB;
                border: 1px solid #9CA3AF;
            }
            QToolButton#PhotoGroupingTopBtn:checked,
            QToolButton#BadgesTopBtn:checked,
            QToolButton#MosaicLayoutTopBtn:checked,
            QToolButton#MosaicLayoutBottomBtn:checked,
            QToolButton#MarkupSplitTopBtn:checked {
                background: #EFF6FF;
                border: 1px solid #BFDBFE;
                color: #0F6CBD;
            }
            QToolButton#PhotoGroupingTopBtn:checked:hover,
            QToolButton#BadgesTopBtn:checked:hover,
            QToolButton#MosaicLayoutTopBtn:checked:hover,
            QToolButton#MosaicLayoutBottomBtn:checked:hover {
                background: #DBEAFE;
                border: 1px solid #93C5FD;
                color: #0F6CBD;
            }
            QToolButton#SlideshowBottomBtn,
            QToolButton#TagDescBottomBtn,
            QToolButton#PhotoGroupingBottomBtn,
            QToolButton#BadgesBottomBtn,
            QToolButton#MosaicLayoutBottomBtn,
            QToolButton#SaveCopyBottomBtn,
            QToolButton#MarkupSplitBottomBtn {
                background: transparent;
                border: 1px solid transparent;
                border-top-left-radius: 0px;
                border-top-right-radius: 0px;
                border-bottom-left-radius: 4px;
                border-bottom-right-radius: 4px;
                color: #1F2937;
                font-family: 'Segoe UI';
                font-size: 8pt;
                text-align: center;
                padding: 0px 1px 1px 1px;
            }
            QToolButton#SlideshowBottomBtn:hover,
            QToolButton#TagDescBottomBtn:hover,
            QToolButton#PhotoGroupingBottomBtn:hover,
            QToolButton#BadgesBottomBtn:hover,
            QToolButton#MosaicLayoutBottomBtn:hover,
            QToolButton#SaveCopyBottomBtn:hover,
            QToolButton#MarkupSplitBottomBtn:hover {
                background: #E5E7EB;
                border: 1px solid #D1D5DB;
            }
            QToolButton#SlideshowBottomBtn:pressed,
            QToolButton#TagDescBottomBtn:pressed,
            QToolButton#PhotoGroupingBottomBtn:pressed,
            QToolButton#BadgesBottomBtn:pressed,
            QToolButton#MosaicLayoutBottomBtn:pressed,
            QToolButton#SaveCopyBottomBtn:pressed {
                background: #D1D5DB;
                border: 1px solid #9CA3AF;
            }
            QToolButton#SlideshowBottomBtn::menu-indicator,
            QToolButton#TagDescBottomBtn::menu-indicator,
            QToolButton#PhotoGroupingBottomBtn::menu-indicator,
            QToolButton#BadgesBottomBtn::menu-indicator,
            QToolButton#MosaicLayoutBottomBtn::menu-indicator,
            QToolButton#SaveCopyBottomBtn::menu-indicator,
            QToolButton#MarkupSplitBottomBtn::menu-indicator {
                image: none;
                width: 0px;
                height: 0px;
            }
            QToolButton#CompactRibbonSplitBtn {
                background: transparent;
                border: none;
                padding: 0px;
            }
            QToolButton#CompactRibbonSplitBtn::menu-button {
                border: none;
                background: transparent;
                width: 13px;
            }
            QToolButton#CompactRibbonSplitBtn::menu-arrow {
                image: none;
                width: 0px;
                height: 0px;
            }
            QToolButton::menu-button {
                border: none;
                border-left: 1px solid transparent;
                background: transparent;
                width: 14px;
            }
            QToolButton::menu-button:hover {
                border-left: 1px solid #D1D5DB;
                background: #E5E7EB;
            }
            QToolButton::menu-arrow {
                image: url({arrow_drop_down});
                width: 7px;
                height: 4px;
            }
            QToolButton#QATCircleBtn,
            QToolButton#QATBtn {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 1px;
            }
            QToolButton#QATCircleBtn:hover,
            QToolButton#QATBtn:hover {
                background: #E5E7EB;
                border: 1px solid #D1D5DB;
            }
            QToolButton#QATCircleBtn:pressed,
            QToolButton#QATBtn:pressed {
                background: #D1D5DB;
            }
            QToolButton#QATBtn:disabled,
            QToolButton#QATCircleBtn:disabled {
                opacity: 0.35;
            }
            QToolButton#QATBtn::menu-indicator {
                image: none;
                width: 0px;
                height: 0px;
            }
            QFrame#SearchScopeBar,
            QWidget#RibbonBelowQAT {
                background: #F9FAFB;
                border-bottom: 1px solid #E5E7EB;
            }
            """.replace("{arrow_drop_down}", arrow_drop_down)
    )


def build_dark_modern_extra_qss() -> str:
    return (
        "\nQWidget#RibbonTopHeader { background: #14171C; border-bottom: none; }"
        + "\nRibbonToolbar { background: #14171C; }"
        + "\nQTabWidget#RibbonTabs::pane { background: #181B20; border-top: 1px solid #2D3542; border-bottom: 1px solid #2D3542; border-left: none; border-right: none; top: -1px; }"
        + "\nQTabWidget#RibbonTabs > QTabBar::tab { background: transparent; border: none; padding: 4px 14px; margin-top: 2px; margin-bottom: 0px; color: #94A3B8; font-weight: 500; }"
        + "\nQTabWidget#RibbonTabs > QTabBar::tab:hover { background: #1F242D; border: none; border-radius: 4px; color: #F1F5F9; }"
        + "\nQTabWidget#RibbonTabs > QTabBar::tab:selected { background: #181B20; border: none; border-top-left-radius: 4px; border-top-right-radius: 4px; border-bottom-left-radius: 0px; border-bottom-right-radius: 0px; color: #60A5FA; font-weight: 600; }"
        + "\nQTabWidget#RibbonTabs > QTabBar::tab:selected:hover { background: #181B20; border: none; color: #93C5FD; }"
        + "\nQToolButton#LargeRibbonBtn, QToolButton#CompactRibbonBtn, QToolButton#CompactRibbonToolBtn { border-radius: 6px; }"
        + "\nQToolButton#LargeRibbonBtn:hover, QToolButton#CompactRibbonBtn:hover, QToolButton#CompactRibbonToolBtn:hover { background: #2A303C; border: 1px solid #3B4659; }"
    )


def build_corner_button_qss(is_dark: bool) -> tuple[str, str]:
    fg_hex = "#E2E8F0" if is_dark else "#334155"
    hover_bg = "rgba(148, 163, 184, 48)" if is_dark else "#D9E8F7"
    hover_bd = "rgba(148, 163, 184, 110)" if is_dark else "#AFC8E2"
    qss = (
        f"QPushButton {{ background: transparent; border: 1px solid transparent; "
        f"color: {fg_hex}; font-size: 8pt; border-radius: 3px; padding: 0px; }} "
        f"QPushButton:hover {{ background: {hover_bg}; border: 1px solid {hover_bd}; }}"
    )
    return qss, fg_hex


def build_update_badge_qss(theme_name: str = "wlpg_aero") -> str:
    """Calm tinted emerald notice style for the ribbon corner update button."""
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(theme_name)
    if tok.is_dark:
        bg = "rgba(16, 185, 129, 0.14)"
        hover_bg = "rgba(16, 185, 129, 0.24)"
        pressed_bg = "rgba(16, 185, 129, 0.30)"
        bd = "rgba(52, 211, 153, 0.45)"
        hover_bd = "rgba(52, 211, 153, 0.70)"
        pressed_bd = "rgba(52, 211, 153, 0.80)"
        fg = "#A7F3D0"
    else:
        bg = "rgba(16, 185, 129, 0.11)"
        hover_bg = "rgba(16, 185, 129, 0.19)"
        pressed_bg = "rgba(16, 185, 129, 0.25)"
        bd = "rgba(5, 150, 105, 0.38)"
        hover_bd = "rgba(5, 150, 105, 0.60)"
        pressed_bd = "rgba(5, 150, 105, 0.70)"
        fg = "#065F46"
    return (
        f"QPushButton#RibbonUpdateBadge {{ background: {bg}; color: {fg}; border: 1px solid {bd}; "
        f"border-radius: 5px; padding: 0px 8px; margin: 0px; font-family: 'Segoe UI'; "
        f"font-size: 8pt; font-weight: 600; }} "
        f"QPushButton#RibbonUpdateBadge:hover {{ background: {hover_bg}; color: {fg}; border: 1px solid {hover_bd}; }} "
        f"QPushButton#RibbonUpdateBadge:pressed {{ background: {pressed_bg}; color: {fg}; border: 1px solid {pressed_bd}; }}"
    )


def build_exit_immersive_qss(is_dark: bool, theme_mode: str = "wlpg_aero") -> str:
        if is_dark:
            return (
                """
                QPushButton {
                    border: 1px solid #3E4756;
                    border-radius: 3px;
                    background: #262C36;
                    color: #E2E8F0;
                    font-family: 'Segoe UI';
                    font-size: 8pt;
                    font-weight: 600;
                    padding: 1px 8px;
                }
                QPushButton:hover {
                    border: 1px solid #60A5FA;
                    background: #334155;
                    color: #FFFFFF;
                }
                QPushButton:pressed {
                    background: #1E3A5F;
                    border: 1px solid #3B82F6;
                    color: #FFFFFF;
                }
                """
            )
        elif theme_mode == "modern":
            return (
                """
                QPushButton {
                    border: 1px solid #CBD5E1;
                    border-radius: 3px;
                    background: #FFFFFF;
                    color: #0F172A;
                    font-family: 'Segoe UI';
                    font-size: 8pt;
                    font-weight: 600;
                    padding: 1px 8px;
                }
                QPushButton:hover {
                    border: 1px solid #0F6CBD;
                    background: #EEF4FA;
                }
                QPushButton:pressed {
                    background: #D9E9F7;
                    border: 1px solid #0B5394;
                }
                """
            )
        else:
            return (
                """
                QPushButton {
                    border: 1px solid #70A6E8;
                    border-radius: 3px;
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:0.4 #E8F1FC, stop:1 #D2E4F8);
                    color: #1E395B;
                    font-family: 'Segoe UI';
                    font-size: 8pt;
                    font-weight: 600;
                    padding: 1px 8px;
                }
                QPushButton:hover {
                    border: 1px solid #3399FF;
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:0.4 #D9EBFC, stop:1 #B9DAFB);
                }
                QPushButton:pressed {
                    background: #A0C8F5;
                    border: 1px solid #2272D0;
                }
                """
            )

