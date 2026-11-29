from __future__ import annotations

from typing import Any, Callable

from aqt import mw
from aqt.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import tooltip


class DoomAnkiDialog(QDialog):
    """Quick settings dialog for Doom Anki (personal Anki desktop config)."""

    def __init__(
        self,
        module_name: str,
        get_config: Callable[[], dict[str, Any]],
        on_saved: Callable[[dict[str, Any]], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent or mw)
        self._module_name = module_name
        self._get_config = get_config
        self._on_saved = on_saved

        self.setWindowTitle("Doom Anki")
        self.resize(540, 520)

        root = QVBoxLayout(self)

        desc = QLabel(
            "<b>Doom Anki</b> is an opinionated personal Anki desktop configuration: "
            "Monokai Pro/Light-inspired theme, Atkinson Hyperlegible typography, centered "
            "distraction-free layout, keyboard shortcuts (Z undo, Alt menu bar, Alt+Enter "
            "fullscreen, Alt+B toggle bars, Alt+0 reset window), and a 5-state Sync indicator."
        )
        desc.setWordWrap(True)
        root.addWidget(desc)

        # Theme & Window
        theme_group = QGroupBox("Theme && Window")
        theme_layout = QVBoxLayout(theme_group)
        self.chk_theme = QCheckBox("Monokai Pro/Light-inspired theme (WebViews + native dialogs)")
        self.chk_icon = QCheckBox("Custom Anki icon and clean 'Anki' window title")
        self.chk_toggle_menu = QCheckBox("Toggle the menu bar with Alt")
        self.chk_center_startup = QCheckBox("Open in the centered Alt+0 window")
        for cb in (self.chk_theme, self.chk_icon, self.chk_toggle_menu, self.chk_center_startup):
            theme_layout.addWidget(cb)
        window_size = QHBoxLayout()
        window_size.addWidget(QLabel("Alt+0 window size"))
        self.spin_window_width = QSpinBox()
        self.spin_window_height = QSpinBox()
        for field, label in ((self.spin_window_width, "Window width"), (self.spin_window_height, "Window height")):
            field.setRange(1, 16384)
            field.setSuffix(" px")
            field.setAccessibleName(label)
        window_size.addWidget(self.spin_window_width)
        window_size.addWidget(QLabel("×"))
        window_size.addWidget(self.spin_window_height)
        window_size.addStretch(1)
        theme_layout.addLayout(window_size)
        deck_folding = QHBoxLayout()
        deck_folding_label = QLabel("Deck folders on startup")
        self.combo_deck_folding = QComboBox()
        deck_folding_label.setBuddy(self.combo_deck_folding)
        self.combo_deck_folding.addItem("Restore last state (Anki default)", "remember")
        self.combo_deck_folding.addItem("Collapse all", "collapse")
        self.combo_deck_folding.addItem("Expand all", "expand")
        deck_folding.addWidget(deck_folding_label)
        deck_folding.addWidget(self.combo_deck_folding, 1)
        theme_layout.addLayout(deck_folding)
        root.addWidget(theme_group)

        # Layout & Reviewer
        layout_group = QGroupBox("Layout && Reviewer")
        layout_box = QVBoxLayout(layout_group)
        self.chk_centered = QCheckBox("Centered toolbar, decklist card, and 4-digit monospace counts")
        self.chk_hover_counts = QCheckBox("Hover-only reviewer counts and button intervals")
        self.chk_pill = QCheckBox("Solid Monokai Pro-inspired answer confirmation pills")
        self.chk_hide_bars_review = QCheckBox("Start review with the top and bottom bars hidden")
        self.chk_hide_menubar_review = QCheckBox("Start review with the menu bar hidden (Alt toggles it)")
        for cb in (
            self.chk_centered, self.chk_hover_counts, self.chk_pill,
            self.chk_hide_bars_review, self.chk_hide_menubar_review,
        ):
            layout_box.addWidget(cb)
        root.addWidget(layout_group)

        # Fullscreen & Sync
        extra_group = QGroupBox("Fullscreen && Sync")
        extra_box = QVBoxLayout(extra_group)
        self.chk_fullscreen_bars = QCheckBox("Hide bars in fullscreen with edge hover-to-reveal (Alt+Enter)")
        self.chk_keep_deck_bars = QCheckBox("Keep bars visible on fullscreen deck screens")
        self.chk_smart_sync = QCheckBox("Smart 5-state Sync indicator (polls sync server read-only)")
        for cb in (self.chk_fullscreen_bars, self.chk_keep_deck_bars, self.chk_smart_sync):
            extra_box.addWidget(cb)
        root.addWidget(extra_group)

        note = QLabel(
            "Startup layout applies next time you open Anki. Review layout applies when you enter the reviewer. "
            "Advanced options are in Tools → Add-ons → Doom Anki → Config."
        )
        note.setWordWrap(True)
        note.setStyleSheet("opacity: 0.78; font-size: 11px;")
        root.addWidget(note)

        root.addStretch(1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        save_btn = QPushButton("Save Settings")
        save_btn.clicked.connect(self._save)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(save_btn)
        footer.addWidget(close_btn)
        root.addLayout(footer)

        self._load()

    def _load(self) -> None:
        cfg = self._get_config()
        self.chk_theme.setChecked(bool(cfg.get("monokai_pro_theme", True)))
        self.chk_icon.setChecked(bool(cfg.get("use_amgi_icon", True)))
        self.chk_toggle_menu.setChecked(bool(cfg.get("auto_hide_menubar", True)))
        self.chk_center_startup.setChecked(bool(cfg.get("center_window_on_startup", False)))
        folding_index = self.combo_deck_folding.findData(cfg.get("startup_deck_folding", "remember"))
        self.combo_deck_folding.setCurrentIndex(max(0, folding_index))
        self.spin_window_width.setValue(int(cfg.get("default_window_width", 667)))
        self.spin_window_height.setValue(int(cfg.get("default_window_height", 570)))

        self.chk_centered.setChecked(bool(cfg.get("center_toolbar_on_browse", True)))
        self.chk_hover_counts.setChecked(bool(cfg.get("hover_only_counts_and_intervals", True)))
        self.chk_pill.setChecked(bool(cfg.get("answer_confirmation_pill", True)))
        self.chk_hide_bars_review.setChecked(bool(cfg.get("hide_bars_in_review", False)))
        self.chk_hide_menubar_review.setChecked(bool(cfg.get("hide_menubar_in_review", False)))

        self.chk_fullscreen_bars.setChecked(bool(cfg.get("hide_bars_in_fullscreen", True)))
        self.chk_keep_deck_bars.setChecked(bool(cfg.get("keep_bars_on_fullscreen_deck_screens", False)))
        self.chk_smart_sync.setChecked(bool(cfg.get("smart_sync_indicator", True)))

    def _save(self) -> None:
        cfg = dict(self._get_config())
        cfg["monokai_pro_theme"] = self.chk_theme.isChecked()
        cfg["use_amgi_icon"] = self.chk_icon.isChecked()
        cfg["auto_hide_menubar"] = self.chk_toggle_menu.isChecked()
        cfg["center_window_on_startup"] = self.chk_center_startup.isChecked()
        cfg["startup_deck_folding"] = self.combo_deck_folding.currentData()
        cfg["default_window_width"] = self.spin_window_width.value()
        cfg["default_window_height"] = self.spin_window_height.value()

        centered = self.chk_centered.isChecked()
        cfg["center_toolbar_on_browse"] = centered
        cfg["equal_width_toolbar_items"] = centered
        cfg["center_counts_on_learn"] = centered
        cfg["center_decklist_on_browse"] = centered

        cfg["hover_only_counts_and_intervals"] = self.chk_hover_counts.isChecked()
        cfg["answer_confirmation_pill"] = self.chk_pill.isChecked()
        cfg["hide_bars_in_review"] = self.chk_hide_bars_review.isChecked()
        cfg["hide_menubar_in_review"] = self.chk_hide_menubar_review.isChecked()

        fs = self.chk_fullscreen_bars.isChecked()
        cfg["hide_menubar_in_fullscreen"] = fs
        cfg["hide_bars_in_fullscreen"] = fs
        cfg["keep_bars_on_fullscreen_deck_screens"] = self.chk_keep_deck_bars.isChecked()
        cfg["hover_reveal_bars_in_fullscreen"] = fs

        cfg["smart_sync_indicator"] = self.chk_smart_sync.isChecked()

        if mw is not None:
            mw.addonManager.writeConfig(self._module_name, cfg)
        if self._on_saved is not None:
            self._on_saved(cfg)
        tooltip("Saved Doom Anki settings.")
