
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

from aqt import mw
from aqt.qt import (
    QColor,
    QColorDialog,
    QFont,
    QFontComboBox,
    QPainterPath,
    QFileDialog,
    QKeySequence,
    QKeySequenceEdit,
    QLineEdit,
    QPainter,
    QRectF,
    QScrollArea,
    Qt,
    QIcon,
    QButtonGroup,
    QRadioButton,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from aqt.theme import theme_manager
from aqt.utils import askUser, showWarning, tooltip

from .start_shortcut import update_start_shortcut, validate_app_name

from . import (
    _BAR_NAMES, _DECK_COLOR_DEFAULTS, _DECK_COUNTS_DISPLAY_MODES, _RATING_BORDER_ALPHA, _RATING_DEFAULTS, _RATING_FILL_ALPHA,
    _SYNC_DEFAULTS, _THEME_DEFAULTS, _WALLPAPER_LAYOUT_DEFAULTS, _WINDOW_ANCHORS,
    _compact_mode, _compact_rules, _configured_colors, _count_format, _deck_counts_display, _fit_wallpaper_window, _startup_window_mode, _ui_mono, _ui_sans,
    _view_bar_defaults, _window_rect,
)


def _compact_combo() -> QComboBox:
    combo = QComboBox()
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(9)
    return combo


class _RowCombo(QComboBox):
    """Leave the wheel to the list, so scrolling it never changes a row."""

    def wheelEvent(self, event: Any) -> None:
        event.ignore()


def _scrollable(page: QWidget) -> QScrollArea:
    layout = page.layout()
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(14)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(page)
    return scroll


def _help(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


def _spaced_form(parent: QWidget | None = None) -> QFormLayout:
    form = QFormLayout(parent) if parent is not None else QFormLayout()
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setHorizontalSpacing(14)
    form.setVerticalSpacing(10)
    return form


class _GeometryPreview(QWidget):
    def __init__(self, fields: _WindowGeometryFields) -> None:
        super().__init__()
        self.fields = fields
        self.setMinimumHeight(152)
        self.setAccessibleName("Screen and window placement preview")

    def paintEvent(self, _event: Any) -> None:
        sw, sh = self.fields.screen_size()
        cfg: dict[str, Any] = {}
        self.fields.save(cfg)
        x, y, w, h = _window_rect(cfg, self.fields.prefix, sw, sh)
        scale = min((self.width() - 24) / sw, (self.height() - 16) / sh)
        if scale <= 0:
            return
        sx = (self.width() - sw * scale) / 2
        sy = (self.height() - sh * scale) / 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = theme_manager.night_mode
        outline = QColor("#8D95A6" if dark else "#657389")
        screen_fill = QColor("#383D48" if dark else "#E7EDF5")
        window_outline = QColor("#96ECFA" if dark else "#005771")
        window_fill = QColor("#365C70" if dark else "#89D8EC")
        painter.setPen(outline)
        painter.setBrush(screen_fill)
        painter.drawRoundedRect(QRectF(sx, sy, sw * scale, sh * scale), 5, 5)
        window = QRectF(sx + x * scale, sy + y * scale, w * scale, h * scale)
        pen = painter.pen()
        pen.setColor(window_outline)
        pen.setWidthF(2)
        painter.setPen(pen)
        painter.setBrush(window_fill)
        painter.drawRoundedRect(window, 3, 3)
        painter.setBrush(window_outline)
        painter.drawEllipse(window.topLeft(), 3.5, 3.5)
        painter.end()



class _AnkiPreview(QWidget):
    """A small, non-interactive drawing of Anki's window and study controls."""

    def __init__(self, deck_name: str, reviewer: bool = False) -> None:
        super().__init__()
        self.deck_name = deck_name
        self.reviewer = reviewer
        self.colors = _THEME_DEFAULTS["dark"]
        self.rating_colors = _RATING_DEFAULTS["dark"]
        self.deck_colors = _DECK_COLOR_DEFAULTS["dark"]
        self.mode = "dark"
        self.ui_font = "Atkinson Hyperlegible Next"
        self.mono_font = "Atkinson Hyperlegible Mono"
        self.use_ui_font_for_controls = False
        self.deck_counts_display = "show"
        self.begin_session_hide_counts = False
        self.setMinimumHeight(186)
        self.setAccessibleName("Reviewer preview" if reviewer else "Deck screen preview")

    def set_palette(
        self, colors: dict[str, str], mode: str, ratings: dict[str, str], decks: dict[str, str],
        ui_font: str, mono_font: str, all_surfaces: bool, deck_counts_display: str = "show",
        begin_session_hide_counts: bool = False,
    ) -> None:
        self.colors = colors
        self.rating_colors = ratings
        self.deck_colors = decks
        self.mode = mode
        self.ui_font = ui_font
        self.mono_font = mono_font
        self.use_ui_font_for_controls = all_surfaces
        self.deck_counts_display = deck_counts_display
        self.begin_session_hide_counts = begin_session_hide_counts
        self.update()

    def paintEvent(self, _event: Any) -> None:
        w, h = 360, 244
        scale = min((self.width() - 2) / w, (self.height() - 2) / h)
        if scale <= 0:
            return
        c = self.colors
        dark = self.mode == "dark"
        canvas = c["canvas"]
        card_text = c["text"]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate((self.width() - w * scale) / 2, (self.height() - h * scale) / 2)
        painter.scale(scale, scale)

        def panel(x, y, width, height, color, radius=0, outline=None) -> None:
            painter.setPen(QColor(outline) if outline is not None else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRectF(x, y, width, height), radius, radius)

        def label(x, y, width, height, value, color, size=11, *, left=False, bold=False, mono=False) -> None:
            font = QFont(self.mono_font if mono else self.ui_font)
            font.setPixelSize(size)
            font.setBold(bold)
            painter.setFont(font)
            painter.setPen(QColor(color))
            value = painter.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, int(width))
            alignment = Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignHCenter)
            painter.drawText(QRectF(x, y, width, height), int(alignment), value)

        frame = QRectF(0.5, 0.5, w - 1, h - 1)
        clip = QPainterPath()
        clip.addRoundedRect(frame, 8, 8)
        painter.setClipPath(clip)
        panel(0, 0, w, h, canvas)
        panel(0, 0, w, 37, c["chrome"])
        label(10, 1, 110, 16, "Anki", c["text"], left=True)
        label(300, 1, 50, 16, "−  □  ×", c["muted"])
        label(10, 18, 220, 16, "File     Edit     View     Tools     Help", c["muted"], left=True)
        panel(66, 34, 228, 25, c["chrome"], 8)
        for i, item in enumerate(("Decks", "Add", "Browse", "Stats", "Sync")):
            label(70 + 44 * i, 35, 44, 22, item, c["text"], 11, bold=True, mono=not self.use_ui_font_for_controls)

        if self.reviewer:
            label(12, 99, 336, 22, "What is spaced repetition?", card_text, 16, bold=True)
            panel(40, 130, 280, 1, c["muted"])
            label(12, 138, 336, 18, "Reviewing at increasing intervals.", card_text, 12)
            panel(0, 200, w, 44, c["chrome"])
            for x, title in ((8, "Edit"), (304, "More")):
                panel(x, 211, 48, 22, c["controls"], 9)
                label(x, 211, 48, 22, title, c["text"], 10, mono=not self.use_ui_font_for_controls)
            for i, (role, interval) in enumerate(zip(_RATING_DEFAULTS[self.mode], ("1m", "6m", "1d", "4d"))):
                x = 68 + i * 57
                accent = self.rating_colors[role]
                fill, outline = QColor(accent), QColor(accent)
                fill.setAlphaF(_RATING_FILL_ALPHA[self.mode])
                outline.setAlphaF(_RATING_BORDER_ALPHA)
                label(x, 200, 51, 10, interval, accent, 9)
                panel(x, 211, 51, 22, fill, 9, outline)
                label(x, 211, 51, 22, role.title(), accent, 10, mono=not self.use_ui_font_for_controls)
        else:
            if self.deck_counts_display == "start_studying":
                panel(92, 92, 176, 30, c["chrome"], 8)
                hide = self.begin_session_hide_counts
                label(92, 92, 176, 30, "Begin Session" if hide else "Begin Session \u00b7 24 cards", c["text"], 11, bold=True, mono=not self.use_ui_font_for_controls)
                if not hide:
                    label(92, 126, 176, 16, "Due across 2 decks", c["muted"], 9)
                label(92, 130 if hide else 146, 176, 18, "Choose deck", c["muted"], 9)
            else:
                panel(24, 77, 312, 70, c["chrome"], 9)
                label(36, 82, 142, 19, "Deck", c["text"], 11, left=True, bold=True)
                for i, value in enumerate(("New", "Learn", "Review")):
                    label(178 + 47 * i, 82, 44, 19, value, c["text"], 11, bold=True)
                panel(34, 105, 292, 1, c["muted"])
                panel(34, 113, 292, 24, self.deck_colors["selected"], 6)
                label(41, 113, 137, 24, "+ " + self.deck_name, c["text"], left=True, mono=not self.use_ui_font_for_controls)
                for i, (role, value) in enumerate(zip(("new", "learn", "due"), ("0004", "0002", "0012"))):
                    if self.deck_counts_display == "blur":
                        halo = QColor(self.deck_colors[role])
                        halo.setAlphaF(0.28)
                        core = QColor(self.deck_colors[role])
                        core.setAlphaF(0.62)
                        panel(184 + 47 * i, 120, 32, 10, halo, 5)
                        panel(188 + 47 * i, 122, 24, 6, core, 3)
                    else:
                        label(178 + 47 * i, 113, 44, 24, value, self.deck_colors[role], mono=True)
                label(15, 165, 330, 17, "Studied 16 cards today", c["text"])
            for i, title in enumerate(("Get Decks", "Create Deck", "Import File")):
                x = 44 + i * 92
                panel(x, 208, 88, 22, c["controls"], 8)
                label(x, 208, 88, 22, title, c["text"], 10, mono=not self.use_ui_font_for_controls)
        painter.setClipping(False)
        painter.setPen(QColor(c["muted"]))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame, 8, 8)
        painter.end()


class _WindowGeometryFields(QGroupBox):
    def __init__(self, title: str, prefix: str) -> None:
        super().__init__(title)
        self.prefix = prefix
        form = _spaced_form(self)
        form.setContentsMargins(12, 12, 12, 12)

        size = QHBoxLayout()
        size.setSpacing(8)
        self.width_field = self._pixels("Window width", 1)
        self.height_field = self._pixels("Window height", 1)
        for field in (self.width_field, self.height_field):
            field.setMaximumWidth(116)
        size.addWidget(self.width_field)
        size.addWidget(QLabel("×"))
        size.addWidget(self.height_field)
        self.unit = _compact_combo()
        self.unit.addItem("Pixels", "px")
        self.unit.addItem("% of usable screen", "percent")
        size.addWidget(self.unit)
        size.addStretch(1)
        form.addRow("Size", size)
        self._unit = "px"

        self.placement = _compact_combo()
        for anchor in _WINDOW_ANCHORS:
            self.placement.addItem("Centered" if anchor == "center" else anchor.replace("-", " ").title(), anchor)
        self.placement.addItem("Custom top-left origin", "custom")
        self.placement.currentIndexChanged.connect(self._update_offsets)
        form.addRow("Position", self.placement)

        self.offsets = QWidget()
        offsets = QHBoxLayout(self.offsets)
        offsets.setContentsMargins(0, 0, 0, 0)
        offsets.setSpacing(8)
        self.offset_label = QLabel("Top-left origin")
        self.x_field = self._pixels("Window X offset")
        self.y_field = self._pixels("Window Y offset")
        for label, field in (("X", self.x_field), ("Y", self.y_field)):
            axis = QLabel(label)
            axis.setBuddy(field)
            field.setMaximumWidth(106)
            offsets.addWidget(axis)
            offsets.addWidget(field)
        offsets.addStretch(1)
        form.addRow(self.offset_label, self.offsets)
        self.preview = _GeometryPreview(self)
        self.size_label = QLabel()
        self.size_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.size_label.setWordWrap(True)
        form.addRow(self.preview)
        form.addRow(self.size_label)
        self.unit.currentIndexChanged.connect(self._change_unit)
        self.placement.currentIndexChanged.connect(self._update_preview)
        for field in (self.width_field, self.height_field, self.x_field, self.y_field):
            field.valueChanged.connect(self._update_preview)

    def screen_size(self) -> tuple[int, int]:
        screen = mw.screen() if mw is not None else self.screen()
        if screen is None:
            return 1920, 1080
        bounds = screen.availableGeometry()
        return max(1, bounds.width()), max(1, bounds.height())

    def _set_unit_ranges(self, unit: str) -> None:
        self._unit = unit
        for field in (self.width_field, self.height_field):
            field.setRange(1, 100 if unit == "percent" else 16384)
            field.setSuffix(" %" if unit == "percent" else " px")

    def _change_unit(self) -> None:
        unit = self.unit.currentData()
        sizes = (self.width_field.value(), self.height_field.value())
        sw, sh = self.screen_size()
        self._set_unit_ranges(unit)
        for field, size, extent in zip((self.width_field, self.height_field), sizes, (sw, sh)):
            field.setValue(round(size * 100 / extent) if unit == "percent" else round(size * extent / 100))
        self._update_preview()

    def _update_preview(self) -> None:
        cfg: dict[str, Any] = {}
        self.save(cfg)
        x, y, w, h = _window_rect(cfg, self.prefix, *self.screen_size())
        self.size_label.setText(f"Window: {w} × {h} px   ·   Top-left: ({x}, {y})")
        self.preview.update()

    @staticmethod
    def _pixels(label: str, minimum: int = 0) -> QSpinBox:
        field = QSpinBox()
        field.setRange(minimum, 16384)
        field.setSuffix(" px")
        field.setAccessibleName(label)
        return field

    def _update_offsets(self) -> None:
        custom = self.placement.currentData() == "custom"
        self.offsets.setVisible(custom)
        self.offset_label.setVisible(custom)

    def load(self, cfg: dict[str, Any]) -> None:
        unit = cfg.get(f"{self.prefix}_unit", "px")
        self.unit.blockSignals(True)
        self.unit.setCurrentIndex(max(0, self.unit.findData(unit)))
        self.unit.blockSignals(False)
        self._set_unit_ranges(self.unit.currentData())
        self.width_field.setValue(int(cfg.get(f"{self.prefix}_width", 667)))
        self.height_field.setValue(int(cfg.get(f"{self.prefix}_height", 570)))
        self.x_field.setValue(int(cfg.get(f"{self.prefix}_x", 0)))
        self.y_field.setValue(int(cfg.get(f"{self.prefix}_y", 0)))
        self.placement.setCurrentIndex(self.placement.findData(cfg.get(f"{self.prefix}_placement", "center")))
        if self.placement.currentIndex() < 0:
            self.placement.setCurrentIndex(self.placement.findData("center"))
        self._update_offsets()
        self._update_preview()

    def save(self, cfg: dict[str, Any]) -> None:
        cfg[f"{self.prefix}_unit"] = self.unit.currentData()
        cfg[f"{self.prefix}_width"] = self.width_field.value()
        cfg[f"{self.prefix}_height"] = self.height_field.value()
        cfg[f"{self.prefix}_placement"] = self.placement.currentData()
        cfg[f"{self.prefix}_x"] = self.x_field.value()
        cfg[f"{self.prefix}_y"] = self.y_field.value()


class DoomAnkiDialog(QDialog):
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
        self._draft_base: dict[str, Any] | None = None
        self._preview_deck = self._selected_deck_label()
        self.setWindowTitle("Doom Anki")
        self.resize(680, 620)
        self.palette_values: dict[tuple[str, str], dict[str, str]] = {}
        self.color_buttons = {}
        self.color_previews = {}
        root = QVBoxLayout(self)
        tabs = QTabWidget()
        root.addWidget(tabs)
        tabs.addTab(_scrollable(self._startup_tab()), "Window")
        tabs.addTab(_scrollable(self._views_tab()), "Deck and review")
        tabs.addTab(_scrollable(self._shortcuts_tab()), "Shortcuts")
        appearance = QTabWidget()
        appearance.addTab(_scrollable(self._appearance_tab()), "General")
        appearance.addTab(_scrollable(self._theme_colors_tab()), "Theme colors")
        tabs.addTab(appearance, "Appearance")
        tabs.addTab(_scrollable(self._settings_tab()), "Settings")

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

    def _startup_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        startup = _spaced_form()
        self.combo_startup = _compact_combo()
        self.combo_startup.addItem("Restore last size and position (Anki default)", "remember")
        self.combo_startup.addItem("Use the Alt+0 layout", "alt0")
        self.combo_startup.addItem("Use the Alt+9 layout", "wallpaper")
        self.combo_startup.addItem("Use a separate fixed layout", "fixed")
        startup.addRow("Startup Window", self.combo_startup)
        self.combo_deck_folding = _compact_combo()
        self.combo_deck_folding.addItem("Restore saved folds (Anki default)", "remember")
        self.combo_deck_folding.addItem("Collapse all", "collapse")
        self.combo_deck_folding.addItem("Expand all", "expand")
        startup.addRow("Deck folders on startup", self.combo_deck_folding)
        layout.addLayout(startup)

        self.startup_geometry = _WindowGeometryFields("Fixed startup layout", "startup_window")
        self.reset_geometry = _WindowGeometryFields("Alt+0 layout", "default_window")
        layout.addWidget(self.startup_geometry)
        layout.addWidget(self.reset_geometry)
        wallpaper = QGroupBox("Alt+9 wallpaper layout")
        wallpaper_layout = QVBoxLayout(wallpaper)
        wallpaper_layout.addWidget(_help("Size and offsets are percentages of the shorter side of the current display. Offsets start from the center."))
        wallpaper_fields = _spaced_form()
        self.wallpaper_fields = {}
        for key, label, limits in (
            ("wallpaper_width_percent", "Width", (10, 200)),
            ("wallpaper_height_percent", "Height", (10, 200)),
            ("wallpaper_x_percent", "Horizontal offset", (-50, 50)),
            ("wallpaper_y_percent", "Vertical offset", (-50, 50)),
        ):
            field = QSpinBox()
            field.setRange(*limits)
            field.setSuffix("%")
            wallpaper_fields.addRow(label, field)
            self.wallpaper_fields[key] = field
        wallpaper_layout.addLayout(wallpaper_fields)
        fit_button = QPushButton("Apply layout")
        fit_button.clicked.connect(lambda: _fit_wallpaper_window(self._wallpaper_layout_values()))
        wallpaper_layout.addWidget(fit_button)
        layout.addWidget(wallpaper)
        note = QLabel("Restore uses Anki’s saved geometry. Doom Anki’s Alt+0 default is 667 × 570 px, centered.")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        self.combo_startup.currentIndexChanged.connect(self._update_startup_controls)
        return page

    def _views_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.bar_layouts = {}
        headings = ("Restore last set", "Menu bar", "Toolbar pill", "Bottom buttons")
        for mode, title in (("windowed", "Windowed"), ("fullscreen", "Fullscreen")):
            group = QGroupBox(title)
            if mode == "fullscreen":
                self.fullscreen_group = group
            grid = QGridLayout(group)
            grid.setContentsMargins(12, 16, 12, 12)
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(12)
            for column, label in enumerate(headings, 1):
                heading = _help(label)
                heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
                grid.addWidget(heading, 0, column)
                grid.setColumnStretch(column, 1)
            for row, (view, label) in enumerate((("deck", "Deck screens"), ("review", "Reviewer")), 1):
                remember, *bars = [QCheckBox() for _ in headings]
                grid.addWidget(QLabel(label), row, 0)
                for column, (name, checkbox) in enumerate(zip(headings, (remember, *bars)), 1):
                    checkbox.setAccessibleName(f"{label} · {title}: {name}")
                    checkbox.setToolTip(name)
                    grid.addWidget(checkbox, row, column, alignment=Qt.AlignmentFlag.AlignCenter)

                def toggle_fields(checked: bool, controls=bars) -> None:
                    for checkbox in controls:
                        checkbox.setDisabled(checked)

                remember.toggled.connect(toggle_fields)
                self.bar_layouts[f"{view}_{mode}"] = remember, bars
            layout.addWidget(group)

        layout.addWidget(_help("Restore last set follows your last manual choice in that view. Uncheck it to select each bar."))
        self.chk_hover_bars = QCheckBox("Reveal hidden toolbar and bottom buttons on edge hover")
        self.chk_hover_counts = QCheckBox("Show reviewer counts and answer intervals on button hover")
        layout.addWidget(self.chk_hover_bars)
        layout.addWidget(self.chk_hover_counts)
        layout.addWidget(self._compact_cards_group())
        layout.addStretch(1)
        return page

    def _shortcuts_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(_help("Click a shortcut field and press the keys you want to use. Clear a field to disable that shortcut."))
        self.shortcut_fields = {}
        shortcuts = (
            ("undo_shortcut", "Undo", "Extra Undo shortcut for the deck list, overview, and reviewer. Anki’s built-in Undo shortcuts still work.", "Z"),
            (None, "Menu bar", "Tap Alt by itself to show or hide the menu bar.", None),
            ("toggle_bars_shortcut", "Review controls", "Show or hide the toolbar pill and bottom buttons in review.", "Alt+B"),
            ("fullscreen_shortcuts", "Fullscreen", "Switch window mode and restore the reviewer bar defaults.", "Alt+Enter"),
            ("reset_window_size_shortcut", "Window layout", "Apply the size and position from the Window tab.", "Alt+0"),
            ("wallpaper_fit_shortcut", "Wallpaper layout", "Apply the percentage-based wallpaper layout from the Window tab.", "Alt+9"),
            ("oled_shortcut", "OLED black", "Turn OLED black on or off for the UI and cards. The choice is saved.", "Shift+O"),
            ("compact_shortcut", "Compact cards", "Turn Compact cards on or off. The choice is saved.", "Shift+P"),
        )
        for name, title, description, default in shortcuts:
            box = QGroupBox(title)
            row = QHBoxLayout(box)
            row.setContentsMargins(12, 14, 12, 10)
            note = _help(f"{description} Default: {default}." if default else description)
            row.addWidget(note, 1)
            layout.addWidget(box)
            if name is None:
                continue
            field = QKeySequenceEdit()
            field.setAccessibleName(f"{title} shortcut")
            field.setMinimumWidth(115)
            field.setMaximumWidth(150)
            if hasattr(field, "setMaximumSequenceLength"):
                field.setMaximumSequenceLength(1)
            if hasattr(field, "setClearButtonEnabled"):
                field.setClearButtonEnabled(True)
            else:
                clear = QPushButton("Clear")
                clear.clicked.connect(field.clear)
            self.shortcut_fields[name] = field
            row.addWidget(field)
            if not hasattr(field, "setClearButtonEnabled"):
                row.addWidget(clear)
        self.shortcut_fields["fullscreen_shortcuts"].keySequenceChanged.connect(self._update_fullscreen_heading)
        layout.addStretch(1)
        return page

    def _update_fullscreen_heading(self) -> None:
        sequence = self.shortcut_fields["fullscreen_shortcuts"].keySequence().toString()
        label = "Alt+Enter" if sequence == "Alt+Return" else sequence
        self.fullscreen_group.setTitle(f"Fullscreen ({label})" if label else "Fullscreen")

    def _appearance_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        identity = QGroupBox("Window identity")
        form = _spaced_form(identity)
        form.setContentsMargins(12, 16, 12, 12)
        self.app_name_choice = _compact_combo()
        for label, mode in (("Default (Anki)", "default"), ("Doom Anki", "doom"), ("Custom", "custom")):
            self.app_name_choice.addItem(label, mode)
        form.addRow("App name", self.app_name_choice)
        self.title_field = QLineEdit()
        self.title_field.setPlaceholderText("Enter a custom app name")
        form.addRow("Custom name", self.title_field)
        self.app_name_choice.currentIndexChanged.connect(
            lambda: form.setRowVisible(self.title_field, self.app_name_choice.currentData() == "custom")
        )
        form.setRowVisible(self.title_field, False)
        if sys.platform == "win32":
            form.addRow(_help("Doom Anki and custom names replace the matching personal Start shortcut. Default restores it."))
        else:
            form.addRow(_help("This changes the window title. The system launcher keeps the installed app name."))
        self.icon_choice = _compact_combo()
        for title, value in (("Doom Anki (default)", "doom"), ("Anki original", "anki"), ("Custom image", "custom")):
            self.icon_choice.addItem(title, value)
        form.addRow("Window icon", self.icon_choice)
        icon_controls = QWidget()
        icon_row = QHBoxLayout(icon_controls)
        icon_row.setContentsMargins(0, 0, 0, 0)
        self.icon_path = QLineEdit()
        self.icon_path.setPlaceholderText("Icon file path")
        choose_icon = QPushButton("Browse")
        choose_icon.clicked.connect(self._choose_icon)
        icon_row.addWidget(self.icon_path, 1)
        icon_row.addWidget(choose_icon)
        self.icon_choice.currentIndexChanged.connect(
            lambda: icon_controls.setVisible(self.icon_choice.currentData() == "custom")
        )
        icon_controls.hide()
        form.addRow(icon_controls)
        layout.addWidget(identity)

        typography = QGroupBox("UI font")
        font_form = _spaced_form(typography)
        font_form.setContentsMargins(12, 16, 12, 12)
        self.ui_font_field = QFontComboBox()
        self.ui_font_field.setAccessibleName("UI font family")
        self.ui_font_field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.ui_font_field.setMinimumContentsLength(10)
        self.mono_font_field = QFontComboBox()
        self.mono_font_field.setAccessibleName("Monospace font family")
        self.mono_font_field.setFontFilters(QFontComboBox.FontFilter.MonospacedFonts)
        self.mono_font_field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.mono_font_field.setMinimumContentsLength(10)
        self.ui_font_scope = _compact_combo()
        self.ui_font_scope.addItem("Across the UI (default)", "all")
        self.ui_font_scope.addItem("Page text and menu bar", "theme")
        font_form.addRow("UI font family", self.ui_font_field)
        font_form.addRow("Monospace font family", self.mono_font_field)
        font_form.addRow("UI font applies to", self.ui_font_scope)
        font_form.addRow(_help(
            "Page text and menu bar applies the font to text in Anki’s built-in browser panels, "
            "such as the deck list and review cards, and to the menu bar when the Doom Anki theme is on."
        ))
        font_form.addRow(_help(
            "Across the UI also applies it to settings, dialogs, toolbar labels, and standard buttons."
        ))
        font_form.addRow(_help(
            "The monospace font is used wherever Doom Anki applies monospace styling, including counts set to Monospace. "
            "Card templates can specify their own fonts."
        ))
        self.ui_font_field.currentFontChanged.connect(lambda _: self._update_palette("theme_colors"))
        self.mono_font_field.currentFontChanged.connect(lambda _: self._update_palette("theme_colors"))
        self.ui_font_scope.currentIndexChanged.connect(lambda _: self._update_palette("theme_colors"))
        layout.addWidget(typography)

        numbers = QGroupBox("Counts and answer feedback")
        form = _spaced_form(numbers)
        form.setContentsMargins(12, 16, 12, 12)
        self.counts = {}
        for view, label in (("deck", "Deck counts"), ("review", "Reviewer counts")):
            row = QHBoxLayout()
            font = _compact_combo()
            font.addItem("Monospace", True)
            font.addItem("Regular", False)
            leading = QCheckBox("Leading zeros")
            digits = QSpinBox()
            digits.setRange(2, 5)
            digits.setValue(4)
            digits.setSuffix(" digits")
            digits.setFixedWidth(96)
            digits.setAccessibleName(f"{label} minimum digits")
            sample = QLabel()
            sample.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            sample.setFixedWidth(64)
            sample.setAccessibleName(f"{label} preview")

            def update_count(font=font, leading=leading, digits=digits, sample=sample):
                padded = leading.isChecked()
                digits.setEnabled(padded)
                sample.setText(str(7).zfill(digits.value()) if padded else "7")
                if font.currentData():
                    family = _ui_mono({"ui_font_mono": self.mono_font_field.currentFont().family()})
                elif self.ui_font_scope.currentData() == "all":
                    family = _ui_sans({"ui_font_sans": self.ui_font_field.currentFont().family()})
                else:
                    family = "Arial"
                sample.setStyleSheet(f"font-family: {json.dumps(family, ensure_ascii=False)}")

            self.ui_font_field.currentFontChanged.connect(lambda _, fn=update_count: fn())
            self.mono_font_field.currentFontChanged.connect(lambda _, fn=update_count: fn())
            self.ui_font_scope.currentIndexChanged.connect(lambda _, fn=update_count: fn())
            font.currentIndexChanged.connect(lambda _, fn=update_count: fn())
            leading.toggled.connect(lambda _, fn=update_count: fn())
            digits.valueChanged.connect(lambda _, fn=update_count: fn())
            leading.setChecked(True)
            update_count()
            row.addWidget(font, 1)
            row.addWidget(leading)
            row.addSpacing(8)
            row.addWidget(digits)
            row.addWidget(sample)
            self.counts[view] = font, leading, digits
            form.addRow(label, row)
        form.addRow(_help(
            "Default: monospace with four digits (0007). Padding adds up to four leading zeros. "
            "Counts above 9,999 are displayed as >9999."
        ))
        self.deck_counts_display_choice = _compact_combo()
        self.deck_counts_display_choice.addItem("Show counts (default)", "show")
        self.deck_counts_display_choice.addItem("Blur counts (click counts to reveal all)", "blur")
        self.deck_counts_display_choice.addItem("Start Studying only (hide counts)", "start_studying")
        self.deck_counts_display_choice.currentIndexChanged.connect(lambda _: self._update_palette("theme_colors"))
        form.addRow("Deck screen counts", self.deck_counts_display_choice)
        self.chk_begin_session_hide_counts = QCheckBox("Hide card and deck counts on the Begin Session button")
        self.chk_begin_session_hide_counts.toggled.connect(lambda _: self._update_palette("theme_colors"))
        self.deck_counts_display_choice.currentIndexChanged.connect(
            lambda _: self.chk_begin_session_hide_counts.setEnabled(
                self.deck_counts_display_choice.currentData() == "start_studying"
            )
        )
        form.addRow(self.chk_begin_session_hide_counts)
        form.addRow(_help(
            "Blur keeps the New, Learn, and Review colors visible behind a soft blur. Clicking any count reveals all counts on the screen. "
            "Start Studying hides counts on the deck list and overview. The deck list shows one Begin Session button with the total due. "
            "It studies the top-level deck with the most cards due, then moves to the next one until none are left. A toggle still lets you choose a deck."
        ))
        self.chk_pill = QCheckBox("Colored answer confirmation pills")
        form.addRow(self.chk_pill)
        layout.addWidget(numbers)
        layout.addStretch(1)
        return page

    def _compact_cards_group(self) -> QGroupBox:
        group = QGroupBox("Compact cards")
        form = _spaced_form(group)
        form.setContentsMargins(12, 16, 12, 12)
        form.addRow(_help(
            "Compact folds the first content after the cloze or answer line, such as Extra, behind a button."
        ))
        self.compact_mode = _compact_combo()
        self.compact_mode.addItem("Off, each note type decides (default)", "template")
        self.compact_mode.addItem("On for all note types", "compact")
        self.compact_mode.addItem("Always show the first extra field", "show")
        form.addRow("All cards", self.compact_mode)

        self.compact_rules: dict[str, QComboBox] = {}
        rows = QWidget()
        grid = QGridLayout(rows)
        grid.setColumnStretch(0, 1)
        col = getattr(mw, "col", None)
        note_types = sorted(col.models.all_names_and_ids(), key=lambda n: n.name.casefold()) if col else []
        for row, note_type in enumerate(note_types):
            label = _help(note_type.name)
            label.setTextFormat(Qt.TextFormat.PlainText)
            choice = _RowCombo()
            choice.setAccessibleName(f"Compact cards for {note_type.name}")
            for text, value in (("Same as all cards", None), ("Compact", "compact"),
                                ("Show", "show"), ("Leave alone", "template")):
                choice.addItem(text, value)
            grid.addWidget(label, row, 0)
            grid.addWidget(choice, row, 1)
            self.compact_rules[str(note_type.id)] = choice
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(rows)
        scroll.setMinimumHeight(min(260, rows.sizeHint().height() + 8))
        form.addRow(QLabel("Exceptions by note type"))
        form.addRow(scroll)
        form.addRow(_help(
            "An exception always wins over the setting for all cards and over the shortcut. "
            "Leave alone keeps the note type exactly as its template shows it."
        ))
        return group

    def _theme_colors_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.chk_theme = QCheckBox("Use the Doom Anki theme")
        layout.addWidget(self.chk_theme)
        self.chk_oled_ui = QCheckBox("Use OLED black for the UI and cards")
        layout.addWidget(self.chk_oled_ui)
        layout.addWidget(_help("The OLED black shortcut in the Shortcuts tab also changes this setting."))
        layout.addWidget(_help(
            "The reviewer background depends on the note’s card style. "
            "This preview uses the deck background as an example."
        ))

        mode_row = QHBoxLayout()
        mode_row.setSpacing(12)
        mode_row.addWidget(QLabel("Edit palette"))
        self.palette_mode_group = QButtonGroup(page)
        for i, label in enumerate(("Light", "Dark")):
            radio = QRadioButton(label)
            self.palette_mode_group.addButton(radio, i)
            mode_row.addWidget(radio)

        def update_mode(_id: int, checked: bool) -> None:
            if checked:
                self._update_palette("theme_colors")
                self._update_palette("sync_colors")

        self.palette_mode_group.idToggled.connect(update_mode)
        mode_row.addStretch(1)
        reset = QPushButton("Reset theme colors")
        reset.setToolTip("Reset only the displayed Light or Dark theme.")
        reset.clicked.connect(lambda _: self._reset_palette("theme_colors"))
        mode_row.addWidget(reset)
        layout.addLayout(mode_row)

        deck_preview = _AnkiPreview(self._preview_deck)
        self.reviewer_preview = _AnkiPreview(self._preview_deck, reviewer=True)
        pair = QGridLayout()
        pair.setHorizontalSpacing(10)
        pair.addWidget(QLabel("Deck screen"), 0, 0)
        pair.addWidget(QLabel("Reviewer"), 0, 1)
        pair.addWidget(deck_preview, 1, 0)
        pair.addWidget(self.reviewer_preview, 1, 1)
        pair.setColumnStretch(0, 1)
        pair.setColumnStretch(1, 1)
        layout.addLayout(pair)
        self.color_previews["theme_colors"] = deck_preview

        colors = QGroupBox("Theme colors")
        form = _spaced_form(colors)
        form.setContentsMargins(12, 16, 12, 12)
        self._add_color_fields(form, "theme_colors", (
            ("canvas", "Page background"), ("chrome", "Toolbar pill and surfaces"),
            ("text", "Text"), ("muted", "Secondary text"), ("controls", "Controls and borders"),
            ("accent", "Links and accent"),
        ))
        self._add_color_fields(form, "deck_colors", (
            ("selected", "Selected deck highlight"), ("new", "New count"),
            ("learn", "Learn count"), ("due", "Review count"),
        ))
        layout.addWidget(colors)

        sync = QGroupBox("Sync")
        form = _spaced_form(sync)
        form.setContentsMargins(12, 16, 12, 12)
        self.chk_smart_sync = QCheckBox("Show the five-state Sync indicator")
        form.addRow(self.chk_smart_sync)
        sync_preview = _help("")
        sync_preview.setAccessibleName("Sync state preview on the toolbar color")
        sync_preview.setTextFormat(Qt.TextFormat.RichText)
        self.color_previews["sync_colors"] = sync_preview
        form.addRow(sync_preview)
        self._add_color_fields(form, "sync_colors", (
            ("synced", "Up to date"), ("local", "Local changes"), ("remote", "Remote changes"),
            ("both", "Changes on both devices"), ("full", "Full sync required"),
        ))
        reset_sync = QPushButton("Reset Sync colors")
        reset_sync.setToolTip("Reset the Sync colors in the displayed Light or Dark palette.")
        reset_sync.clicked.connect(lambda _: self._reset_palette("sync_colors"))
        form.addRow(reset_sync)
        layout.addWidget(sync)

        ratings = QGroupBox("Reviewer rating buttons")
        form = _spaced_form(ratings)
        form.setContentsMargins(12, 16, 12, 12)
        form.addRow(_help("Each color sets the label, outline, and tinted fill."))
        self._add_color_fields(form, "rating_colors", ((r, r.title()) for r in _RATING_DEFAULTS["dark"]))
        layout.addWidget(ratings)
        layout.addStretch(1)
        return page

    def _add_color_fields(self, form: QFormLayout, key: str, fields: Any) -> None:
        for role, label in fields:
            row = QHBoxLayout()
            row.setSpacing(10)
            chip = QLabel()
            chip.setFixedSize(22, 16)
            button = QPushButton()
            button.setAccessibleName(f"Change {label.lower()} color")
            button.clicked.connect(lambda _, k=key, r=role: self._choose_color(k, r))
            row.addWidget(chip)
            row.addWidget(button)
            row.addStretch(1)
            self.color_buttons[key, role] = chip, button
            form.addRow(label, row)

    def _settings_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        personal = QGroupBox("Personal setup")
        personal_layout = QVBoxLayout(personal)
        personal_layout.setContentsMargins(12, 16, 12, 12)
        personal_layout.setSpacing(10)
        self.chk_personal = QCheckBox("Use Henry’s personal setup")
        # clicked, unlike toggled, ignores changes made while loading settings.
        self.chk_personal.clicked.connect(self._set_personal_setup)
        personal_layout.addWidget(self.chk_personal)
        personal_layout.addWidget(_help(
            "Applies the Doom Anki author’s own settings right away, including OLED black, Compact cards, "
            "Begin Session, and hidden reviewer bars. You can still change any setting afterwards. "
            "Turn it off to get your previous settings back."
        ))
        layout.addWidget(personal)

        backup = QGroupBox("Settings backup")
        backup_layout = QVBoxLayout(backup)
        backup_layout.setContentsMargins(12, 16, 12, 12)
        backup_layout.setSpacing(10)
        backup_layout.addWidget(_help(
            "Export the current settings, including unsaved edits, to a JSON file. "
            "Import loads the values into this dialog. Save Settings applies them."
        ))
        buttons = QHBoxLayout()
        export_btn = QPushButton("Export settings…")
        export_btn.clicked.connect(self._export_settings)
        import_btn = QPushButton("Import settings…")
        import_btn.clicked.connect(self._import_settings)
        buttons.addWidget(export_btn)
        buttons.addWidget(import_btn)
        buttons.addStretch(1)
        backup_layout.addLayout(buttons)
        backup_layout.addWidget(_help("Backups contain Doom Anki preferences only. A custom icon remains a reference to its file."))
        layout.addWidget(backup)

        defaults = QGroupBox("Doom Anki defaults")
        defaults_layout = QVBoxLayout(defaults)
        defaults_layout.setContentsMargins(12, 16, 12, 12)
        defaults_layout.setSpacing(10)
        defaults_layout.addWidget(_help("Load the settings that ship with Doom Anki. Save Settings applies them."))
        reset = QPushButton("Restore Doom Anki defaults…")
        reset.clicked.connect(self._restore_defaults)
        defaults_layout.addWidget(reset, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(defaults)
        layout.addStretch(1)
        return page

    @staticmethod
    def _shipped_settings() -> dict[str, Any]:
        return json.loads(Path(__file__).with_name("config.json").read_text(encoding="utf-8"))

    def _set_personal_setup(self, enabled: bool) -> None:
        current = {key: value for key, value in self._get_config().items() if key != "_before_personal_setup"}
        if enabled:
            preset = json.loads(Path(__file__).with_name("personal_setup.json").read_text(encoding="utf-8"))
            cfg = self._shipped_settings() | preset | {"personal_setup": True, "_before_personal_setup": current}
        else:
            saved = self._get_config().get("_before_personal_setup")
            cfg = self._shipped_settings() | (saved if isinstance(saved, dict) else {}) | {"personal_setup": False}
        self._stage_settings(cfg)
        self._save()
        # Show what was really saved, in case saving was refused.
        self._draft_base = None
        self._load()

    def _stage_settings(self, cfg: dict[str, Any]) -> None:
        self._load(cfg)
        self._draft_base = cfg

    def _restore_defaults(self) -> None:
        if askUser("Load Doom Anki defaults and replace any unsaved edits in this dialog? "
                   "Your saved settings only change when you click Save Settings.",
                   parent=self, defaultno=True, title="Restore Doom Anki defaults"):
            self._stage_settings(self._shipped_settings())
            tooltip("Defaults loaded. Click Save Settings to apply them.")

    def _export_settings(self) -> None:
        cfg = self._collect_settings()
        if cfg is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Doom Anki settings", "Doom-Anki-settings.json", "JSON files (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(json.dumps({"format": "doom-anki-settings", "version": 1, "settings": cfg},
                                             ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except (OSError, TypeError, ValueError) as error:
            showWarning(f"Could not export Doom Anki settings. {error}", parent=self)
            return
        tooltip("Doom Anki settings exported.")

    def _read_backup(self, path: Path) -> dict[str, Any]:
        with path.open(encoding="utf-8-sig") as stream:
            text = stream.read(1_000_001)
        if len(text) > 1_000_000:
            raise ValueError("The backup is too large.")
        backup = json.loads(text)
        if (not isinstance(backup, dict) or backup.get("format") != "doom-anki-settings"
                or type(backup.get("version")) is not int or backup["version"] != 1):
            raise ValueError("Choose a Doom Anki settings backup.")
        settings = backup.get("settings")
        if not isinstance(settings, dict):
            raise ValueError("The backup has no settings.")

        defaults = self._shipped_settings()
        optional = {
            "view_bar_controls": {}, "_remembered_view_bars": {}, "theme_colors": {}, "sync_colors": {}, "rating_colors": {}, "deck_colors": {},
            "window_icon": "doom", "window_icon_path": "",
        }
        types = defaults | optional
        for key, value in settings.items():
            if key not in types:
                continue
            example = types[key]
            expected = (str, type(None)) if example is None else (type(example),)
            if type(value) not in expected:
                raise ValueError(f"Invalid value for {key}.")
            if type(value) is int and not -(2**31) <= value < 2**31:
                raise ValueError(f"{key} is out of range.")
            if key == "ui_font_sans" and _ui_sans({key: value}) != value:
                raise ValueError(f"Invalid font name in {key}.")
            if key == "ui_font_mono" and _ui_mono({key: value}) != value:
                raise ValueError(f"Invalid font name in {key}.")
            if isinstance(example, list) and not all(isinstance(item, str) for item in value):
                raise ValueError(f"Invalid shortcut or state in {key}.")
            if key == "view_bar_layouts" and not all(isinstance(item, str) for item in value.values()):
                raise ValueError("Invalid view bar layout.")
            if key == "deck_counts_display" and value not in _DECK_COUNTS_DISPLAY_MODES:
                raise ValueError("Invalid deck counts display mode.")
            if key in optional and isinstance(example, dict):
                item_type = bool if key in ("view_bar_controls", "_remembered_view_bars") else str
                if not all(isinstance(item, dict) and all(type(v) is item_type for v in item.values())
                           for item in value.values()):
                    raise ValueError(f"Invalid entries in {key}.")
        return defaults | {key: value for key, value in settings.items() if key in types}

    def _import_settings(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Doom Anki settings", "", "JSON files (*.json)")
        if not path:
            return
        try:
            settings = self._read_backup(Path(path))
        except (OSError, UnicodeError, ValueError) as error:
            showWarning(f"Could not import Doom Anki settings. {error}", parent=self)
            return
        self._stage_settings(settings)
        tooltip("Settings loaded. Click Save Settings to apply them.")

    def _choose_icon(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose window icon", "", "Images (*.ico *.png *.svg *.jpg *.webp)")
        if path:
            self.icon_path.setText(path)

    def _palette_mode(self) -> str:
        return "dark" if self.palette_mode_group.checkedId() == 1 else "light"

    def _choose_color(self, key: str, role: str) -> None:
        page = "sync_colors" if key == "sync_colors" else "theme_colors"
        values = self.palette_values[key, self._palette_mode()]
        color = QColorDialog.getColor(QColor(values[role]), self, "Choose color")
        if color.isValid():
            values[role] = color.name().upper()
            self._update_palette(page)
            if key == "theme_colors":
                self._update_palette("sync_colors")

    def _reset_palette(self, key: str) -> None:
        mode = self._palette_mode()
        defaults = _THEME_DEFAULTS if key == "theme_colors" else _SYNC_DEFAULTS
        self.palette_values[key, mode] = dict(defaults[mode])
        if key == "theme_colors":
            self.palette_values["rating_colors", mode] = dict(_RATING_DEFAULTS[mode])
            self.palette_values["deck_colors", mode] = dict(_DECK_COLOR_DEFAULTS[mode])
        self._update_palette(key)
        if key == "theme_colors":
            self._update_palette("sync_colors")

    def _update_palette(self, key: str) -> None:
        if not self.palette_values:
            return
        mode = self._palette_mode()
        colors = self.palette_values["theme_colors", mode]
        values = self.palette_values[key, mode]
        for (group, role), (chip, button) in self.color_buttons.items():
            if group == key or (key == "theme_colors" and group in ("rating_colors", "deck_colors")):
                color = self.palette_values[group, mode][role]
                chip.setStyleSheet(f"background-color: {color}; border: 1px solid #858585; border-radius: 3px;")
                button.setText(color)
        preview = self.color_previews[key]
        if key == "theme_colors":
            ratings = self.palette_values["rating_colors", mode]
            font = self.ui_font_field.currentFont().family()
            wide = self.ui_font_scope.currentData() == "all"
            decks = self.palette_values["deck_colors", mode]
            mono = _ui_mono({"ui_font_mono": self.mono_font_field.currentFont().family()})
            counts_mode = self.deck_counts_display_choice.currentData() or "show"
            preview.set_palette(
                colors, mode, ratings, decks, font, mono, wide, counts_mode,
                self.chk_begin_session_hide_counts.isChecked(),
            )
            self.reviewer_preview.set_palette(colors, mode, ratings, decks, font, mono, wide)
        else:
            preview.setStyleSheet(f"background-color: {colors['chrome']}; padding: 12px; border-radius: 8px;")
            states = " &nbsp; · &nbsp; ".join(
                f'<span style="color:{values[state]}">{label}</span>'
                for state, label in (("synced", "Up to date"), ("local", "Local"), ("remote", "Remote"),
                                     ("both", "Both"), ("full", "Full sync"))
            )
            preview.setText(f'<p>{states}</p>')

    @staticmethod
    def _selected_deck_label() -> str:
        col = getattr(mw, "col", None)
        if col is None:
            return "Sample deck"
        name = str(col.decks.current().get("name") or "Sample deck").split("::")[-1]
        return name if len(name) <= 21 else name[:20] + "…"

    def _update_startup_controls(self) -> None:
        fixed = self.combo_startup.currentData() == "fixed"
        self.startup_geometry.setEnabled(fixed)
        self.startup_geometry.setVisible(fixed)

    def _wallpaper_layout_values(self) -> dict[str, int]:
        return {key: field.value() for key, field in self.wallpaper_fields.items()}

    def _load(self, cfg: dict[str, Any] | None = None) -> None:
        cfg = self._get_config() if cfg is None else cfg
        self.combo_startup.setCurrentIndex(self.combo_startup.findData(_startup_window_mode(cfg)))
        self.combo_deck_folding.setCurrentIndex(max(0, self.combo_deck_folding.findData(cfg.get("startup_deck_folding"))))
        self.startup_geometry.load(cfg)
        self.reset_geometry.load(cfg)
        for key, field in self.wallpaper_fields.items():
            field.setValue(int(cfg.get(key, _WALLPAPER_LAYOUT_DEFAULTS[key])))
        self._update_startup_controls()
        layouts = cfg.get("view_bar_layouts") or {}
        for view, (remember, bars) in self.bar_layouts.items():
            remember.setChecked(layouts.get(view, "remember") == "remember")
            for checkbox, shown in zip(bars, _view_bar_defaults(cfg, view)):
                checkbox.setChecked(shown)
        shortcut_defaults = {"undo_shortcut": "Z", "toggle_bars_shortcut": "Alt+B",
                             "fullscreen_shortcuts": ["Alt+Return", "Alt+Enter"], "reset_window_size_shortcut": "Alt+0",
                             "wallpaper_fit_shortcut": "Alt+9", "oled_shortcut": "Shift+O",
                             "compact_shortcut": "Shift+P"}
        for key, field in self.shortcut_fields.items():
            value = cfg.get(key, shortcut_defaults[key])
            if isinstance(value, list):
                value = value[0] if value else ""
            field.setKeySequence(QKeySequence.fromString(value, QKeySequence.SequenceFormat.PortableText))
        self.chk_hover_bars.setChecked(bool(cfg.get("hover_reveal_bars_in_fullscreen", True)))
        self.chk_hover_counts.setChecked(bool(cfg.get("hover_only_counts_and_intervals", True)))
        self.chk_personal.setChecked(cfg.get("personal_setup") is True)
        self.chk_theme.setChecked(bool(cfg.get("monokai_pro_theme", True)))
        self.chk_oled_ui.setChecked(bool(cfg.get("oled_ui_default", False)))
        self.compact_mode.setCurrentIndex(max(0, self.compact_mode.findData(_compact_mode(cfg))))
        rules = _compact_rules(cfg)
        for note_type_id, choice in self.compact_rules.items():
            choice.setCurrentIndex(max(0, choice.findData(rules.get(note_type_id))))
        self.chk_pill.setChecked(bool(cfg.get("answer_confirmation_pill", True)))
        self.chk_smart_sync.setChecked(bool(cfg.get("smart_sync_indicator", True)))
        legacy_title = str(cfg.get("window_title", "Anki"))
        mode = cfg.get("app_name_mode") or ("custom" if legacy_title not in ("", "Anki") else "default")
        self.app_name_choice.setCurrentIndex(max(0, self.app_name_choice.findData(mode)))
        self.title_field.setText(legacy_title if legacy_title not in ("", "Anki") or mode == "custom" else "")
        icon = cfg.get("window_icon", "doom" if cfg.get("use_amgi_icon", True) else "anki")
        self.icon_choice.setCurrentIndex(max(0, self.icon_choice.findData(icon)))
        self.icon_path.setText(str(cfg.get("window_icon_path", "")))
        self.ui_font_field.setCurrentFont(QFont(_ui_sans(cfg)))
        self.mono_font_field.setCurrentFont(QFont(_ui_mono(cfg)))
        scope = self.ui_font_scope.findData(cfg.get("ui_font_scope", "all"))
        self.ui_font_scope.setCurrentIndex(max(0, scope))
        for view, (font, leading, digits) in self.counts.items():
            mono, count = _count_format(cfg, view)
            font.setCurrentIndex(font.findData(mono))
            digits.setValue(int(cfg.get(f"{view}_count_digits", count or 4)) or 4)
            leading.setChecked(count > 1)
            digits.setEnabled(leading.isChecked())
        counts_display_idx = self.deck_counts_display_choice.findData(_deck_counts_display(cfg))
        self.deck_counts_display_choice.setCurrentIndex(max(0, counts_display_idx))
        self.chk_begin_session_hide_counts.setChecked(cfg.get("begin_session_hide_counts", False) is True)
        self.chk_begin_session_hide_counts.setEnabled(_deck_counts_display(cfg) == "start_studying")
        for mode in ("light", "dark"):
            self.palette_values["theme_colors", mode] = _configured_colors(cfg, "theme_colors", mode, _THEME_DEFAULTS[mode])
            self.palette_values["sync_colors", mode] = _configured_colors(cfg, "sync_colors", mode, _SYNC_DEFAULTS[mode])
            self.palette_values["rating_colors", mode] = _configured_colors(cfg, "rating_colors", mode, _RATING_DEFAULTS[mode])
            self.palette_values["deck_colors", mode] = _configured_colors(cfg, "deck_colors", mode, _DECK_COLOR_DEFAULTS[mode])
        self.palette_mode_group.button(int(theme_manager.night_mode)).setChecked(True)
        self._update_palette("theme_colors")
        self._update_palette("sync_colors")
        self._update_fullscreen_heading()

    def _collect_settings(self) -> dict[str, Any] | None:
        cfg = dict(self._get_config() if self._draft_base is None else self._draft_base)
        cfg.pop("show_dashboard_banner", None)
        cfg["startup_window_layout"] = self.combo_startup.currentData()
        cfg["startup_deck_folding"] = self.combo_deck_folding.currentData()
        self.startup_geometry.save(cfg)
        self.reset_geometry.save(cfg)
        cfg.update(self._wallpaper_layout_values())
        fixed = dict(cfg.get("view_bar_controls") or {})
        remembered = dict(cfg.get("_remembered_view_bars") or {})
        layouts = {}
        for view, (remember, bars) in self.bar_layouts.items():
            layouts[view] = "remember" if remember.isChecked() else "custom"
            if not remember.isChecked():
                chosen = dict(zip(_BAR_NAMES, (checkbox.isChecked() for checkbox in bars)))
                fixed[view] = chosen
                remembered[view] = chosen
        cfg["view_bar_layouts"] = layouts
        cfg["view_bar_controls"] = fixed
        cfg["_remembered_view_bars"] = remembered

        shortcuts = {key: field.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
                     for key, field in self.shortcut_fields.items()}
        normalized = [value.replace("Ctrl+Alt+", "Alt+").replace("Alt+Enter", "Alt+Return")
                      for value in shortcuts.values() if value]
        if len(normalized) != len(set(normalized)):
            showWarning("Choose a different key sequence for each Doom Anki shortcut.", parent=self)
            return
        fullscreen = shortcuts.pop("fullscreen_shortcuts")
        cfg["fullscreen_shortcuts"] = (["Alt+Return", "Alt+Enter"] if fullscreen in ("Alt+Return", "Alt+Enter")
                                       else [fullscreen] if fullscreen else [])
        cfg.update(shortcuts)
        cfg.pop("auto_hide_menubar", None)
        cfg.pop("menu_toggle_shortcut", None)
        cfg["hover_reveal_bars_in_fullscreen"] = self.chk_hover_bars.isChecked()
        cfg["hover_only_counts_and_intervals"] = self.chk_hover_counts.isChecked()
        cfg["monokai_pro_theme"] = self.chk_theme.isChecked()
        cfg["oled_ui_default"] = self.chk_oled_ui.isChecked()
        cfg.pop("compact_card_default", None)
        cfg["compact_card_mode"] = self.compact_mode.currentData()
        # Keep rules for note types that belong to another profile.
        rules = {key: rule for key, rule in _compact_rules(cfg).items() if key not in self.compact_rules}
        rules.update((key, choice.currentData()) for key, choice in self.compact_rules.items() if choice.currentData())
        cfg["compact_note_type_rules"] = rules
        cfg["ui_font_sans"] = _ui_sans({"ui_font_sans": self.ui_font_field.currentFont().family()})
        cfg["ui_font_scope"] = self.ui_font_scope.currentData()
        cfg["ui_font_mono"] = _ui_mono({"ui_font_mono": self.mono_font_field.currentFont().family()})
        cfg["app_name_mode"] = self.app_name_choice.currentData()
        cfg["window_title"] = self.title_field.text().strip()
        if cfg["app_name_mode"] == "custom":
            try:
                cfg["window_title"] = validate_app_name(cfg["window_title"])
            except ValueError as error:
                showWarning(str(error), parent=self)
                return
        cfg["window_icon"] = self.icon_choice.currentData()
        cfg["window_icon_path"] = self.icon_path.text().strip()
        if cfg["window_icon"] == "custom" and QIcon(cfg["window_icon_path"]).isNull():
            showWarning("Choose a valid image for the custom window icon.", parent=self)
            return
        for view, (font, leading, digits) in self.counts.items():
            cfg[f"{view}_counts_monospace"] = font.currentData()
            cfg[f"{view}_counts_leading_zeros"] = leading.isChecked()
            cfg[f"{view}_count_digits"] = digits.value()
        cfg["deck_counts_display"] = self.deck_counts_display_choice.currentData() or "show"
        cfg["begin_session_hide_counts"] = self.chk_begin_session_hide_counts.isChecked()
        for key in ("theme_colors", "sync_colors", "rating_colors", "deck_colors"):
            cfg[key] = {mode: dict(self.palette_values[key, mode]) for mode in ("light", "dark")}
        cfg["answer_confirmation_pill"] = self.chk_pill.isChecked()
        cfg["smart_sync_indicator"] = self.chk_smart_sync.isChecked()
        return cfg

    def _save(self) -> None:
        cfg = self._collect_settings()
        if cfg is None:
            return
        if mw is not None:
            if sys.platform == "win32":
                mode = cfg["app_name_mode"]
                name = "Doom Anki" if mode == "doom" else cfg["window_title"] if mode == "custom" else None
                icon = None
                if cfg["window_icon"] == "doom":
                    variant = "amgi_icon_dark.ico" if theme_manager.night_mode else "amgi_icon.ico"
                    icon = Path(__file__).resolve().parent / "assets" / variant
                elif cfg["window_icon"] == "custom":
                    custom = Path(cfg["window_icon_path"])
                    if custom.suffix.casefold() == ".ico":
                        icon = custom.absolute()
                try:
                    update_start_shortcut(name, icon)
                except (OSError, ValueError) as error:
                    showWarning(f"Could not update the Windows Start shortcut. {error}", parent=self)
                    return
            mw.addonManager.writeConfig(self._module_name, cfg)
        self._draft_base = None
        if self._on_saved is not None:
            self._on_saved(cfg)
        tooltip("Saved Doom Anki settings.")
