from __future__ import annotations

import ctypes
import html
import json
import pathlib
import re
import sys
import time
import urllib.request
from uuid import uuid4
from urllib.parse import quote
from typing import Any, Callable

from aqt import gui_hooks, mw
from aqt.qt import (
    QApplication,
    QColor,
    QCursor,
    QDialog,
    QEasingCurve,
    QEvent,
    QFont,
    QFontDatabase,
    QGraphicsOpacityEffect,
    QIcon,
    QKeySequence,
    QLabel,
    QLineEdit,
    QMainWindow,
    QObject,
    QPlainTextEdit,
    QPropertyAnimation,
    QRect,
    QShortcut,
    QTextEdit,
    QTimer,
    QWidget,
    Qt,
)
from aqt.theme import theme_manager


_fullscreen_shortcuts: list[QShortcut] = []
_undo_shortcut: QShortcut | None = None
_reset_size_shortcut: QShortcut | None = None
_toggle_bars_shortcut: QShortcut | None = None
_manual_controls: tuple[bool, bool] | None = None
_menubar_overrides: dict[str, bool] = {}
_VIEW_BAR_LAYOUTS = {
    "visible": (True, True, True),
    "hidden": (False, False, False),
    "controls": (False, True, True),
}
_startup_layout_applied = False
_was_maximized_before_fullscreen: bool = False
_fullscreen_hover_timer: QTimer | None = None
_titlebar_filter: QObject | None = None
_review_card_rgb: tuple[int, int, int] | None = None
_review_bg_request: str | None = None
_review_uses_oled = False
_oled_ui_override: bool | None = None
_alt_menubar_filter: QObject | None = None
_window_title_filter: QObject | None = None
_setting_window_title: bool = False
_answer_toast_label: QLabel | None = None
_answer_toast_effect: QGraphicsOpacityEffect | None = None
_answer_toast_anim: QPropertyAnimation | None = None
_answer_toast_hold_timer: QTimer | None = None
_sync_poll_timer: QTimer | None = None
_sync_poll_in_flight: bool = False
_last_sync_poll_ts: float = 0.0
_current_sync_state: str = "synced"
_current_remote_dirty: bool = False
_initialized: bool = False
_FONT_FAMILIES = {
    "atkinson-next": "Atkinson Hyperlegible Next",
    "atkinson-mono": "Atkinson Hyperlegible Mono",
}
_FONT_STYLES = {"regular": "normal", "italic": "italic"}
_FONT_DIR = pathlib.Path(__file__).resolve().parent / "assets" / "fonts"
_bundled_fonts_css = ""


def _register_bundled_fonts() -> None:
    global _bundled_fonts_css
    if mw is None:
        return
    # Qt widgets can resolve these names without a system-wide font install.
    for folder in _FONT_FAMILIES:
        for stem in _FONT_STYLES:
            QFontDatabase.addApplicationFont(str(_FONT_DIR / folder / f"{stem}.ttf"))

    # Give WebEngine an explicit source, including when it uses a separate process.
    manager = mw.addonManager
    manager.setWebExports(
        __name__, r"assets/fonts/atkinson-(?:next|mono)/(?:regular|italic)\.ttf$"
    )
    package = quote(manager.addonFromModule(__name__), safe="")
    faces = []
    for folder, family in _FONT_FAMILIES.items():
        for stem, style in _FONT_STYLES.items():
            url = f"/_addons/{package}/assets/fonts/{folder}/{stem}.ttf"
            faces.append(
                f"@font-face {{ font-family: '{family}'; src: url('{url}') format('truetype'); "
                f"font-style: {style}; font-weight: 200 800; font-display: swap; }}"
            )
    _bundled_fonts_css = "<style>" + "\n".join(faces) + "</style>"


_BAR_NAMES = ("menu", "toolbar", "bottom")
# template: leave the card as its note type shows it. compact: fold the first extra field. show: keep it open.
_COMPACT_MODES = ("template", "compact", "show")
_WINDOW_ANCHORS = {
    "top-left": (0, 0), "top": (1, 0), "top-right": (2, 0),
    "left": (0, 1), "center": (1, 1), "right": (2, 1),
    "bottom-left": (0, 2), "bottom": (1, 2), "bottom-right": (2, 2),
}
_THEME_DEFAULTS = {
    "light": {"canvas": "#FAF4F2", "chrome": "#EDE7E5", "text": "#29242A",
              "muted": "#706B6E", "controls": "#E0DAD9", "accent": "#1C8CA8"},
    "dark": {"canvas": "#2D2A2E", "chrome": "#221F22", "text": "#FCFCFA",
             "muted": "#C1C0C0", "controls": "#403E41", "accent": "#78DCE8"},
}
_DECK_COLOR_DEFAULTS = {
    "light": {"selected": "#FAF4F2", "new": "#1C8CA8", "learn": "#E14775", "due": "#269D69"},
    "dark": {"selected": "#2D2A2E", "new": "#78DCE8", "learn": "#FF6188", "due": "#A9DC76"},
}
_SYNC_DEFAULTS = {
    "light": {"synced": "#29242A", "local": "#1C8CA8", "remote": "#E14775",
              "both": "#7058BE", "full": "#B58900"},
    "dark": {"synced": "#FCFCFA", "local": "#78DCE8", "remote": "#FF6188",
             "both": "#AB9DF2", "full": "#FFD866"},
}
_RATING_DEFAULTS = {
    "light": {"again": "#E14775", "hard": "#E16032", "good": "#269D69", "easy": "#1C8CA8"},
    "dark": {"again": "#FF6188", "hard": "#FC9867", "good": "#A9DC76", "easy": "#78DCE8"},
}
_RATING_FILL_ALPHA = {"dark": 0.14, "light": 0.12}
_RATING_BORDER_ALPHA = 0.45

_native_ui_font: QFont | None = None
_native_window_icon: QIcon | None = None
_native_window_title: str | None = None


def _configured_colors(cfg: dict[str, Any], key: str, mode: str, defaults: dict[str, str]) -> dict[str, str]:
    custom = (cfg.get(key) or {}).get(mode, {})
    return {
        role: value if isinstance(value := custom.get(role), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)
        else default
        for role, default in defaults.items()
    }


def _oled_ui_active(cfg: dict[str, Any]) -> bool:
    # An explicit choice wins over a card template that draws its own OLED background.
    if _oled_ui_override is not None:
        return _oled_ui_override
    return bool(cfg.get("oled_ui_default", False)
                or (getattr(mw, "state", "") == "review" and _review_uses_oled))


def _compact_mode(cfg: dict[str, Any]) -> str:
    mode = cfg.get("compact_card_mode")
    return mode if mode in _COMPACT_MODES else "template"


def _compact_rules(cfg: dict[str, Any]) -> dict[str, str]:
    """Per note type exceptions, keyed by note type ID."""
    rules = cfg.get("compact_note_type_rules")
    if not isinstance(rules, dict):
        return {}
    return {str(key): rule for key, rule in rules.items() if rule in _COMPACT_MODES}


def _card_compact_rule(cfg: dict[str, Any], card: Any) -> str | None:
    return _compact_rules(cfg).get(str(card.note().mid)) if card is not None else None


def _default_theme_mode() -> str:
    return "dark" if theme_manager.night_mode else "light"


def _ui_theme_colors(cfg: dict[str, Any], oled: bool) -> dict[str, str]:
    mode = "dark" if oled else _default_theme_mode()
    colors = _configured_colors(cfg, "theme_colors", mode, _THEME_DEFAULTS[mode])
    if oled:
        colors.update(canvas="#000000", chrome="#000000", controls="#242326")
    return colors


def _theme_css(css: str, cfg: dict[str, Any], *, oled: bool = False) -> str:
    defaults = _THEME_DEFAULTS["dark" if oled else _default_theme_mode()]
    colors = _ui_theme_colors(cfg, oled)
    replacements = {defaults[role]: value for role, value in colors.items() if value != defaults[role]}
    if oled:
        replacements["#5B595C"] = "#302E31"
    return re.sub(r"#[0-9a-fA-F]{6}\b", lambda match: replacements.get(match[0].upper(), match[0]), css)


def _ui_sans(cfg: dict[str, Any]) -> str:
    name = str(cfg.get("ui_font_sans", "Atkinson Hyperlegible Next")).strip()
    if name and not any(char in "<>" or ord(char) < 32 for char in name):
        return name
    return "Atkinson Hyperlegible Next"


def _ui_mono(cfg: dict[str, Any]) -> str:
    name = str(cfg.get("ui_font_mono", "Atkinson Hyperlegible Mono")).strip()
    if name and not any(char in "<>" or ord(char) < 32 for char in name):
        return name
    return "Atkinson Hyperlegible Mono"


def _mono_font_stack(name: str) -> str:
    return f'{json.dumps(name, ensure_ascii=False)}, ui-monospace, Consolas, monospace'


def _ui_font_stack(cfg: dict[str, Any]) -> str:
    return f'{json.dumps(_ui_sans(cfg), ensure_ascii=False)}, system-ui, sans-serif'


def _wide_ui_font(cfg: dict[str, Any]) -> str | None:
    return _ui_font_stack(cfg) if cfg.get("ui_font_scope", "all") == "all" else None


_DECK_COUNTS_DISPLAY_MODES = ("show", "blur", "start_studying")
_START_STUDYING_MESSAGE = "doom-anki-start-studying"


def _deck_counts_display(cfg: dict[str, Any]) -> str:
    mode = str(cfg.get("deck_counts_display", "show")).strip()
    return mode if mode in _DECK_COUNTS_DISPLAY_MODES else "show"


def _top_level_due_decks() -> list[tuple[int, str, int]]:
    """Return (deck_id, name, due) for top-level decks with cards due, most due first.

    Due is new + learning + review from the scheduler's deck tree, so it respects
    each deck's daily limits the same way Anki's deck list does.
    """
    col = getattr(mw, "col", None) if mw is not None else None
    if col is None:
        return []
    try:
        top_nodes = list(getattr(col.sched.deck_due_tree(), "children", ()))
    except Exception:
        return []
    decks: list[tuple[int, str, int]] = []
    for node in top_nodes:
        due = (
            int(getattr(node, "new_count", 0))
            + int(getattr(node, "learn_count", 0))
            + int(getattr(node, "review_count", 0))
        )
        if due > 0:
            name = str(getattr(node, "name", "") or "").split("::")[-1]
            decks.append((int(getattr(node, "deck_id", 0)), name, due))
    decks.sort(key=lambda item: item[2], reverse=True)
    return decks


# Auto session: study the top-level deck with the most due cards, then move on
# to the next top-level deck with cards due until none are left.
_auto_session_active = False
_auto_session_visited: set[int] = set()


def _end_auto_session() -> None:
    global _auto_session_active
    _auto_session_active = False
    _auto_session_visited.clear()


def _start_next_auto_session_deck() -> bool:
    """Select the next due top-level deck and open the reviewer. False when none are left."""
    global _auto_session_active
    if mw is None or getattr(mw, "col", None) is None:
        _end_auto_session()
        return False
    remaining = [d for d in _top_level_due_decks() if d[0] not in _auto_session_visited]
    if not remaining:
        _end_auto_session()
        return False
    did = remaining[0][0]
    _auto_session_active = True
    _auto_session_visited.add(did)
    mw.col.decks.select(did)
    try:
        mw.col.startTimebox()
    except Exception:
        pass
    mw.moveToState("review")
    return True


def _current_deck_has_queued_cards() -> bool:
    try:
        queued = mw.col.sched.get_queued_cards(fetch_limit=1)
        return len(getattr(queued, "cards", ())) > 0
    except Exception:
        return False


def _on_auto_session_state_change(new_state: Any, old_state: Any) -> None:
    if not _auto_session_active or mw is None:
        return
    if new_state == "review":
        return
    if new_state == "overview" and old_state == "review" and not _current_deck_has_queued_cards():
        # The reviewer ran out of cards for this deck: go on to the next one.
        def advance() -> None:
            if not _auto_session_active:
                return
            if not _start_next_auto_session_deck() and mw is not None:
                mw.moveToState("deckBrowser")

        QTimer.singleShot(0, advance)
        return
    # The user left the session on purpose (Decks, Browse, Escape with cards left).
    _end_auto_session()


def _on_start_studying_message(
    handled: tuple[bool, Any], message: str, context: Any,
) -> tuple[bool, Any]:
    if handled[0] or message != _START_STUDYING_MESSAGE:
        return handled
    if mw is None or getattr(mw, "col", None) is None:
        return True, None
    _end_auto_session()
    if not _start_next_auto_session_deck():
        mw.deckBrowser.refresh()
    return True, None


def _count_format(cfg: dict[str, Any], view: str) -> tuple[bool, int]:
    legacy = "center_counts_on_learn" if view == "review" else "center_decklist_on_browse"
    monospace = bool(cfg.get(f"{view}_counts_monospace", cfg.get(legacy, True)))
    digits = int(cfg.get(f"{view}_count_digits", 4 if cfg.get(legacy, True) else 0))
    if not cfg.get(f"{view}_counts_leading_zeros", True):
        digits = 0
    return monospace, max(0, min(5, digits))


def _get_config() -> dict[str, Any]:
    if mw is None:
        return {}
    return mw.addonManager.getConfig(__name__) or {}


# --- 1. Equal-width Atkinson Mono boxes + pixel-exact centering of Browse in the top toolbar ---

_TOOLBAR_PILL_CSS = """
<style>
body.fancy .header > .toolbar {
    padding: 0 6px 3px;
    gap: 2px;
}
body.fancy .header > .toolbar > a.hitem {
    border-radius: 6px;
}
</style>
"""


def _build_center_browse_js(mono_font: str, equal_boxes: bool, ui_font: str | None = None) -> str:
    mono_css = ui_font or _mono_font_stack(mono_font)
    eq_flag = "true" if equal_boxes else "false"
    return f"""
(function() {{
    var MONO = {mono_css!r};
    var EQUAL_BOXES = {eq_flag};

    function alignBrowse() {{
        var browse = document.getElementById('browse');
        if (!browse) return;
        var target = browse.parentElement;
        if (!target) return;

        var items = Array.prototype.slice.call(target.querySelectorAll('a.hitem'));
        target.style.setProperty('display', 'inline-flex', 'important');
        target.style.setProperty('align-items', 'center', 'important');
        for (var i = 0; i < items.length; i++) {{
            items[i].style.setProperty('font-family', MONO, 'important');
            items[i].style.setProperty('font-variant-numeric', 'tabular-nums', 'important');
            items[i].style.setProperty('margin', '0px', 'important');
            if (EQUAL_BOXES) {{
                items[i].style.setProperty('display', 'inline-flex', 'important');
                items[i].style.setProperty('justify-content', 'center', 'important');
                items[i].style.setProperty('align-items', 'center', 'important');
                items[i].style.setProperty('text-align', 'center', 'important');
                items[i].style.setProperty('box-sizing', 'border-box', 'important');
                items[i].style.setProperty('padding', '6px 0px', 'important');
                items[i].style.setProperty('min-width', '', 'important');
                items[i].style.setProperty('width', '', 'important');
            }}
        }}

        if (EQUAL_BOXES && items.length > 0) {{
            var maxW = 0;
            for (var j = 0; j < items.length; j++) {{
                var w = items[j].getBoundingClientRect().width;
                if (w > maxW) maxW = w;
            }}
            var style = window.getComputedStyle(target);
            var insets = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
            var gaps = (parseFloat(style.columnGap) || 0) * (items.length - 1);
            var maxBox = Math.max(1, Math.floor((window.innerWidth - 16 - insets - gaps) / items.length));
            var boxW = Math.min(Math.ceil(maxW) + 8, maxBox);
            for (var k = 0; k < items.length; k++) {{
                items[k].style.setProperty('width', boxW + 'px', 'important');
            }}
        }}

        // Reset previous offset so measurement is clean
        target.style.transform = '';
        var rect = browse.getBoundingClientRect();
        if (!rect || rect.width === 0) return;

        var browseCenter = (rect.left + rect.right) / 2.0;
        var viewCenter = window.innerWidth / 2.0;
        var dx = Math.round(viewCenter - browseCenter);
        target.style.transform = 'translateX(' + dx + 'px)';
    }}
    alignBrowse();
    requestAnimationFrame(alignBrowse);
    if (document.fonts && document.fonts.status === 'loading') {{
        document.fonts.ready.then(alignBrowse);
    }}
    if (!window.__henryBrowseResize) {{
        window.__henryBrowseResize = true;
        window.addEventListener('resize', alignBrowse);
    }}
}})();
"""


def _on_top_toolbar_did_redraw(toolbar: Any) -> None:
    cfg = _get_config()
    if hasattr(toolbar, "web"):
        mono = _ui_mono(cfg)
        toolbar.web.eval(_build_center_browse_js(mono, True, _wide_ui_font(cfg)))
    _apply_sync_badge(_current_sync_state)
    if mw is not None:
        _sync_toolbar_bg_to_congrats(getattr(mw, "web", None))


# --- 1b. Monospace 4-digit zero-padded counts (XXXX + XXXX + XXXX) + Atkinson Mono buttons ---

def _build_center_counts_js(mono_font: str, monospace: bool, digits: int, ui_font: str | None = None) -> str:
    mono_css = _mono_font_stack(mono_font)
    normal = ui_font or "system-ui, sans-serif"
    return f"""
(function() {{
    var MONO = {json.dumps(ui_font or mono_css)};
    var COUNT_FONT = {json.dumps(mono_css if monospace else normal)};
    var DIGITS = {digits};
    window.__doomReviewerCounts = {{font: COUNT_FONT, digits: DIGITS}};

    function padCountEl(el, digits) {{
        if (!el) return;
        var target = el.querySelector('u') || el;
        var raw = (target.textContent || '').trim();
        if (/^\\d+$/.test(raw)) {{
            var count = raw.replace(/^0+(?=\\d)/, '');
            var next = count.length > 4 ? '>9999' : count.padStart(digits, '0');
            if (next !== raw) target.textContent = next;
        }}
    }}

    function alignBottom() {{
        var viewCenter = window.innerWidth / 2.0;
        var ans = document.getElementById('ansbut');
        var snooze = document.getElementById('drs-snooze-btn');
        var newEl = document.querySelector('.new-count');
        var learnEl = document.querySelector('.learn-count');
        var revEl = document.querySelector('.review-count');
        var stat = newEl ? newEl.parentElement : null;

        // Apply Atkinson Hyperlegible Mono to all bottom-bar buttons and interval labels
        var btns = document.querySelectorAll('button, .nobold, .stattxt');
        for (var i = 0; i < btns.length; i++) {{
            btns[i].style.setProperty('font-family', MONO, 'important');
            btns[i].style.setProperty('font-variant-numeric', 'tabular-nums', 'important');
        }}

        // 1. Center Show Answer (or the [Snooze] [Show Answer] pair if Snooze is present)
        if (ans) {{
            var container = ans.parentElement;
            if (container) {{
                container.style.transform = '';
                var targetCenter;
                if (snooze) {{
                    var sr = snooze.getBoundingClientRect();
                    var ar = ans.getBoundingClientRect();
                    targetCenter = (sr.left + ar.right) / 2.0;
                }} else {{
                    var ar2 = ans.getBoundingClientRect();
                    targetCenter = (ar2.left + ar2.right) / 2.0;
                }}
                var btnDx = Math.round(viewCenter - targetCenter);
                if (btnDx !== 0) {{
                    container.style.transform = 'translateX(' + btnDx + 'px)';
                }}
            }}
        }}

        // 2. Format counts as monospace XXXX + XXXX + XXXX at Anki's natural default font size
        if (stat && newEl && learnEl && revEl) {{
            var format = window.__doomReviewerCounts;
            for (var count of [newEl, learnEl, revEl]) {{
                padCountEl(count, format.digits);
                count.style.setProperty('font-family', format.font, 'important');
            }}
            stat.style.setProperty('font-family', format.font, 'important');
            stat.style.setProperty('font-variant-numeric', 'tabular-nums', 'important');
            stat.style.setProperty('white-space', 'nowrap', 'important');

            // If Snooze button sits left of #ansbut, center .stattxt over the [Snooze] [Show Answer] pair
            if (ans && snooze && ans.contains(stat)) {{
                var sr3 = snooze.getBoundingClientRect();
                var ar3 = ans.getBoundingClientRect();
                var pairMid = (sr3.left + ar3.right) / 2.0;
                var ansMid = (ar3.left + ar3.right) / 2.0;
                stat.style.left = 'calc(50% + ' + Math.round(pairMid - ansMid) + 'px)';
            }} else if (ans && ans.contains(stat)) {{
                stat.style.left = '50%';
            }}
        }}
    }}

    function scheduleAlign() {{
        alignBottom();
        requestAnimationFrame(alignBottom);
        setTimeout(alignBottom, 60);
    }}

    scheduleAlign();
    if (document.fonts && document.fonts.status === 'loading') {{
        document.fonts.ready.then(alignBottom);
    }}
    if (!window.__henryBottomAligned) {{
        window.__henryBottomAligned = true;
        window.addEventListener('resize', alignBottom);
        var obs = new MutationObserver(function() {{
            requestAnimationFrame(alignBottom);
        }});
        obs.observe(document.body, {{ childList: true, subtree: true }});
    }}
}})();
"""


_SAMPLE_PAGE_BG_JS = r"""
(function() {
    var els = [
        document.querySelector('.card'),
        document.getElementById('qa'),
        document.body,
        document.documentElement
    ];
    for (var i = 0; i < els.length; i++) {
        var el = els[i];
        if (!el) continue;
        var bg = window.getComputedStyle(el).backgroundColor;
        if (!bg || bg === 'transparent') continue;
        var m = bg.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([\d.]+))?\s*\)/);
        if (m) {
            var a = m[4] !== undefined ? parseFloat(m[4]) : 1.0;
            if (a > 0.05) {
                return 'rgb(' + m[1] + ', ' + m[2] + ', ' + m[3] + ')';
            }
        }
    }
    return '';
})();
"""

_REVIEW_BACKGROUND_MESSAGE = "doom-anki:review-background:"
_WATCH_REVIEW_BACKGROUND_JS = r"""
(function() {
    if (window.__doomStopWatchingReviewBackground) {
        window.__doomStopWatchingReviewBackground();
    }
    var frame = null;
    var lastColor = null;

    function report() {
        frame = null;
        var color = SAMPLE_BACKGROUND;
        var oled = color === 'rgb(0, 0, 0)' && document.querySelector('.note-oled-toggle');
        var update = (oled ? 'oled:' : '') + color;
        if (update === lastColor || typeof pycmd !== 'function') return;
        lastColor = update;
        pycmd(BACKGROUND_MESSAGE + update);
    }

    function schedule() {
        if (frame === null) frame = requestAnimationFrame(report);
    }

    var observer = new MutationObserver(schedule);
    observer.observe(document.documentElement, {
        subtree: true, attributes: true, childList: true, characterData: true
    });
    document.addEventListener('transitionend', schedule);

    window.__doomStopWatchingReviewBackground = function() {
        observer.disconnect();
        document.removeEventListener('transitionend', schedule);
        if (frame !== null) cancelAnimationFrame(frame);
        window.__doomStopWatchingReviewBackground = null;
    };
    report();
})();
"""


def _parse_background_color(color: Any) -> tuple[int, int, int] | None:
    if not isinstance(color, str):
        return None
    match = re.fullmatch(r"rgb\((\d{1,3}), (\d{1,3}), (\d{1,3})\)", color)
    if match is None:
        return None
    red, green, blue = (int(channel) for channel in match.groups())
    return (red, green, blue) if max(red, green, blue) <= 255 else None


def _set_toolbar_surrounding_bg(color: str | None) -> None:
    if mw is None or not hasattr(mw, "toolbar") or mw.toolbar is None or not hasattr(mw.toolbar, "web"):
        return
    if _oled_ui_active(_get_config()):
        color = "rgb(0, 0, 0)"
    if color:
        js = (
            "(function(){"
            f"var c = {color!r};"
            "document.documentElement.style.setProperty('background-color', c, 'important');"
            "if (document.body) document.body.style.setProperty('background-color', c, 'important');"
            "})();"
        )
    else:
        js = (
            "(function(){"
            "document.documentElement.style.removeProperty('background-color');"
            "if (document.body) document.body.style.removeProperty('background-color');"
            "})();"
        )
    mw.toolbar.web.eval(js)


def _sync_toolbar_bg(
    web: Any, is_current: Callable[[], bool], script: str = _SAMPLE_PAGE_BG_JS,
) -> None:
    if not is_current():
        return

    def apply(color: Any) -> None:
        if is_current() and _parse_background_color(color) is not None:
            _set_toolbar_surrounding_bg(color)

    web.evalWithCallback(script, apply)


def _sync_toolbar_bg_to_card() -> None:
    global _review_bg_request
    if mw is None or getattr(mw, "state", "") != "review":
        return
    web = getattr(getattr(mw, "reviewer", None), "web", None)
    if web is None:
        return
    request = _review_bg_request = uuid4().hex
    script = _WATCH_REVIEW_BACKGROUND_JS.replace(
        "SAMPLE_BACKGROUND", _SAMPLE_PAGE_BG_JS.strip().removesuffix(";"),
    ).replace("BACKGROUND_MESSAGE", json.dumps(f"{_REVIEW_BACKGROUND_MESSAGE}{request}:"))
    web.eval(script)


def _on_review_background_message(
    handled: tuple[bool, Any], message: str, context: Any,
) -> tuple[bool, Any]:
    global _review_card_rgb, _review_uses_oled
    if handled[0] or not message.startswith(_REVIEW_BACKGROUND_MESSAGE):
        return handled
    if (
        mw is not None and mw.state == "review"
        and context is getattr(mw, "reviewer", None) and _review_bg_request is not None
    ):
        request, separator, update = message.removeprefix(_REVIEW_BACKGROUND_MESSAGE).partition(":")
        if separator and request == _review_bg_request:
            color = update.removeprefix("oled:")
            rgb = _parse_background_color(color)
            oled = update.startswith("oled:") and rgb == (0, 0, 0)
            if (not color or rgb is not None) and (rgb != _review_card_rgb or oled != _review_uses_oled):
                cfg = _get_config()
                previously_oled = _oled_ui_active(cfg)
                _review_card_rgb = rgb
                _review_uses_oled = oled
                if previously_oled != _oled_ui_active(cfg):
                    _refresh_oled_ui()
                else:
                    _set_toolbar_surrounding_bg(color or None)
                    _apply_review_window_colors()
    return True, None


def _sync_toolbar_bg_to_congrats(web: Any) -> None:
    # The deck-finished screen is a separate Svelte page in the main WebView.
    if web is None:
        return

    def is_current() -> bool:
        return (
            mw is not None and mw.state == "overview" and web is mw.web
            and web.url().path().rstrip("/") == "/congrats"
        )

    if not is_current():
        return
    color = None
    cfg = _get_config()
    oled = _oled_ui_active(cfg)
    if oled or cfg.get("monokai_pro_theme", True):
        color = _ui_theme_colors(cfg, oled)["canvas"]
    script = f"""
(function() {{
    if (window.location.pathname.replace(/\\/$/, '') !== '/congrats') return '';
    var style = document.getElementById('doom-anki-congrats-canvas');
    var color = {json.dumps(color)};
    if (color) {{
        if (!style) {{
            style = document.createElement('style');
            style.id = 'doom-anki-congrats-canvas';
            document.head.appendChild(style);
        }}
        style.textContent = 'html:root, html:root body {{ background-color: ' + color + ' !important; }}';
    }} else if (style) {{
        style.remove();
    }}
    return {_SAMPLE_PAGE_BG_JS.strip()}
}})();
"""
    _sync_toolbar_bg(web, is_current, script)


def _on_reviewer_did_show_question(card: Any) -> None:
    cfg = _get_config()
    if mw and hasattr(mw, "reviewer") and hasattr(mw.reviewer, "bottom"):
        mono = _ui_mono(cfg)
        mw.reviewer.bottom.web.eval(_build_center_counts_js(mono, *_count_format(cfg, "review"), _wide_ui_font(cfg)))
    _apply_reviewer_card_appearance(is_answer=False)
    _sync_toolbar_bg_to_card()
    QTimer.singleShot(50, _sync_toolbar_bg_to_card)


def _on_reviewer_did_show_answer(card: Any) -> None:
    _apply_reviewer_card_appearance(is_answer=True)
    _sync_toolbar_bg_to_card()


# --- 1d. Center Decklist table (Deck..Review, ignoring trailing gear column) & bottom deck buttons ---

_CENTER_DECKLIST_JS = r"""
(function() {
    window.__doomDeckDigits = DOOM_COUNT_DIGITS;
    window.__doomDeckCountsMode = DOOM_COUNTS_MODE;
    window.__doomStartState = {
        total: DOOM_START_TOTAL,
        deckCount: DOOM_START_DECK_COUNT,
        hideCounts: DOOM_START_HIDE_COUNTS,
        cmd: DOOM_START_CMD,
    };

    var root = document.documentElement;
    root.setAttribute('data-doom-counts-mode', window.__doomDeckCountsMode);
    if (window.__doomDeckCountsMode !== 'blur') {
        root.removeAttribute('data-doom-counts-revealed');
    }

    function padCount(el) {
        var raw = (el.textContent || '').trim();
        var blurred = window.__doomDeckCountsMode === 'blur'
            && !document.documentElement.hasAttribute('data-doom-counts-revealed');
        var placeholder = '\u200B' + '0'.repeat(Math.max(1, window.__doomDeckDigits || 4));
        if (raw === '\u2026' || raw === '...') {
            if (blurred) {
                el.setAttribute('data-doom-loading', '1');
                if (el.textContent !== placeholder) el.textContent = placeholder;
            }
            return;
        }
        if (el.getAttribute('data-doom-loading') === '1') {
            if (el.textContent === placeholder) {
                if (!blurred) {
                    el.removeAttribute('data-doom-loading');
                    el.textContent = '\u2026';
                }
                return;
            }
            el.removeAttribute('data-doom-loading');
        }
        if (!/^\d+$/.test(raw)) return;
        var count = raw.replace(/^0+(?=\d)/, '');
        var next = count.length > 4 ? '>9999' : count.padStart(window.__doomDeckDigits, '0');
        if (next !== raw) el.textContent = next;
    }

    function ensureStartCard(tbl) {
        var existing = document.getElementById('doom-start-card');
        if (window.__doomDeckCountsMode !== 'start_studying') {
            if (existing) existing.remove();
            root.removeAttribute('data-doom-decks-open');
            return;
        }
        var st = window.__doomStartState || { total: 0, deckCount: 0, hideCounts: false, cmd: '' };
        var card = existing;
        if (!card) {
            card = document.createElement('div');
            card.id = 'doom-start-card';

            var btn = document.createElement('button');
            btn.id = 'doom-start-btn';
            btn.type = 'button';
            btn.addEventListener('click', function() {
                if (btn.disabled) return;
                var cur = window.__doomStartState;
                if (cur && cur.cmd && typeof pycmd === 'function') {
                    pycmd(cur.cmd);
                }
            });

            var done = document.createElement('div');
            done.className = 'doom-start-done';

            var toggle = document.createElement('button');
            toggle.id = 'doom-toggle-decks-btn';
            toggle.type = 'button';
            toggle.addEventListener('click', function() {
                var open = root.toggleAttribute('data-doom-decks-open');
                toggle.textContent = open ? 'Hide decks' : 'Choose deck';
                requestAnimationFrame(alignDecklist);
            });

            card.appendChild(btn);
            card.appendChild(done);
            card.appendChild(toggle);
            if (tbl && tbl.parentElement) {
                tbl.parentElement.insertBefore(card, tbl);
            } else {
                document.body.insertBefore(card, document.body.firstChild);
            }
        }
        var hasDue = st.total > 0;
        var decksOpen = root.hasAttribute('data-doom-decks-open');
        var sig = st.total + '|' + st.deckCount + '|' + (st.hideCounts ? '1' : '0') + '|' + (decksOpen ? '1' : '0');
        if (card.getAttribute('data-doom-sig') === sig) {
            return;
        }
        card.setAttribute('data-doom-sig', sig);
        card.setAttribute('data-caught-up', hasDue ? '0' : '1');
        var startBtn = card.querySelector('#doom-start-btn');
        if (startBtn) {
            startBtn.disabled = !hasDue;
            startBtn.textContent = '';
            var label = document.createElement('span');
            label.className = 'doom-start-label';
            label.textContent = 'Begin Session';
            var sep = document.createElement('span');
            sep.className = 'doom-start-sep';
            sep.textContent = ' \u00b7 ';
            var count = document.createElement('span');
            count.className = 'doom-start-count';
            count.textContent = st.total + (st.total === 1 ? ' card' : ' cards');
            var inner = document.createElement('span');
            inner.className = 'doom-start-inner';
            inner.appendChild(label);
            if (!st.hideCounts) {
                inner.appendChild(sep);
                inner.appendChild(count);
            }
            startBtn.appendChild(inner);
            startBtn.title = hasDue
                ? 'Studies the top-level deck with the most cards due, then the next, until none are left'
                : '';
        }
        var doneEl = card.querySelector('.doom-start-done');
        if (doneEl) {
            if (!hasDue) {
                doneEl.textContent = 'All caught up. No cards due.';
                doneEl.style.display = '';
            } else if (st.hideCounts) {
                doneEl.textContent = '';
                doneEl.style.display = 'none';
            } else {
                doneEl.textContent = st.deckCount === 1
                    ? 'Due in 1 deck'
                    : 'Due across ' + st.deckCount + ' decks';
                doneEl.style.display = '';
            }
        }
        var toggleBtn = card.querySelector('#doom-toggle-decks-btn');
        if (toggleBtn) {
            toggleBtn.textContent = decksOpen ? 'Hide decks' : 'Choose deck';
        }
    }

    function formatDeckTable(tbl) {
        const countHeaders = tbl.querySelectorAll('tr:first-child th.count');
        const reviewHeader = countHeaders[2];
        if (reviewHeader && reviewHeader.textContent.trim() === 'Due') {
            reviewHeader.textContent = 'Review';
        }
        // 1. Reduce excessive monospace indentation (Anki uses 6 &nbsp; per nesting level)
        var deckCells = tbl.querySelectorAll('td.decktd');
        for (var d = 0; d < deckCells.length; d++) {
            var dc = deckCells[d];
            if (dc.getAttribute('data-henry-indent') === '1') continue;
            for (var n = 0; n < dc.childNodes.length; n++) {
                var node = dc.childNodes[n];
                if (node.nodeType === 3 && node.nodeValue && node.nodeValue.indexOf('\u00a0\u00a0\u00a0\u00a0\u00a0\u00a0') !== -1) {
                    node.nodeValue = node.nodeValue.replace(/\u00a0{6}/g, '\u00a0\u00a0');
                }
            }
            dc.setAttribute('data-henry-indent', '1');
        }

        // 2. Format deck counts using the selected minimum digit count.
        // Anki marks 0 as .zero-count (gray) and non-zero as .new-count / .learn-count / .review-count (blue/red/green)
        var countCells = tbl.querySelectorAll('tr.deck td[align="end"]');
        for (var c = 0; c < countCells.length; c++) {
            var cell = countCells[c];
            var spans = cell.querySelectorAll('span:not(.bury-count)');
            if (spans.length > 0) {
                for (var s = 0; s < spans.length; s++) {
                    padCount(spans[s]);
                }
            } else {
                padCount(cell);
                if (window.__doomDeckCountsMode === 'blur' && cell.childNodes.length > 0 && !cell.querySelector('span')) {
                    var wrap = document.createElement('span');
                    wrap.textContent = cell.textContent;
                    cell.textContent = '';
                    cell.appendChild(wrap);
                }
            }
        }
    }

    function alignDecklist() {
        var viewCenter = window.innerWidth / 2.0;
        var tables = document.querySelectorAll('table');
        var foundTable = null;
        for (var i = 0; i < tables.length; i++) {
            var tbl = tables[i];
            var headerRow = tbl.querySelector('tr');
            if (!headerRow || (headerRow.querySelectorAll('th').length < 4 && !tbl.querySelector('tr.deck'))) continue;
            foundTable = tbl;
            formatDeckTable(tbl);
            ensureStartCard(tbl);
            // Center the full decklist table box itself so the rounded card container aligns at 50%
            tbl.style.transform = '';
            var r = tbl.getBoundingClientRect();
            if (r.width > 0) {
                var dx = Math.round(viewCenter - ((r.left + r.right) / 2.0));
                if (dx !== 0) {
                    tbl.style.transform = 'translateX(' + dx + 'px)';
                }
            }
            break;
        }
        if (!foundTable) {
            ensureStartCard(null);
        }
    }
    alignDecklist();
    requestAnimationFrame(alignDecklist);
    setTimeout(alignDecklist, 80);
    if (!window.__doomBlurCountsBound) {
        window.__doomBlurCountsBound = true;
        document.addEventListener('click', function(ev) {
            if (window.__doomDeckCountsMode !== 'blur') return;
            var hit = ev.target && ev.target.closest ? ev.target.closest('tr.deck td[align="end"]') : null;
            if (!hit) return;
            ev.preventDefault();
            ev.stopPropagation();
            document.documentElement.toggleAttribute('data-doom-counts-revealed');
            requestAnimationFrame(alignDecklist);
        }, true);
    }
    if (!window.__henryDecklistResize) {
        window.__henryDecklistResize = true;
        window.addEventListener('resize', alignDecklist);
        var obs = new MutationObserver(function(mutations) {
            var card = document.getElementById('doom-start-card');
            if (card && mutations.every(function(m) { return card.contains(m.target); })) {
                return;
            }
            requestAnimationFrame(alignDecklist);
        });
        obs.observe(document.body, { childList: true, subtree: true, characterData: true });
    }
})();
"""

_CENTER_DECK_BOTTOM_JS = r"""
(function() {
    function alignDeckBottom() {
        var btns = Array.prototype.slice.call(document.querySelectorAll('button'));
        if (btns.length < 2) return;
        var maxW = 0;
        for (var i = 0; i < btns.length; i++) {
            btns[i].style.minWidth = '';
            var w = btns[i].getBoundingClientRect().width;
            if (w > maxW) maxW = w;
        }
        var boxW = Math.ceil(maxW);
        for (var j = 0; j < btns.length; j++) {
            btns[j].style.minWidth = boxW + 'px';
            btns[j].style.boxSizing = 'border-box';
        }
        var container = btns[0].parentElement;
        if (container) {
            container.style.transform = '';
            var rFirst = btns[0].getBoundingClientRect();
            var rLast = btns[btns.length - 1].getBoundingClientRect();
            var center = (rFirst.left + rLast.right) / 2.0;
            var dx = Math.round((window.innerWidth / 2.0) - center);
            if (dx !== 0) {
                container.style.transform = 'translateX(' + dx + 'px)';
            }
        }
    }
    alignDeckBottom();
    requestAnimationFrame(alignDeckBottom);
    if (!window.__henryDeckBottomResize) {
        window.__henryDeckBottomResize = true;
        window.addEventListener('resize', alignDeckBottom);
    }
})();
"""


def _on_overview_did_refresh(overview: Any) -> None:
    cfg = _get_config()
    digits = _count_format(cfg, "deck")[1]
    counts_mode = _deck_counts_display(cfg)
    script = r"""
(function(digits, countsMode) {
    window.__doomOverviewCountsMode = countsMode;
    document.documentElement.setAttribute('data-doom-counts-mode', countsMode);
    if (countsMode !== 'blur') {
        document.documentElement.removeAttribute('data-doom-counts-revealed');
    }
    const study = document.getElementById('study');
    if (study && countsMode === 'start_studying') {
        study.textContent = 'Start Studying';
    }
    const table = study && study.closest('table');
    if (table) {
        for (const count of table.querySelectorAll('.new-count, .learn-count, .review-count')) {
            const raw = count.textContent.trim();
            if (!/^\d+$/.test(raw)) continue;
            const value = raw.replace(/^0+(?=\d)/, '');
            const padded = value.padStart(digits, '0');
            if (raw !== padded) count.textContent = padded;
            count.classList.toggle('doom-overview-zero', value === '0');
        }
    }
    if (!window.__doomOverviewBlurBound) {
        window.__doomOverviewBlurBound = true;
        document.addEventListener('click', function(ev) {
            if (window.__doomOverviewCountsMode !== 'blur') return;
            const hit = ev.target && ev.target.closest
                ? ev.target.closest('.new-count, .learn-count, .review-count, .bury-count')
                : null;
            if (!hit) return;
            ev.preventDefault();
            ev.stopPropagation();
            document.documentElement.toggleAttribute('data-doom-counts-revealed');
        }, true);
    }
})(DOOM_COUNT_DIGITS, DOOM_COUNTS_MODE);
"""
    overview.web.eval(
        script.replace("DOOM_COUNT_DIGITS", str(digits))
              .replace("DOOM_COUNTS_MODE", json.dumps(counts_mode))
    )


def _on_deck_browser_did_render(deck_browser: Any) -> None:
    cfg = _get_config()
    if hasattr(deck_browser, "web"):
        counts_mode = _deck_counts_display(cfg)
        due_decks = _top_level_due_decks() if counts_mode == "start_studying" else []
        total_due = sum(d[2] for d in due_decks)
        script = (
            _CENTER_DECKLIST_JS
            .replace("DOOM_COUNT_DIGITS", str(_count_format(cfg, "deck")[1]))
            .replace("DOOM_COUNTS_MODE", json.dumps(counts_mode))
            .replace("DOOM_START_TOTAL", str(total_due))
            .replace("DOOM_START_DECK_COUNT", str(len(due_decks)))
            .replace("DOOM_START_HIDE_COUNTS", "true" if cfg.get("begin_session_hide_counts", False) is True else "false")
            .replace("DOOM_START_CMD", json.dumps(_START_STUDYING_MESSAGE))
        )
        deck_browser.web.eval(script)
        _sync_deckbrowser_backing_color()
    if hasattr(deck_browser, "bottom") and hasattr(deck_browser.bottom, "web"):
        deck_browser.bottom.web.eval(_CENTER_DECK_BOTTOM_JS)


# --- 1c. Hide layout-shifting scrollbar in reviewer so card content stays 100% centered (wheel/keyboard scroll still works) ---

_OVERLAY_SCROLLBAR_CSS = """
<style>
html, body {
    scrollbar-width: none !important;
}
::-webkit-scrollbar {
    width: 0px !important;
    height: 0px !important;
    display: none !important;
}
</style>
"""


_MONOKAI_PRO_WEB_DARK_TOKENS = """
    --canvas: #2D2A2E !important;
    --canvas-elevated: #221F22 !important;
    --canvas-glass: #221F22 !important;
    --canvas-inset: #19181A !important;
    --canvas-overlay: #221F22 !important;
    --canvas-code: #221F22 !important;
    --fg: #FCFCFA !important;
    --fg-subtle: #C1C0C0 !important;
    --fg-disabled: #727072 !important;
    --fg-faint: #5B595C !important;
    --fg-link: #78DCE8 !important;
    --border: #403E41 !important;
    --border-subtle: #403E41 !important;
    --border-strong: #5B595C !important;
    --border-focus: #78DCE8 !important;
    --focus-color: #78DCE8 !important;
    --button-bg: #403E41 !important;
    --button-gradient-start: #403E41 !important;
    --button-gradient-end: #403E41 !important;
    --button-hover-bg: #5B595C !important;
    --button-hover-border: #5B595C !important;
    --button-active-bg: #5B595C !important;
    --button-disabled: rgba(64, 62, 65, 0.5) !important;
    --button-primary-bg: #1C8CA8 !important;
    --button-primary-gradient-start: #1C8CA8 !important;
    --button-primary-gradient-end: #1C8CA8 !important;
    --button-primary-disabled: rgba(28, 140, 168, 0.45) !important;
    --scrollbar-bg: #403E41 !important;
    --scrollbar-bg-hover: #5B595C !important;
    --scrollbar-bg-active: #727072 !important;
    --shadow: #19181A !important;
    --shadow-inset: #19181A !important;
    --shadow-subtle: #221F22 !important;
    --shadow-focus: #78DCE8 !important;
    --accent: #78DCE8 !important;
    --accent-card: #78DCE8 !important;
    --accent-note: #A9DC76 !important;
    --accent-danger: #FF6188 !important;
    --flag-1: #FF6188 !important;
    --flag-2: #FC9867 !important;
    --flag-3: #A9DC76 !important;
    --flag-4: #78DCE8 !important;
    --flag-5: #FF6188 !important;
    --flag-6: #78DCE8 !important;
    --flag-7: #AB9DF2 !important;
    --state-new: #78DCE8 !important;
    --state-learn: #FF6188 !important;
    --state-review: #A9DC76 !important;
    --state-buried: #FC9867 !important;
    --state-suspended: #FFD866 !important;
    --state-marked: #AB9DF2 !important;
    --highlight-bg: rgba(120, 220, 232, 0.22) !important;
    --highlight-fg: #FCFCFA !important;
    --selected-bg: #403E41 !important;
    --selected-fg: #FCFCFA !important;
    --new-count: #78DCE8 !important;
    --learn-count: #FF6188 !important;
    --review-count: #A9DC76 !important;
"""

_MONOKAI_PRO_WEB_CSS = """
<style id="henry-monokai-pro-theme">
/* Monokai Pro Light (matching Remnesis Light) */
:root {
    --canvas: #FAF4F2 !important;
    --canvas-elevated: #EDE7E5 !important;
    --canvas-glass: #EDE7E5 !important;
    --canvas-inset: #E6DFDD !important;
    --canvas-overlay: #FAF4F2 !important;
    --canvas-code: #EDE7E5 !important;
    --fg: #29242A !important;
    --fg-subtle: #706B6E !important;
    --fg-disabled: #918C8E !important;
    --fg-faint: #A59FA2 !important;
    --fg-link: #1C8CA8 !important;
    --border: #E0DAD9 !important;
    --border-subtle: #E0DAD9 !important;
    --border-strong: #C9C2C0 !important;
    --border-focus: #1C8CA8 !important;
    --focus-color: #1C8CA8 !important;
    --button-bg: #EDE7E5 !important;
    --button-gradient-start: #EDE7E5 !important;
    --button-gradient-end: #EDE7E5 !important;
    --button-hover-bg: #E0DAD9 !important;
    --button-hover-border: #C9C2C0 !important;
    --button-active-bg: #D5CECC !important;
    --button-disabled: rgba(224, 218, 217, 0.55) !important;
    --button-primary-bg: #1C8CA8 !important;
    --button-primary-gradient-start: #1C8CA8 !important;
    --button-primary-gradient-end: #1C8CA8 !important;
    --button-primary-disabled: rgba(28, 140, 168, 0.45) !important;
    --scrollbar-bg: #E0DAD9 !important;
    --scrollbar-bg-hover: #C9C2C0 !important;
    --scrollbar-bg-active: #918C8E !important;
    --shadow: #E0DAD9 !important;
    --shadow-inset: #C9C2C0 !important;
    --shadow-subtle: #E6DFDD !important;
    --shadow-focus: #1C8CA8 !important;
    --accent: #1C8CA8 !important;
    --accent-card: #1C8CA8 !important;
    --accent-note: #269D69 !important;
    --accent-danger: #E14775 !important;
    --flag-1: #E14775 !important;
    --flag-2: #E16032 !important;
    --flag-3: #269D69 !important;
    --flag-4: #1C8CA8 !important;
    --flag-5: #E14775 !important;
    --flag-6: #1C8CA8 !important;
    --flag-7: #7058BE !important;
    --state-new: #1C8CA8 !important;
    --state-learn: #E14775 !important;
    --state-review: #269D69 !important;
    --state-buried: #E16032 !important;
    --state-suspended: #B58900 !important;
    --state-marked: #7058BE !important;
    --highlight-bg: rgba(28, 140, 168, 0.16) !important;
    --highlight-fg: #29242A !important;
    --selected-bg: #E0DAD9 !important;
    --selected-fg: #29242A !important;
    --new-count: #1C8CA8 !important;
    --learn-count: #E14775 !important;
    --review-count: #269D69 !important;
}

/* Monokai Pro Dark (matching Remnesis Dark) */
:root.night-mode, .nightMode, body.nightMode {
DARK_WEB_TOKENS
}

body.nightMode, .nightMode body {
    background-color: #2D2A2E !important;
    color: #FCFCFA !important;
}
/* Keep top toolbar pill consistent Monokai Pro dark chrome (#221F22) across decklist & reviewer, borderless */
body.nightMode.fancy .toolbar,
body.nightMode.fancy.flat .toolbar,
body.nightMode.fancy:not(.flat) .toolbar {
    background: #221F22 !important;
    border: none !important;
}
body.nightMode .new-count { color: #78DCE8 !important; }
body.nightMode .learn-count { color: #FF6188 !important; }
body.nightMode .review-count { color: #A9DC76 !important; }
body.nightMode a.hitem:hover { background-color: #403E41 !important; border-radius: 6px; }

/* 5-state Monokai Pro Sync indicator: Blue=local, Red=remote, Purple=both, Yellow=full sync */
body.nightMode a#sync.full-sync,
body.nightMode a#sync[data-henry-sync="full"] { color: #FFD866 !important; }
body.nightMode a#sync[data-henry-sync="local"] { color: #78DCE8 !important; }
body.nightMode a#sync[data-henry-sync="remote"] { color: #FF6188 !important; }
body.nightMode a#sync[data-henry-sync="both"] { color: #AB9DF2 !important; }
body.nightMode a#sync[data-henry-sync="synced"] { color: #FCFCFA !important; }

body:not(.nightMode) a#sync.full-sync,
body:not(.nightMode) a#sync[data-henry-sync="full"] { color: #B58900 !important; }
body:not(.nightMode) a#sync[data-henry-sync="local"] { color: #1C8CA8 !important; }
body:not(.nightMode) a#sync[data-henry-sync="remote"] { color: #E14775 !important; }
body:not(.nightMode) a#sync[data-henry-sync="both"] { color: #7058BE !important; }
body:not(.nightMode) a#sync[data-henry-sync="synced"] { color: #29242A !important; }

/* Light mode toolbar consistency, borderless */
body:not(.nightMode).fancy .toolbar,
body:not(.nightMode).fancy.flat .toolbar,
body:not(.nightMode).fancy:not(.flat) .toolbar {
    background: #EDE7E5 !important;
    border: none !important;
}
</style>
""".replace("DARK_WEB_TOKENS", _MONOKAI_PRO_WEB_DARK_TOKENS.strip())


_OLED_WEB_CSS = """
:root[data-doom-oled-ui], :root[data-doom-oled-ui] body {
DARK_WEB_TOKENS
    color-scheme: dark;
    --bs-body-bg: var(--canvas) !important;
    --bs-body-color: var(--fg) !important;
    --bs-border-color: var(--border) !important;
    background-color: #000000 !important;
    color: var(--fg) !important;
}
:root[data-doom-oled-ui] body.fancy .toolbar,
:root[data-doom-oled-ui] body.fancy table {
    background: #000000 !important;
}
:root[data-doom-oled-ui] body.fancy tr.deck.current td {
    background: #171619 !important;
}
:root[data-doom-oled-ui] body.fancy tr.deck:hover td {
    background: #211F23 !important;
}
:root[data-doom-oled-ui] body .new-count:not(.zero-count):not(.doom-overview-zero) {
    color: var(--new-count) !important;
}
:root[data-doom-oled-ui] body .learn-count:not(.zero-count):not(.doom-overview-zero) {
    color: var(--learn-count) !important;
}
:root[data-doom-oled-ui] body .review-count:not(.zero-count):not(.doom-overview-zero) {
    color: var(--review-count) !important;
}
:root[data-doom-oled-ui] body .zero-count,
:root[data-doom-oled-ui] body .doom-overview-zero {
    color: var(--fg-disabled) !important;
}
:root[data-doom-oled-ui] body a.hitem:not(#sync) {
    color: var(--fg) !important;
}
:root[data-doom-oled-ui] body a.hitem:hover {
    background: var(--button-hover-bg) !important;
}
:root[data-doom-oled-ui] body button {
    --canvas: var(--button-bg);
    color: var(--fg);
}
/* Deck screen bottom buttons share the toolbar pill and Begin Session look. */
:root[data-doom-oled-ui][data-doom-deck-bottom] body button {
    background: #000000 !important;
    border-color: transparent !important;
    border-radius: var(--border-radius-medium, 12px) !important;
    font-weight: bold !important;
    box-shadow: 0px 2px 1px -1px rgba(20,20,20,.2), 0px 1px 1px 0px rgba(20,20,20,.14), 0px 1px 3px 0px rgba(20,20,20,.12) !important;
}
:root[data-doom-oled-ui][data-doom-deck-bottom] body button:hover,
:root[data-doom-oled-ui][data-doom-deck-bottom] body button:focus-visible {
    background: var(--button-hover-bg) !important;
    border-color: var(--border-subtle) !important;
}
""".replace("DARK_WEB_TOKENS", _MONOKAI_PRO_WEB_DARK_TOKENS.strip())


def _oled_web_script(cfg: dict[str, Any], enabled: bool) -> str:
    css = _theme_css(_OLED_WEB_CSS, cfg, oled=True) if enabled else ""
    if enabled:
        deck = _configured_colors(cfg, "deck_colors", "dark", _DECK_COLOR_DEFAULTS["dark"])
        css += (
            ":root[data-doom-oled-ui] body {"
            f"--new-count: {deck['new']} !important; --learn-count: {deck['learn']} !important; "
            f"--review-count: {deck['due']} !important; }}"
        )
        css += _review_rating_rules(cfg, "dark", ":root[data-doom-oled-ui] body")
    return f"""
(function() {{
    var root = document.documentElement;
    var style = document.getElementById('doom-anki-oled-ui');
    var css = {json.dumps(css)};
    root.toggleAttribute('data-doom-oled-ui', !!css);
    if (!css) {{
        if (style) style.remove();
        return;
    }}
    if (!style) {{
        style = document.createElement('style');
        style.id = 'doom-anki-oled-ui';
        document.head.appendChild(style);
    }}
    if (style.textContent !== css) style.textContent = css;
}})();
"""


def _is_card_context(context: Any) -> bool:
    return any(cls.__name__ in {"Reviewer", "Previewer", "CardLayout"} for cls in type(context).__mro__)


def _is_card_webview(web: Any) -> bool:
    if getattr(mw, "state", "") == "review" and web is getattr(getattr(mw, "reviewer", None), "web", None):
        return True
    return _is_card_context(getattr(web, "_bridge_context", None))


def _sync_oled_webview(web: Any) -> None:
    if not _is_card_webview(web):
        cfg = _get_config()
        web.eval(_oled_web_script(cfg, _oled_ui_active(cfg)))


def _sync_deckbrowser_backing_color() -> None:
    web = getattr(getattr(mw, "deckBrowser", None), "web", None)
    if web is None:
        return
    # Qt paints the reserved viewport gutters with the page backing color.
    page = web.page()
    current = page.backgroundColor()
    previous = getattr(web, "_doom_anki_deck_backing", None)
    black = QColor("#000000")
    if mw.state == "deckBrowser" and _oled_ui_active(_get_config()):
        if current != black:
            web._doom_anki_deck_backing = current
            page.setBackgroundColor(black)
    elif previous is not None:
        if current == black:
            page.setBackgroundColor(previous)
        web._doom_anki_deck_backing = None


def _refresh_oled_ui() -> None:
    from aqt.webview import AnkiWebView

    app = QApplication.instance()
    if mw is None or app is None:
        return
    cfg = _get_config()
    script = _oled_web_script(cfg, _oled_ui_active(cfg))
    for web in app.allWidgets():
        if isinstance(web, AnkiWebView) and not _is_card_webview(web):
            web.eval(script)
    _sync_deckbrowser_backing_color()
    _apply_qt_monokai_theme()
    _apply_sync_badge(_current_sync_state)
    if mw.state == "review" and _review_card_rgb is not None:
        red, green, blue = _review_card_rgb
        _set_toolbar_surrounding_bg(f"rgb({red}, {green}, {blue})")
    else:
        _set_toolbar_surrounding_bg(None)
        _sync_toolbar_bg_to_congrats(getattr(mw, "web", None))


_CARD_APPEARANCE_CSS = """
<style id="doom-anki-card-appearance">
/* OLED black card background for any note type */
html.doom-card-oled.doom-card-oled,
html.doom-card-oled.doom-card-oled body,
html.doom-card-oled.doom-card-oled body.card,
html.doom-card-oled.doom-card-oled .card {
    background-color: #000000 !important;
    background-image: none !important;
    --rem-base: #000000;
}
html.doom-card-oled.doom-card-oled #qa,
html.doom-card-oled.doom-card-oled .remnesis-card .remnesis-extra {
    background-color: transparent !important;
}
/* Added only when the template would leave dark text on black. */
html.doom-card-oled.doom-card-oled-text body,
html.doom-card-oled.doom-card-oled-text .card {
    color: #FCFCFA !important;
}
/* Compact cards. The plain button keeps Anki's own button style. */
[data-doom-compact-hidden="1"] {
    display: none !important;
}
button.doom-compact-toggle {
    display: block;
    width: fit-content;
    margin: 12px auto 6px;
}
/* AnKing note types: Extra sits in the resource button row and opens like the others. */
html.doom-anking-compact :is(#anking-extra-oled, #anking-extra-normal, #anking-extra-panel) {
    display: inline;
}
html.doom-anking-compact #anking-extra-button[aria-expanded="true"] {
    display: block;
    width: 50%;
    margin: 10px auto 0;
    font-weight: bold;
    background: #ababab;
    color: black !important;
}
</style>
"""

_CARD_APPEARANCE_JS = r"""
(function(oled, night, mode, isAnswer) {
    var root = document.documentElement;

    function hasVisibleContent(el) {
        if (!el) return false;
        if ((el.textContent || '').trim().length > 0) return true;
        return Boolean(el.querySelector && el.querySelector('img, video, audio, svg, table, iframe, canvas, mjx-container'));
    }

    function isBoilerplate(el) {
        if (!el || el.nodeType !== 1) return true;
        if (/^(SCRIPT|STYLE|LINK|BR|HR)$/.test(el.tagName)) return true;
        if (el.hidden || el.getAttribute('aria-hidden') === 'true') return true;
        if (el.matches('.timer, #tags-container, .ankihub-view-note, #popup-container, .banner-ome, #one-by-one, [id="1by1-btns"], #pic, .hintBtn, [data-doom-compact-toggle], .note-oled-toggle, .note-appearance-options, .note-appearance-dismiss')) {
            return true;
        }
        // Logo links, such as the AnKing badge, are decoration.
        if (el.tagName === 'A' && !el.textContent.trim()) return true;
        if (window.getComputedStyle(el).display === 'none') return true;
        return !hasVisibleContent(el);
    }

    function applyOled() {
        root.classList.toggle('doom-card-oled', oled);
        root.classList.remove('anking-oled', 'remnesis-oled', 'doom-card-oled-text');
        // Templates keep their readable dark colors behind Anki's night mode classes.
        var force = oled && !night;
        if (force || (root.hasAttribute('data-doom-forced-night') && !night)) {
            root.classList.toggle('night-mode', force);
            document.body.classList.toggle('nightMode', force);
            document.body.classList.toggle('night_mode', force);
        }
        root.toggleAttribute('data-doom-forced-night', force);
        var style = document.getElementById('doom-anki-card-appearance');
        if (style && style.parentNode.lastElementChild !== style) style.parentNode.appendChild(style);
        if (oled) {
            var rgb = (getComputedStyle(document.body).color.match(/[\d.]+/g) || []).map(Number);
            if (rgb.length >= 3 && 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2] < 110) {
                root.classList.add('doom-card-oled-text');
            }
        }
    }

    function cleanupCompact(qa) {
        qa.querySelectorAll('[data-doom-compact-toggle]').forEach(function(btn) { btn.remove(); });
        qa.querySelectorAll('[data-doom-compact-hidden]').forEach(function(el) {
            el.removeAttribute('data-doom-compact-hidden');
        });
        qa.querySelectorAll('[data-doom-compact-wrap]').forEach(function(wrap) {
            wrap.replaceWith.apply(wrap, Array.from(wrap.childNodes));
        });
        qa.querySelectorAll('[data-doom-compact-hint]').forEach(function(hint) {
            var opened = hint.getAttribute('data-doom-compact-hint') === 'opened';
            hint.removeAttribute('data-doom-compact-hint');
            if (hintIsOpen(hint) === opened) hint.querySelector('button').click();
        });
    }

    function hintIsOpen(hint) {
        var panel = hint.querySelector('div');
        return !panel.hidden && window.getComputedStyle(panel).display !== 'none';
    }

    function ankingIcon(qa) {
        var existing = qa.querySelector('.button-general img[src*="AnKingIcon"]');
        var sources = ['_AnKingIconSmall.png', existing ? existing.getAttribute('src') : '_AnKingIcon.png'];
        var icon = document.createElement('img');
        icon.alt = '';
        icon.style.height = '12px';
        icon.onerror = function() {
            if (sources.length) icon.src = sources.shift();
            else icon.remove();
        };
        icon.src = sources.shift();
        return icon;
    }

    function insertCompactToggle(target, label, anking) {
        var hidden = [target];
        // AnKing puts a line break after Extra that would push its button away from the others.
        var next = target.nextElementSibling;
        if (anking && next && next.tagName === 'BR') hidden.push(next);
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.setAttribute('data-doom-compact-toggle', '1');
        if (anking) {
            btn.className = 'button-general';
            btn.append(ankingIcon(target.closest('#qa')), ' ' + label);
        } else {
            btn.className = 'doom-compact-toggle';
            btn.textContent = label;
        }
        function setOpen(open) {
            hidden.forEach(function(el) {
                if (open) el.removeAttribute('data-doom-compact-hidden');
                else el.setAttribute('data-doom-compact-hidden', '1');
            });
            btn.setAttribute('aria-expanded', String(open));
            if (anking) btn.classList.toggle('expanded-button', open);
        }
        btn.addEventListener('click', function(event) {
            event.preventDefault();
            event.stopPropagation();
            setOpen(btn.getAttribute('aria-expanded') !== 'true');
        });
        setOpen(false);
        target.parentNode.insertBefore(btn, target);
    }

    // Newer AnKing templates ship a hidden Extra button. Use it so the H key keeps working.
    function setAnkingExtra(qa, compact) {
        var button = qa.querySelector('#anking-extra-button');
        var content = qa.querySelector('#anking-extra-content');
        var panel = qa.querySelector('#anking-extra-panel');
        if (window.noteOLEDState) window.noteOLEDState['anking-oled-desktop-extra-compact'] = compact;
        root.classList.toggle('anking-extra-compact', compact);
        root.classList.toggle('doom-anking-compact', compact);
        if (!button || !content) return false;
        var home = qa.querySelector(compact ? '#anking-extra-oled' : '#anking-extra-normal');
        if (panel && home && panel.parentNode !== home) home.appendChild(panel);
        button.setAttribute('aria-expanded', 'false');
        content.hidden = compact;
        var icon = button.querySelector('img');
        if (compact && icon && !icon.hasAttribute('data-doom-icon')) {
            var small = ankingIcon(qa);
            small.setAttribute('data-doom-icon', '1');
            icon.replaceWith(small);
        }
        return true;
    }

    function firstVisibleAfter(children, start) {
        for (var i = start + 1; i < children.length; i++) {
            if (!isBoilerplate(children[i])) return i;
        }
        return -1;
    }

    // Loose text and line breaks after the answer need a wrapper before they can be folded.
    function wrapAfter(container, node) {
        var nodes = Array.from(container.childNodes);
        function nextTag(tag) {
            return nodes.findIndex(function(n, i) { return i > nodes.indexOf(node) && n.nodeName === tag; });
        }
        // A divider marks the end of the answer better than a line break inside it.
        var split = nextTag('HR');
        if (split < 0) split = nextTag('BR');
        if (split < 0) return null;
        var trailing = nodes.slice(split + 1).filter(function(n) {
            return !(n.nodeType === 8 || (n.nodeType === 1 && /^(SCRIPT|STYLE|LINK)$/.test(n.tagName)));
        });
        while (trailing.length && !hasVisibleContent(trailing[0])) trailing.shift();
        // A second clozed line is part of the answer, not an extra field.
        if (!trailing.length || trailing.some(function(n) {
            return n.nodeType === 1 && (n.matches('.cloze, .cloze-inactive') || n.querySelector('.cloze, .cloze-inactive'));
        })) return null;
        var wrap = document.createElement('div');
        wrap.setAttribute('data-doom-compact-wrap', '1');
        container.insertBefore(wrap, trailing[0]);
        trailing.forEach(function(n) { wrap.appendChild(n); });
        return wrap;
    }

    function findGenericTarget(qa) {
        var container = qa;
        for (;;) {
            var inner = Array.from(container.children).filter(function(c) {
                return !/^(SCRIPT|STYLE|LINK)$/.test(c.tagName);
            });
            var loose = Array.from(container.childNodes).some(function(n) {
                return n.nodeType === 3 && n.nodeValue.trim();
            });
            if (loose || inner.length !== 1 || inner[0].tagName !== 'DIV' || inner[0].classList.contains('cloze')) break;
            container = inner[0];
        }
        var children = Array.from(container.children);
        var clozes = container.querySelectorAll('.cloze, .cloze-inactive');
        if (clozes.length) {
            // Start after the last clozed block so no part of the answer is folded away.
            var last = clozes[clozes.length - 1];
            if (last.parentNode === container) return wrapAfter(container, last);
            while (last.parentNode !== container) last = last.parentNode;
            var found = firstVisibleAfter(children, children.indexOf(last));
            return found >= 0 ? children[found] : null;
        }
        var line = container.querySelector(':scope > hr#answer') || container.querySelector(':scope > hr');
        if (!line) return null;
        var first = firstVisibleAfter(children, children.indexOf(line));
        if (first < 0) return null;
        // After the answer line, the first block is the answer itself.
        var second = firstVisibleAfter(children, first);
        return second >= 0 ? children[second] : null;
    }

    function applyCompact(qa) {
        cleanupCompact(qa);
        if (mode === 'template') {
            // Put back only what an earlier card or setting changed.
            if (window.__doomAnkingExtra) setAnkingExtra(qa, false);
            window.__doomAnkingExtra = false;
            return;
        }
        var compact = mode === 'compact';
        window.__doomAnkingExtra = compact;
        var native = setAnkingExtra(qa, compact);
        if (!isAnswer || native) return;

        var extra = qa.querySelector('#extra');
        var extraHint = extra && extra.closest('.hintBtn');
        if (extraHint) {
            // This template already folds Extra into a button.
            if (!compact && !hintIsOpen(extraHint)) {
                extraHint.setAttribute('data-doom-compact-hint', 'opened');
                extraHint.querySelector('button').click();
            }
            return;
        }
        if (!compact) return;
        if (extra) {
            if (hasVisibleContent(extra)) {
                insertCompactToggle(extra, 'Extra', Boolean(document.querySelector('.button-general')));
            }
            return;
        }
        var open = Array.from(qa.querySelectorAll('.hintBtn')).find(function(hint) {
            return hint.querySelector('button') && hint.querySelector('div') && hintIsOpen(hint);
        });
        if (open) {
            open.setAttribute('data-doom-compact-hint', 'closed');
            open.querySelector('button').click();
            return;
        }
        // Button layouts such as AnKing without an Extra field have nothing left to fold.
        // Templates with their own fold buttons, such as Remnesis, already look after themselves.
        if (qa.querySelector('.hintBtn, .button-general, button[aria-controls][aria-expanded]')) return;
        var target = findGenericTarget(qa);
        if (target) insertCompactToggle(target, target.classList.contains('mycomments') ? 'Comment' : 'Extra', false);
    }

    function apply(fresh) {
        try {
            applyOled();
            var qa = document.getElementById('qa');
            if (!qa) return;
            // Do not fold a field the user has just opened when only OLED changed.
            var key = mode + ':' + isAnswer;
            var marker = qa.firstElementChild;
            if (!fresh && marker && marker.__doomCompact === key) return;
            applyCompact(qa);
            if (qa.firstElementChild) qa.firstElementChild.__doomCompact = key;
        } catch (error) {
            console.error('Doom Anki card appearance:', error);
        }
    }

    apply(false);
    // MathJax and external scripts can delay a card. Run again once Anki has finished drawing it.
    if (DOOM_NEW_CARD && typeof _queueAction === 'function') _queueAction(function() { apply(true); });
})(DOOM_OLED_FLAG, DOOM_NIGHT_FLAG, DOOM_COMPACT_MODE, DOOM_IS_ANSWER_FLAG);
"""


def _apply_reviewer_card_appearance(is_answer: bool | None = None) -> None:
    if mw is None or getattr(mw, "state", "") != "review":
        return
    reviewer = getattr(mw, "reviewer", None)
    web = getattr(reviewer, "web", None)
    if web is None:
        return
    new_card = is_answer is not None
    if is_answer is None:
        is_answer = getattr(reviewer, "state", "") == "answer"
    cfg = _get_config()
    mode = _card_compact_rule(cfg, getattr(reviewer, "card", None)) or _compact_mode(cfg)
    values = {
        "DOOM_NEW_CARD": new_card,
        "DOOM_OLED_FLAG": _oled_ui_active(cfg),
        "DOOM_NIGHT_FLAG": bool(theme_manager.night_mode),
        "DOOM_COMPACT_MODE": mode,
        "DOOM_IS_ANSWER_FLAG": bool(is_answer),
    }
    script = _CARD_APPEARANCE_JS
    for name, value in values.items():
        script = script.replace(name, json.dumps(value))
    web.eval(script)


def _toggle_oled_ui() -> None:
    global _oled_ui_override
    if mw is None or mw.state not in ("deckBrowser", "overview", "review"):
        return
    cfg = dict(_get_config())
    enabled = not _oled_ui_active(cfg)
    _oled_ui_override = enabled
    cfg["oled_ui_default"] = enabled
    mw.addonManager.writeConfig(__name__, cfg)
    _refresh_oled_ui()
    _apply_reviewer_card_appearance()


def _toggle_compact_card() -> None:
    if mw is None or mw.state not in ("deckBrowser", "overview", "review"):
        return
    from aqt.utils import tooltip

    cfg = dict(_get_config())
    # Turning Compact off returns to the mode used before, which can be Show or the template default.
    if _compact_mode(cfg) == "compact":
        previous = cfg.get("_compact_card_previous")
        cfg["compact_card_mode"] = previous if previous in ("template", "show") else "template"
    else:
        cfg["_compact_card_previous"] = _compact_mode(cfg)
        cfg["compact_card_mode"] = "compact"
    mw.addonManager.writeConfig(__name__, cfg)
    _apply_reviewer_card_appearance()
    label = "Compact cards: " + ("On" if cfg["compact_card_mode"] == "compact" else "Off")
    if mw.state != "review":
        tooltip(label)
        return
    card = getattr(mw.reviewer, "card", None)
    if _card_compact_rule(cfg, card) is not None:
        tooltip(f"{label}. {html.escape(card.note_type()['name'])} has its own setting.")


def _build_deck_counts_mode_css(mode: str, cfg: dict[str, Any], *, is_overview: bool) -> str:
    dark_deck = _configured_colors(cfg, "deck_colors", "dark", _DECK_COLOR_DEFAULTS["dark"])
    light_deck = _configured_colors(cfg, "deck_colors", "light", _DECK_COLOR_DEFAULTS["light"])
    if mode == "blur":
        if is_overview:
            return f"""
<style id="doom-anki-counts-mode-style">
:root[data-doom-counts-mode="blur"] table:has(#study) :is(.new-count, .learn-count, .review-count) {{
    display: inline-block !important;
    filter: blur(5.5px) !important;
    cursor: pointer !important;
    user-select: none !important;
    -webkit-user-select: none !important;
    transition: filter 0.18s ease !important;
    padding: 0 3px !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) table:has(#study) .bury-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) .bury-count {{
    display: none !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):is(.night-mode, [data-doom-oled-ui]) table:has(#study) .new-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode table:has(#study) .new-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode table:has(#study) .new-count.doom-overview-zero {{
    color: {dark_deck['new']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):is(.night-mode, [data-doom-oled-ui]) table:has(#study) .learn-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode table:has(#study) .learn-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode table:has(#study) .learn-count.doom-overview-zero {{
    color: {dark_deck['learn']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):is(.night-mode, [data-doom-oled-ui]) table:has(#study) .review-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode table:has(#study) .review-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode table:has(#study) .review-count.doom-overview-zero {{
    color: {dark_deck['due']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) table:has(#study) .new-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) table:has(#study) .new-count.doom-overview-zero {{
    color: {light_deck['new']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) table:has(#study) .learn-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) table:has(#study) .learn-count.doom-overview-zero {{
    color: {light_deck['learn']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) table:has(#study) .review-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) table:has(#study) .review-count.doom-overview-zero {{
    color: {light_deck['due']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) table:has(#study) :is(.new-count, .learn-count, .review-count):hover {{
    filter: blur(4.4px) !important;
}}
:root[data-doom-counts-mode="blur"][data-doom-counts-revealed] table:has(#study) :is(.new-count, .learn-count, .review-count, .bury-count) {{
    filter: none !important;
    cursor: pointer !important;
}}
</style>
"""
        return f"""
<style id="doom-anki-counts-mode-style">
:root[data-doom-counts-mode="blur"] tr.deck td[align="end"] {{
    cursor: pointer !important;
    user-select: none !important;
    -webkit-user-select: none !important;
}}
:root[data-doom-counts-mode="blur"] tr.deck td[align="end"] > span:not(.bury-count) {{
    display: inline-block !important;
    filter: blur(5.5px) !important;
    transition: filter 0.18s ease !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) tr.deck td[align="end"] .bury-count,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) .bury-count {{
    display: none !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):is(.night-mode, [data-doom-oled-ui]) tr.deck > td.decktd + td[align="end"],
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):is(.night-mode, [data-doom-oled-ui]) tr.deck > td.decktd + td[align="end"] *,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode tr.deck > td.decktd + td[align="end"],
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode tr.deck > td.decktd + td[align="end"] *,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode tr.deck > td.decktd + td[align="end"] .zero-count {{
    color: {dark_deck['new']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):is(.night-mode, [data-doom-oled-ui]) tr.deck > td.decktd + td[align="end"] + td[align="end"],
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):is(.night-mode, [data-doom-oled-ui]) tr.deck > td.decktd + td[align="end"] + td[align="end"] *,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode tr.deck > td.decktd + td[align="end"] + td[align="end"],
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode tr.deck > td.decktd + td[align="end"] + td[align="end"] *,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode tr.deck > td.decktd + td[align="end"] + td[align="end"] .zero-count {{
    color: {dark_deck['learn']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):is(.night-mode, [data-doom-oled-ui]) tr.deck > td.decktd + td[align="end"] + td[align="end"] + td[align="end"],
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):is(.night-mode, [data-doom-oled-ui]) tr.deck > td.decktd + td[align="end"] + td[align="end"] + td[align="end"] *,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode tr.deck > td.decktd + td[align="end"] + td[align="end"] + td[align="end"],
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode tr.deck > td.decktd + td[align="end"] + td[align="end"] + td[align="end"] *,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) body.nightMode tr.deck > td.decktd + td[align="end"] + td[align="end"] + td[align="end"] .zero-count {{
    color: {dark_deck['due']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) tr.deck > td.decktd + td[align="end"],
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) tr.deck > td.decktd + td[align="end"] *,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) tr.deck > td.decktd + td[align="end"] .zero-count {{
    color: {light_deck['new']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) tr.deck > td.decktd + td[align="end"] + td[align="end"],
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) tr.deck > td.decktd + td[align="end"] + td[align="end"] *,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) tr.deck > td.decktd + td[align="end"] + td[align="end"] .zero-count {{
    color: {light_deck['learn']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) tr.deck > td.decktd + td[align="end"] + td[align="end"] + td[align="end"],
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) tr.deck > td.decktd + td[align="end"] + td[align="end"] + td[align="end"] *,
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]):not(.night-mode):not([data-doom-oled-ui]) body:not(.nightMode) tr.deck > td.decktd + td[align="end"] + td[align="end"] + td[align="end"] .zero-count {{
    color: {light_deck['due']} !important;
}}
:root[data-doom-counts-mode="blur"]:not([data-doom-counts-revealed]) tr.deck td[align="end"]:hover > span:not(.bury-count) {{
    filter: blur(4.4px) !important;
}}
:root[data-doom-counts-mode="blur"][data-doom-counts-revealed] tr.deck td[align="end"] > span {{
    filter: none !important;
}}
</style>
"""

    if mode == "start_studying":
        dark_colors = _ui_theme_colors(cfg, oled=False) if _default_theme_mode() == "dark" else _configured_colors(cfg, "theme_colors", "dark", _THEME_DEFAULTS["dark"])
        light_colors = _configured_colors(cfg, "theme_colors", "light", _THEME_DEFAULTS["light"])
        dark_accent = dark_colors["accent"]
        dark_chrome = dark_colors["chrome"]
        dark_text = dark_colors["text"]
        dark_muted = dark_colors["muted"]
        dark_controls = dark_colors["controls"]
        light_accent = light_colors["accent"]
        light_chrome = light_colors["chrome"]
        light_text = light_colors["text"]
        light_muted = light_colors["muted"]
        light_controls = light_colors["controls"]

        if is_overview:
            return f"""
<style id="doom-anki-counts-mode-style">
:root[data-doom-counts-mode="start_studying"] table:has(#study) td:has(.new-count, .learn-count, .review-count),
:root[data-doom-counts-mode="start_studying"] table:has(#study) tr:has(.new-count, .learn-count, .review-count) > td:first-child,
:root[data-doom-counts-mode="start_studying"] table:has(#study) td:has(> table .new-count, > table .learn-count, > table .review-count) {{
    display: none !important;
}}
:root[data-doom-counts-mode="start_studying"] table:has(#study) {{
    margin: 22px auto 12px auto !important;
}}
:root[data-doom-counts-mode="start_studying"] #study {{
    min-width: 180px !important;
    padding: 8px 22px !important;
    font-size: 14px !important;
    font-weight: 600 !important;
    cursor: pointer !important;
}}
:root[data-doom-counts-mode="start_studying"] body.nightMode #study:hover,
:root[data-doom-counts-mode="start_studying"][data-doom-oled-ui] body #study:hover {{
    border-color: {dark_accent} !important;
}}
:root[data-doom-counts-mode="start_studying"] body:not(.nightMode) #study:hover {{
    border-color: {light_accent} !important;
}}
</style>
"""

        return f"""
<style id="doom-anki-counts-mode-style">
:root[data-doom-counts-mode="start_studying"] th.count,
:root[data-doom-counts-mode="start_studying"] tr.deck td[align="end"],
:root[data-doom-counts-mode="start_studying"] #studiedToday {{
    display: none !important;
}}
:root[data-doom-counts-mode="start_studying"]:not([data-doom-decks-open]) table:has(tr.deck) {{
    display: none !important;
}}
:root[data-doom-counts-mode="start_studying"][data-doom-decks-open] table:has(tr.deck) {{
    margin-top: 16px !important;
}}
#doom-start-card {{
    width: min(420px, calc(100vw - 48px));
    margin: 30px auto 0 auto;
    padding: 0;
    text-align: center;
    box-sizing: border-box;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
}}
/* Keep the DOOM banner well clear of the session button. */
:root[data-doom-counts-mode="start_studying"] #fork-tweaks-dashboard-banner {{
    margin-top: 44px !important;
}}
/* Same look as the top toolbar pill (Decks, Add, Browse, Stats, Sync).
   Shape, shadow and bold 15px text come from Anki's toolbar.css. The chrome background,
   no border and the controls hover with 6px corners come from Doom Anki's toolbar rules.
   The button is the pill and .doom-start-inner is the toolbar item inside it. */
#doom-start-btn {{
    -webkit-appearance: none !important;
    appearance: none !important;
    min-width: 230px;
    padding: 3px 6px !important;
    border: none !important;
    border-radius: var(--border-radius-medium, 12px) !important;
    font-size: var(--font-size, 15px) !important;
    font-weight: bold !important;
    font-variant-numeric: tabular-nums;
    cursor: pointer !important;
    box-shadow: 0px 2px 1px -1px rgba(20,20,20,.2), 0px 1px 1px 0px rgba(20,20,20,.14), 0px 1px 3px 0px rgba(20,20,20,.12) !important;
    transition: box-shadow var(--transition, 180ms) ease-in-out !important;
}}
#doom-start-btn:hover {{
    box-shadow: 0px 3px 1px -2px rgba(20,20,20,.2), 0px 2px 2px 0px rgba(20,20,20,.14), 0px 1px 5px 0px rgba(20,20,20,.12) !important;
}}
body.nightMode #doom-start-btn {{ background: {dark_chrome} !important; color: {dark_text} !important; }}
body:not(.nightMode) #doom-start-btn {{ background: {light_chrome} !important; color: {light_text} !important; }}
:root[data-doom-oled-ui] body #doom-start-btn {{ background: #000000 !important; color: var(--fg) !important; }}
#doom-start-btn .doom-start-inner {{
    display: block;
    padding: 6px 18px;
    border: 1px solid transparent;
    border-radius: 6px;
}}
#doom-start-btn:hover .doom-start-inner,
#doom-start-btn:focus-visible .doom-start-inner {{ border-color: var(--border-subtle); }}
body.nightMode #doom-start-btn:hover .doom-start-inner,
body.nightMode #doom-start-btn:focus-visible .doom-start-inner {{ background-color: {dark_controls}; }}
body:not(.nightMode) #doom-start-btn:hover .doom-start-inner,
body:not(.nightMode) #doom-start-btn:focus-visible .doom-start-inner {{ background-color: {light_controls}; }}
:root[data-doom-oled-ui] body #doom-start-btn:hover .doom-start-inner {{ background: var(--button-hover-bg) !important; }}
#doom-start-btn:active .doom-start-inner {{ background: var(--canvas-inset) !important; }}
#doom-start-btn:focus {{ outline: 0; }}
#doom-start-card[data-caught-up="1"] #doom-start-btn {{
    display: none !important;
}}
#doom-start-card .doom-start-done {{
    font-size: 12px;
    letter-spacing: 0.02em;
}}
#doom-start-card[data-caught-up="1"] .doom-start-done {{
    font-size: 14px;
    font-weight: 600;
    padding: 8px 0 2px 0;
}}
body.nightMode #doom-start-card .doom-start-done {{ color: {dark_muted}; }}
body:not(.nightMode) #doom-start-card .doom-start-done {{ color: {light_muted}; }}
#doom-toggle-decks-btn {{
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    padding: 3px 10px !important;
    border-radius: 6px !important;
    font-size: 12px !important;
    font-weight: 500 !important;
    cursor: pointer !important;
    transition: background-color 0.14s ease, color 0.14s ease !important;
}}
body.nightMode #doom-toggle-decks-btn {{ color: {dark_muted} !important; }}
body:not(.nightMode) #doom-toggle-decks-btn {{ color: {light_muted} !important; }}
body.nightMode #doom-toggle-decks-btn:hover {{
    color: {dark_text} !important;
    background: {dark_controls} !important;
}}
body:not(.nightMode) #doom-toggle-decks-btn:hover {{
    color: {light_text} !important;
    background: {light_controls} !important;
}}
</style>
"""

    return ""


def _build_deckbrowser_css(mono_font: str, monospace: bool, themed: bool, ui_font: str | None = None) -> str:
    mono = _mono_font_stack(mono_font)
    count_font = mono if monospace else ui_font or "system-ui, sans-serif"
    colors = """
body.nightMode .zero-count {
    color: #727072 !important;
}
body.nightMode.fancy table {
    background: #221F22 !important;
    border: none !important;
}
body.nightMode tr:hover:not(.top-level-drag-row) td {
    background: #2D2A2E !important;
}
body:not(.nightMode).fancy table {
    background: #EDE7E5 !important;
    border: none !important;
}
body:not(.nightMode) tr:hover:not(.top-level-drag-row) td {
    background: #FAF4F2 !important;
}
"""
    return f"""
<style id="henry-deckbrowser-style">
html {{
    overflow-y: auto;
    scrollbar-gutter: stable both-edges;
}}
table + br:has(+ #studiedToday) {{ display: none; }}
/* The fancy toolbar's web view extends 5px below the pill. */
body.fancy #studiedToday {{ margin-block-start: calc(2em + 5px); }}
table, th, td, a.deck, .count, .collapse {{
    font-family: {ui_font or mono} !important;
    font-variant-numeric: tabular-nums !important;
}}
th {{
    padding: 0 12px 6px 12px !important;
}}
th:first-child, td.decktd, a.deck {{
    text-align: left !important;
}}
th.count, tr.deck td[align="end"], tr.deck td[align="end"] span {{
    font-family: {count_font} !important;
    text-align: center !important;
}}
th.count, tr.deck td[align="end"] {{ min-width: 5em !important; }}
{colors if themed else ""}
</style>
"""


def _deck_colors_css(cfg: dict[str, Any]) -> str:
    rules = []
    for mode, body in (("dark", "body.nightMode"), ("light", "body:not(.nightMode)")):
        colors = _configured_colors(cfg, "deck_colors", mode, _DECK_COLOR_DEFAULTS[mode])
        rules.append(f"{body} tr.deck.current td {{background: {colors['selected']} !important;}}")
        for role, css_class in (("new", "new-count"), ("learn", "learn-count"), ("due", "review-count")):
            rules.append(f"{body} tr.deck .{css_class} {{color: {colors[role]} !important;}}")
    return "<style>" + "\n".join(rules) + "</style>"


_BOTTOMBAR_MONOKAI_CSS = """
<style id="henry-bottombar-monokai">
html.night-mode, body.nightMode, .nightMode body {
    background-color: #221F22 !important;
}
body.nightMode {
    border-top: none !important;
}
body:not(.nightMode) {
    background-color: #EDE7E5 !important;
    border-top: none !important;
}
#outer, #innertable, #header {
    background: transparent !important;
    border: none !important;
}

</style>
"""


def _review_rating_rules(cfg: dict[str, Any], mode: str, body: str) -> str:
    rules = []
    colors = _configured_colors(cfg, "rating_colors", mode, _RATING_DEFAULTS[mode])
    hover_text = "#19181A" if mode == "dark" else "#FAF4F2"
    for ease, color in enumerate(colors.values(), 1):
        selector = f'{body} button[data-ease="{ease}"]'
        rgb = ", ".join(str(int(color[index:index + 2], 16)) for index in (1, 3, 5))
        rules.append(
            f"{selector} {{color: {color} !important; "
            f"background: rgba({rgb}, {_RATING_FILL_ALPHA[mode]}) !important; "
            f"border: 1px solid rgba({rgb}, {_RATING_BORDER_ALPHA}) !important;}}"
            f"{selector}:hover {{color: {hover_text} !important; background: {color} !important; "
            f"border-color: {color} !important;}}"
            f"{selector} .nobold, {selector}:hover .nobold {{color: {color} !important;}}"
        )
    return "\n".join(rules)


def _review_rating_css(cfg: dict[str, Any]) -> str:
    rules = (_review_rating_rules(cfg, "dark", "body.nightMode"),
             _review_rating_rules(cfg, "light", "body:not(.nightMode)"))
    return "<style>" + "\n".join(rules) + "</style>"


_HOVER_ONLY_COUNTS_INTERVALS_CSS = """
<style id="henry-hover-only-counts-intervals">
#middle .stattxt,
#middle .nobold {
    opacity: 0 !important;
    transition: opacity 0.14s ease !important;
}
#middle:has(button:hover) .stattxt,
#middle:has(.stattxt:hover) .stattxt,
#middle:has(button:hover) .nobold {
    opacity: 1 !important;
}
</style>
"""

_MONOKAI_PRO_QT_DARK_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #2D2A2E;
    color: #FCFCFA;
}
QMenuBar {
    background-color: #221F22;
    color: #C1C0C0;
    border: none;
    font-family: 'Atkinson Hyperlegible Next', 'Segoe UI', sans-serif;
    font-size: 13px;
    padding: 2px 6px;
}
QMenuBar::item {
    background-color: transparent;
    color: #C1C0C0;
    padding: 4px 10px;
    border-radius: 5px;
    margin: 1px 1px;
}
QMenuBar::item:selected {
    background-color: #403E41;
    color: #FCFCFA;
}
QMenu {
    background-color: #221F22;
    color: #FCFCFA;
    border: 1px solid #403E41;
}
QMenu::item:selected {
    background-color: #403E41;
    color: #78DCE8;
}
QMenu::separator {
    height: 1px;
    background: #403E41;
    margin: 4px 8px;
}
QPushButton {
    background-color: #403E41;
    color: #FCFCFA;
    border: 1px solid #5B595C;
    border-radius: 5px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #5B595C;
    border-color: #78DCE8;
}
QPushButton:pressed {
    background-color: #221F22;
}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTableWidget, QTableView, QTreeView, QListWidget, QListView {
    background-color: #221F22;
    alternate-background-color: #2D2A2E;
    color: #FCFCFA;
    border: 1px solid #403E41;
    gridline-color: #403E41;
    selection-background-color: #403E41;
    selection-color: #78DCE8;
}
QHeaderView::section {
    background-color: #221F22;
    color: #C1C0C0;
    border: 1px solid #403E41;
    padding: 4px 6px;
}
QTabWidget::pane {
    border: 1px solid #403E41;
}
QTabBar::tab {
    background-color: #221F22;
    color: #939293;
    padding: 6px 12px;
    border: 1px solid #403E41;
}
QTabBar::tab:selected {
    background-color: #2D2A2E;
    color: #FCFCFA;
    border-bottom-color: #78DCE8;
}
QGroupBox {
    border: 1px solid #403E41;
    border-radius: 6px;
    margin-top: 8px;
    padding-top: 8px;
}
QGroupBox::title {
    color: #C1C0C0;
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QSplitter::handle {
    background-color: #19181A;
}
QSplitter::handle:horizontal {
    width: 4px;
    border-left: 1px solid #403E41;
    border-right: 1px solid #403E41;
}
QSplitter::handle:vertical {
    height: 4px;
    border-top: 1px solid #403E41;
    border-bottom: 1px solid #403E41;
}
QSplitter::handle:hover {
    background-color: #78DCE8;
}
QStatusBar {
    background-color: #221F22;
    color: #C1C0C0;
    border-top: 1px solid #403E41;
}
QToolTip {
    background-color: #221F22;
    color: #FCFCFA;
    border: 1px solid #5B595C;
}
QScrollBar:vertical {
    background: #221F22;
    width: 10px;
    margin: 0px;
    border: none;
}
QScrollBar:horizontal {
    background: #221F22;
    height: 10px;
    margin: 0px;
    border: none;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #5B595C;
    border-radius: 3px;
    margin: 2px;
    min-height: 24px;
    min-width: 24px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {
    background: #727072;
}
QScrollBar::handle:vertical:pressed, QScrollBar::handle:horizontal:pressed {
    background: #78DCE8;
}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {
    background: none;
    border: none;
    width: 0px;
    height: 0px;
}
"""

_MONOKAI_PRO_QT_LIGHT_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #FAF4F2;
    color: #29242A;
}
QMenuBar {
    background-color: #EDE7E5;
    color: #706B6E;
    border: none;
    font-family: 'Atkinson Hyperlegible Next', 'Segoe UI', sans-serif;
    font-size: 13px;
    padding: 2px 6px;
}
QMenuBar::item {
    background-color: transparent;
    color: #706B6E;
    padding: 4px 10px;
    border-radius: 5px;
    margin: 1px 1px;
}
QMenuBar::item:selected, QMenu::item:selected {
    background-color: #E0DAD9;
    color: #1C8CA8;
}
QMenu {
    background-color: #FAF4F2;
    color: #29242A;
    border: 1px solid #E0DAD9;
}
QPushButton {
    background-color: #EDE7E5;
    color: #29242A;
    border: 1px solid #C9C2C0;
    border-radius: 5px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #E0DAD9;
    border-color: #1C8CA8;
}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTableWidget, QTableView, QTreeView, QListWidget, QListView {
    background-color: #FAF4F2;
    alternate-background-color: #EDE7E5;
    color: #29242A;
    border: 1px solid #E0DAD9;
    gridline-color: #E0DAD9;
    selection-background-color: #E0DAD9;
    selection-color: #1C8CA8;
}
QHeaderView::section {
    background-color: #EDE7E5;
    color: #706B6E;
    border: 1px solid #E0DAD9;
    padding: 4px 6px;
}
QSplitter::handle {
    background-color: #E0DAD9;
}
QSplitter::handle:hover {
    background-color: #1C8CA8;
}
QScrollBar:vertical {
    background: #EDE7E5;
    width: 10px;
    margin: 0px;
    border: none;
}
QScrollBar:horizontal {
    background: #EDE7E5;
    height: 10px;
    margin: 0px;
    border: none;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #C9C2C0;
    border-radius: 3px;
    margin: 2px;
    min-height: 24px;
    min-width: 24px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {
    background: #918C8E;
}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {
    background: none;
    border: none;
    width: 0px;
    height: 0px;
}
QToolTip {
    background-color: #EDE7E5;
    color: #29242A;
    border: 1px solid #C9C2C0;
}
"""


# DWMWA_COLOR_NONE disables the outline while retaining the native frame.
_DWM_COLOR_NONE = 0xFFFFFFFE


def _rgb_to_colorref(r: int, g: int, b: int) -> int:
    return (r & 0xFF) | ((g & 0xFF) << 8) | ((b & 0xFF) << 16)


def _caption_text_color(rgb: tuple[int, int, int]) -> int:
    channels = (channel / 255 for channel in rgb)
    linear = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    luminance = sum(weight * c for weight, c in zip((0.2126, 0.7152, 0.0722), linear))
    return 0 if luminance >= 0.179 else 0xFFFFFF


def _sync_review_menubar_color() -> None:
    if sys.platform != "win32" or mw is None:
        return
    menu_bar = mw.menuBar()
    if menu_bar is None:
        return
    marker = "\n/* DOOM_ANKI_REVIEW_MENUBAR */"
    current = menu_bar.styleSheet()
    style = current.partition(marker)[0]
    toolbar = getattr(mw, "toolbarWeb", None)
    cfg = _get_config()
    if (
        getattr(mw, "state", "") == "review" and _review_card_rgb is not None
        and toolbar is not None and toolbar.isHidden()
        and (cfg.get("monokai_pro_theme", True) or _oled_ui_active(cfg))
    ):
        red, green, blue = _review_card_rgb
        text = f"#{_caption_text_color(_review_card_rgb):06x}"
        style += (
            f"{marker}\nQMenuBar {{ background-color: #{red:02x}{green:02x}{blue:02x}; color: {text}; }}\n"
            f"QMenuBar::item:enabled:!selected {{ color: {text}; }}"
        )
    if style != current:
        menu_bar.setStyleSheet(style)


def _apply_review_window_colors() -> None:
    _sync_review_menubar_color()
    if mw is not None and _titlebar_filter is not None:
        _apply_windows_titlebar_color(mw)


_objc_lib: Any = None


def _objc() -> Any:
    """Load the Objective-C runtime and AppKit once, on macOS only."""
    global _objc_lib
    if _objc_lib is None:
        lib = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        lib.objc_getClass.restype = ctypes.c_void_p
        lib.objc_getClass.argtypes = [ctypes.c_char_p]
        lib.sel_registerName.restype = ctypes.c_void_p
        lib.sel_registerName.argtypes = [ctypes.c_char_p]
        lib.appkit = ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
        _objc_lib = lib
    return _objc_lib


def _objc_send(receiver: Any, selector: str, *args: Any, restype: Any = ctypes.c_void_p, argtypes: tuple = ()) -> Any:
    lib = _objc()
    # objc_msgSend needs an exact prototype for each call, especially on Apple silicon.
    send = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(
        ctypes.cast(lib.objc_msgSend, ctypes.c_void_p).value
    )
    return send(receiver, lib.sel_registerName(selector.encode()), *args)


def _set_macos_titlebar_decoration_hidden(window: Any, hidden: bool) -> None:
    """Hide or restore AppKit's thin highlight strip at the top of the window."""
    content_view = _objc_send(window, "contentView")
    theme_frame = _objc_send(content_view, "superview") if content_view else None
    if not theme_frame:
        return
    stack = [theme_frame]
    while stack:
        subviews = _objc_send(stack.pop(), "subviews")
        if not subviews:
            continue
        count = _objc_send(subviews, "count", restype=ctypes.c_ulong)
        for index in range(count):
            view = _objc_send(subviews, "objectAtIndex:", index, argtypes=(ctypes.c_ulong,))
            cls = _objc_send(view, "class")
            description = _objc_send(cls, "description") if cls else None
            name = _objc_send(description, "UTF8String", restype=ctypes.c_char_p) if description else b""
            if name == b"_NSTitlebarDecorationView":
                _objc_send(view, "setHidden:", hidden, restype=None, argtypes=(ctypes.c_bool,))
                _objc_send(view, "setAlphaValue:", 0.0 if hidden else 1.0, restype=None, argtypes=(ctypes.c_double,))
            else:
                stack.append(view)


def _apply_macos_titlebar_color(widget: QWidget, rgb: tuple[int, int, int] | None) -> None:
    """Color the native title bar and pick a matching light or dark frame.

    None restores the system title bar and appearance.
    """
    view = int(widget.winId())
    if not view:
        return
    window = _objc_send(view, "window")
    if not window:
        return
    lib = _objc()
    bool_arg = (ctypes.c_bool,)
    if rgb is None:
        _objc_send(window, "setHasShadow:", True, restype=None, argtypes=bool_arg)
        _set_macos_titlebar_decoration_hidden(window, False)
        _objc_send(window, "setTitlebarAppearsTransparent:", False, restype=None, argtypes=bool_arg)
        color = _objc_send(lib.objc_getClass(b"NSColor"), "windowBackgroundColor")
        _objc_send(window, "setBackgroundColor:", color, restype=None, argtypes=(ctypes.c_void_p,))
        _objc_send(window, "setAppearance:", None, restype=None, argtypes=(ctypes.c_void_p,))
        return
    red, green, blue = (channel / 255 for channel in rgb)
    double = ctypes.c_double
    color = _objc_send(
        lib.objc_getClass(b"NSColor"), "colorWithSRGBRed:green:blue:alpha:",
        red, green, blue, 1.0, argtypes=(double, double, double, double),
    )
    # A dark appearance gives light title text and a dark hairline around the window.
    name = "NSAppearanceNameDarkAqua" if _caption_text_color(rgb) else "NSAppearanceNameAqua"
    appearance_name = ctypes.c_void_p.in_dll(lib.appkit, name).value
    appearance = _objc_send(
        lib.objc_getClass(b"NSAppearance"), "appearanceNamed:", appearance_name,
        argtypes=(ctypes.c_void_p,),
    )
    _objc_send(window, "setAppearance:", appearance, restype=None, argtypes=(ctypes.c_void_p,))
    _objc_send(window, "setTitlebarAppearsTransparent:", True, restype=None, argtypes=bool_arg)
    _objc_send(window, "setBackgroundColor:", color, restype=None, argtypes=(ctypes.c_void_p,))
    # On pure black, macOS still draws a grey rim with the shadow and a thin strip
    # at the top. Remove both there, and restore them for any other color.
    black = rgb == (0, 0, 0)
    _objc_send(window, "setHasShadow:", not black, restype=None, argtypes=bool_arg)
    _set_macos_titlebar_decoration_hidden(window, black)


def _apply_windows_titlebar_color(widget: QWidget, *, reset: bool = False) -> None:
    if sys.platform not in ("win32", "darwin"):
        return
    cfg = _get_config()
    oled = _oled_ui_active(cfg)
    if not reset and not oled and not cfg.get("monokai_pro_theme", True):
        return
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        colors = _ui_theme_colors(cfg, oled)

        def colorref(role: str) -> int:
            hex_color = colors[role].removeprefix("#")
            return _rgb_to_colorref(*(int(hex_color[i:i + 2], 16) for i in (0, 2, 4)))

        caption, text, border = colorref("chrome"), colorref("muted"), colorref("controls")
        chrome_hex = colors["chrome"].removeprefix("#")
        caption_rgb: tuple[int, int, int] | None = tuple(int(chrome_hex[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[assignment]
        if reset:
            caption_rgb = None
            # DWMWA_COLOR_DEFAULT restores the system colors.
            caption = text = border = 0xFFFFFFFF
        elif widget is mw:
            if oled:
                border = _DWM_COLOR_NONE
            if mw.state == "review" and _review_card_rgb is not None:
                bars = (getattr(mw, "toolbarWeb", None), getattr(mw, "bottomWeb", None))
                if all(bar is not None and bar.isHidden() for bar in bars):
                    caption = _rgb_to_colorref(*_review_card_rgb)
                    caption_rgb = _review_card_rgb
                    text = _caption_text_color(_review_card_rgb)
                    if _review_card_rgb == (0, 0, 0):
                        border = _DWM_COLOR_NONE

        if sys.platform == "darwin":
            _apply_macos_titlebar_color(widget, caption_rgb)
            return
        dwmapi = ctypes.windll.dwmapi
        for attr, val in ((35, caption), (36, text), (34, border)):
            c_val = ctypes.c_int(val)
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_int(attr),
                ctypes.byref(c_val),
                ctypes.sizeof(c_val),
            )
    except Exception:
        pass


class _TitlebarColorFilter(QObject):
    def eventFilter(self, obj: Any, event: Any) -> bool:
        if event is None or QApplication.closingDown():
            return False
        event_type = event.type()
        if event_type == QEvent.Type.Show and isinstance(obj, (QMainWindow, QDialog)):
            QTimer.singleShot(0, lambda w=obj: _apply_windows_titlebar_color(w))
        elif (
            event_type in (QEvent.Type.Show, QEvent.Type.Hide)
            and mw is not None
            and (obj is getattr(mw, "toolbarWeb", None) or obj is getattr(mw, "bottomWeb", None))
        ):
            QTimer.singleShot(0, _apply_review_window_colors)
        return False


def _apply_all_titlebars(*, reset: bool = False) -> None:
    app = QApplication.instance()
    if app is None:
        return
    for w in app.topLevelWidgets():
        if isinstance(w, (QMainWindow, QDialog)) and w.isVisible():
            _apply_windows_titlebar_color(w, reset=reset)


def _apply_ui_font(app: QApplication, cfg: dict[str, Any]) -> None:
    global _native_ui_font
    if _wide_ui_font(cfg) is None:
        if _native_ui_font is not None:
            app.setFont(_native_ui_font)
            _native_ui_font = None
        return
    if _native_ui_font is None:
        _native_ui_font = QFont(app.font())
    configured_font = QFont(_native_ui_font)
    configured_font.setFamily(_ui_sans(cfg))
    app.setFont(configured_font)


def _apply_qt_monokai_theme() -> None:
    global _titlebar_filter
    cfg = _get_config()
    app = QApplication.instance()
    if app is None:
        return
    _apply_ui_font(app, cfg)
    marker = "/* HENRY_MONOKAI_PRO */"
    existing = (app.styleSheet() or "").split(marker, 1)[0].rstrip()
    oled = _oled_ui_active(cfg)
    if not oled and not cfg.get("monokai_pro_theme", True):
        app.setStyleSheet(existing)
        _sync_review_menubar_color()
        if _titlebar_filter is not None:
            _apply_all_titlebars(reset=True)
        return
    qss = _MONOKAI_PRO_QT_DARK_QSS if oled or theme_manager.night_mode else _MONOKAI_PRO_QT_LIGHT_QSS
    qss = qss.replace("'Atkinson Hyperlegible Next'", json.dumps(_ui_sans(cfg), ensure_ascii=False))
    app.setStyleSheet(existing + "\n" + marker + "\n" + _theme_css(qss, cfg, oled=oled))
    if sys.platform in ("win32", "darwin"):
        if _titlebar_filter is None:
            _titlebar_filter = _TitlebarColorFilter(app)
            app.installEventFilter(_titlebar_filter)
        _sync_review_menubar_color()
        _apply_all_titlebars()


def _on_theme_did_change() -> None:
    _refresh_oled_ui()
    QTimer.singleShot(0, _sync_deckbrowser_backing_color)
    _apply_window_identity()
    _sync_toolbar_bg_to_card()


def _on_profile_did_open_appearance() -> None:
    global _oled_ui_override
    _oled_ui_override = None
    _refresh_oled_ui()


def _on_webview_will_set_content(web_content: Any, context: Any) -> None:
    # Standard overview HTML can replace Congrats without a screen change.
    if mw is not None and context is getattr(mw, "overview", None) and context is not None:
        _set_toolbar_surrounding_bg(None)
    cfg = _get_config()
    web_content.head += _bundled_fonts_css
    sans = _ui_font_stack(cfg)
    wide_font = _wide_ui_font(cfg)
    mono = _ui_mono(cfg)

    if cfg.get("monokai_pro_theme", True):
        css = _MONOKAI_PRO_WEB_CSS
        if mw is not None and context is getattr(mw, "reviewer", None):
            # Review templates own the card canvas and its surrounding toolbar color.
            css = css.replace("    background-color: #2D2A2E !important;\n", "", 1)
        web_content.head += _theme_css(css, cfg)

    ctx_name = type(context).__name__
    css_joined = " ".join(getattr(web_content, "css", []) or [])
    if "css/toolbar.css" in css_joined:
        web_content.head += _TOOLBAR_PILL_CSS
    if ctx_name in ("DeckBrowserBottomBar", "OverviewBottomBar"):
        web_content.head += "<script>document.documentElement.setAttribute('data-doom-deck-bottom', '');</script>"
    if ctx_name == "DeckBrowser":
        themed = bool(cfg.get("monokai_pro_theme", True))
        css = _build_deckbrowser_css(mono, _count_format(cfg, "deck")[0], themed, wide_font)
        web_content.head += _theme_css(css, cfg) if themed else css
        if themed:
            web_content.head += _deck_colors_css(cfg)
        counts_mode = _deck_counts_display(cfg)
        if counts_mode != "show":
            web_content.head += (
                f"<script>document.documentElement.setAttribute('data-doom-counts-mode', {json.dumps(counts_mode)});</script>"
            )
            web_content.head += _build_deck_counts_mode_css(counts_mode, cfg, is_overview=False)
    elif ctx_name == "Overview":
        if _count_format(cfg, "deck")[0]:
            web_content.head += f"""
<style>
body table:has(#study) :is(.new-count, .learn-count, .review-count, .bury-count) {{
    font-family: {_mono_font_stack(mono)} !important;
    font-variant-numeric: tabular-nums;
}}
</style>
"""
        web_content.head += (
            "<style>body .doom-overview-zero:is(.new-count,.learn-count,.review-count) "
            "{color: var(--fg-disabled, #808080) !important;}</style>"
        )
        counts_mode = _deck_counts_display(cfg)
        if counts_mode != "show":
            web_content.head += (
                f"<script>document.documentElement.setAttribute('data-doom-counts-mode', {json.dumps(counts_mode)});</script>"
            )
            web_content.head += _build_deck_counts_mode_css(counts_mode, cfg, is_overview=True)
    elif cfg.get("monokai_pro_theme", True) and (ctx_name == "ReviewerBottomBar" or "reviewer-bottom.css" in css_joined):
        web_content.head += _theme_css(_BOTTOMBAR_MONOKAI_CSS, cfg)
        web_content.head += _review_rating_css(cfg)
        if cfg.get("hover_only_counts_and_intervals", True):
            web_content.head += _HOVER_ONLY_COUNTS_INTERVALS_CSS

    monospace = _mono_font_stack(mono)
    reviewer_card = mw is not None and context is not None and context is getattr(mw, "reviewer", None)
    ui_controls = "button, .hitem, input, textarea, select" if wide_font else "button, .hitem"
    control_css = "" if reviewer_card else f"""
    {ui_controls} {{ font-family: {wide_font or monospace} !important; }}
    .stattxt, code, pre {{
        font-family: {monospace} !important;
        font-variant-numeric: tabular-nums;
    }}
    """
    font_css = f"<style>body {{font-family: {sans};}} {control_css}</style>"
    web_content.head += font_css

    if cfg.get("stable_card_scrollbar_gutter", True) and mw and hasattr(mw, "reviewer") and context is mw.reviewer:
        web_content.head += _OVERLAY_SCROLLBAR_CSS
    if reviewer_card:
        web_content.head += _CARD_APPEARANCE_CSS
    if _oled_ui_active(cfg) and not _is_card_context(context) and not reviewer_card:
        web_content.head += f"<script>{_oled_web_script(cfg, True)}</script>"


# --- 2. Map Z to Undo ---

def _safe_undo() -> None:
    if mw is None:
        return
    focused = QApplication.focusWidget()
    if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)):
        return
    if hasattr(mw, "onUndo"):
        mw.onUndo()


def _update_undo_shortcut() -> None:
    if _undo_shortcut is not None and mw is not None:
        allowed = _get_config().get("undo_states", ["review", "overview", "deckBrowser"])
        _undo_shortcut.setEnabled(getattr(mw, "state", "") in allowed)


# --- 3. Full-screen (Alt+Enter) & Zen Review bar hiding with edge hover-to-reveal ---

def _view_key() -> str:
    view = "review" if getattr(mw, "state", "") == "review" else "deck"
    mode = "fullscreen" if mw.isFullScreen() else "windowed"
    return f"{view}_{mode}"


def _configured_view_layout(cfg: dict[str, Any], view: str) -> str:
    layout = (cfg.get("view_bar_layouts") or {}).get(view, "remember")
    return layout if layout in (*_VIEW_BAR_LAYOUTS, "custom") else "remember"


def _view_bar_defaults(cfg: dict[str, Any], view: str) -> tuple[bool, bool, bool]:
    layout = _configured_view_layout(cfg, view)
    if layout in _VIEW_BAR_LAYOUTS:
        return _VIEW_BAR_LAYOUTS[layout]
    review = view.startswith("review_")
    fullscreen = view.endswith("_fullscreen")
    hide_menu = ((review and cfg.get("hide_menubar_in_review", False))
                 or (fullscreen and cfg.get("hide_menubar_in_fullscreen", True)))
    hide_controls = ((review and cfg.get("hide_bars_in_review", False)) or
                     (fullscreen and cfg.get("hide_bars_in_fullscreen", True)
                      and (review or not cfg.get("keep_bars_on_fullscreen_deck_screens", False))))
    key = "view_bar_controls" if layout == "custom" else "_remembered_view_bars"
    saved = (cfg.get(key) or {}).get(view, {})
    prior_controls = bool(saved.get("controls", not hide_controls))
    return (bool(saved.get("menu", not hide_menu)),
            bool(saved.get("toolbar", prior_controls)),
            bool(saved.get("bottom", prior_controls)))


def _remember_view_bars(cfg: dict[str, Any], view: str, **changes: bool) -> None:
    if _configured_view_layout(cfg, view) != "remember":
        return
    layouts = dict(cfg.get("_remembered_view_bars") or {})
    layouts[view] = dict(zip(_BAR_NAMES, _view_bar_defaults(cfg, view))) | changes
    mw.addonManager.writeConfig(__name__, dict(cfg, _remembered_view_bars=layouts))


def _controls_visibility() -> tuple[bool, bool]:
    if mw is None:
        return True, True
    if getattr(mw, "state", "") == "review" and _manual_controls is not None:
        return _manual_controls
    _, toolbar, bottom = _view_bar_defaults(_get_config(), _view_key())
    return toolbar, bottom


def _poll_fullscreen_hover() -> None:
    if mw is None or all(_controls_visibility()):
        _stop_fullscreen_hover_timer()
        return
    cfg = _get_config()
    if not cfg.get("hover_reveal_bars_in_fullscreen", True):
        _stop_fullscreen_hover_timer()
        return

    top_bar = getattr(mw, "toolbarWeb", None)
    bot_bar = getattr(mw, "bottomWeb", None)
    top_shown, bottom_shown = _controls_visibility()
    if not mw.isActiveWindow():
        if top_bar is not None and not top_shown:
            top_bar.setVisible(False)
        if bot_bar is not None and not bottom_shown:
            bot_bar.setVisible(False)
        return

    pos = mw.mapFromGlobal(QCursor.pos())
    w, h = mw.width(), mw.height()
    in_x = 0 <= pos.x() <= w

    # Account for menuBar height if shown when not fullscreen
    top_offset = 0
    mb = mw.menuBar()
    if mb is not None and _is_menubar_shown():
        top_offset = mb.height()

    if top_bar is not None and not top_shown:
        trigger_top = top_offset + 14
        keep_top = top_offset + max(top_bar.height() + 12, 48)
        if top_bar.isVisible():
            if not in_x or pos.y() > keep_top or pos.y() < top_offset:
                top_bar.setVisible(False)
        elif in_x and top_offset <= pos.y() <= trigger_top:
            top_bar.setVisible(True)

    if bot_bar is not None and not bottom_shown:
        trigger_bot = 14
        keep_bot = max(bot_bar.height() + 12, 64)
        if bot_bar.isVisible():
            if not in_x or pos.y() < h - keep_bot or pos.y() > h:
                bot_bar.setVisible(False)
        elif in_x and h - trigger_bot <= pos.y() <= h:
            bot_bar.setVisible(True)


def _start_fullscreen_hover_timer() -> None:
    global _fullscreen_hover_timer
    if mw is None:
        return
    cfg = _get_config()
    if not cfg.get("hover_reveal_bars_in_fullscreen", True):
        _stop_fullscreen_hover_timer()
        return
    if _fullscreen_hover_timer is None:
        _fullscreen_hover_timer = QTimer(mw)
        _fullscreen_hover_timer.setInterval(80)
        _fullscreen_hover_timer.timeout.connect(_poll_fullscreen_hover)
    if not _fullscreen_hover_timer.isActive():
        _fullscreen_hover_timer.start()


def _stop_fullscreen_hover_timer() -> None:
    if _fullscreen_hover_timer is not None and _fullscreen_hover_timer.isActive():
        _fullscreen_hover_timer.stop()


def _is_menubar_shown() -> bool:
    if mw is None or mw.menuBar() is None:
        return False
    mb = mw.menuBar()
    return mb.isVisible() and mb.maximumHeight() > 0


def _set_menubar_shown(shown: bool) -> None:
    """Collapse/expand QMenuBar via maximumHeight instead of setVisible(False)
    so Qt keeps all QMenuBar QAction shortcuts (/, F, Ctrl+P, Ctrl+Shift+A, etc.) active."""
    if mw is None or mw.menuBar() is None:
        return
    mb = mw.menuBar()
    if not mb.isVisible():
        mb.setVisible(True)
    mb.setMaximumHeight(16777215 if shown else 0)


def _sync_menubar_visibility(cfg: dict[str, Any]) -> None:
    view = _view_key()
    shown = _menubar_overrides.get(view, _view_bar_defaults(cfg, view)[0])
    _set_menubar_shown(shown)


def _toggle_menubar() -> None:
    view = _view_key()
    shown = not _is_menubar_shown()
    _remember_view_bars(_get_config(), view, menu=shown)
    _menubar_overrides[view] = shown
    _set_menubar_shown(shown)


def _sync_bars_visibility() -> None:
    if mw is None:
        return
    _sync_menubar_visibility(_get_config())
    _sync_webview_bars()


def _sync_webview_bars() -> None:
    toolbar, bottom = _controls_visibility()
    for bar, shown in ((getattr(mw, "toolbarWeb", None), toolbar), (getattr(mw, "bottomWeb", None), bottom)):
        if bar is not None:
            bar.setVisible(shown)
    if toolbar and bottom:
        _stop_fullscreen_hover_timer()
    else:
        _start_fullscreen_hover_timer()


def _cancel_alt_menubar_toggle() -> None:
    if _alt_menubar_filter is not None and hasattr(_alt_menubar_filter, "cancel_alt"):
        _alt_menubar_filter.cancel_alt()


def _toggle_bars_manual() -> None:
    global _manual_controls
    _cancel_alt_menubar_toggle()
    if mw is None or mw.state != "review":
        return
    shown = not all(_controls_visibility())
    _manual_controls = (shown, shown)
    _remember_view_bars(_get_config(), _view_key(), toolbar=shown, bottom=shown)
    _sync_webview_bars()


def _toggle_fullscreen() -> None:
    global _was_maximized_before_fullscreen
    _cancel_alt_menubar_toggle()
    if mw is None:
        return

    if mw.isFullScreen():
        if _was_maximized_before_fullscreen:
            mw.showMaximized()
        else:
            mw.showNormal()
    else:
        _was_maximized_before_fullscreen = mw.isMaximized()
        mw.showFullScreen()
    _sync_bars_visibility()


def _on_state_did_change(new_state: Any, old_state: Any) -> None:
    global _manual_controls, _review_bg_request, _review_card_rgb, _review_uses_oled
    if mw is None:
        return
    if new_state == "review" and old_state != "review":
        _manual_controls = None
        _menubar_overrides.pop("review_windowed", None)
        _menubar_overrides.pop("review_fullscreen", None)
    if new_state != "review":
        had_review_oled = _review_uses_oled
        _review_bg_request = None
        _review_card_rgb = None
        _review_uses_oled = False
        if old_state == "review":
            web = getattr(getattr(mw, "reviewer", None), "web", None)
            if web is not None:
                web.eval("window.__doomStopWatchingReviewBackground?.();")
        if had_review_oled:
            _refresh_oled_ui()
        else:
            _set_toolbar_surrounding_bg(None)
            _apply_review_window_colors()
    _update_undo_shortcut()
    _sync_bars_visibility()
    _sync_deckbrowser_backing_color()


def _reset_window_size() -> None:
    _cancel_alt_menubar_toggle()
    if mw is None:
        return
    _apply_window_geometry(_get_config(), "default_window")


_WALLPAPER_LAYOUT_DEFAULTS = {
    "wallpaper_width_percent": 90,
    "wallpaper_height_percent": 88,
    "wallpaper_x_percent": 0,
    "wallpaper_y_percent": -1,
}


def _wallpaper_layout_rect(cfg: dict[str, Any], screen: QRect, available: QRect) -> QRect:
    def percent(key: str, lower: int, upper: int) -> float:
        value = int(cfg.get(key, _WALLPAPER_LAYOUT_DEFAULTS[key]))
        return max(lower, min(upper, value)) / 100

    short_side = min(screen.width(), screen.height())
    width = min(available.width(), round(short_side * percent("wallpaper_width_percent", 10, 200)))
    height = min(available.height(), round(short_side * percent("wallpaper_height_percent", 10, 200)))
    x = screen.x() + (screen.width() - width) // 2 + round(short_side * percent("wallpaper_x_percent", -50, 50))
    y = screen.y() + (screen.height() - height) // 2 + round(short_side * percent("wallpaper_y_percent", -50, 50))
    return QRect(x, y, width, height)


def _fit_wallpaper_window(cfg: dict[str, Any] | None = None) -> None:
    if mw is None:
        return
    _cancel_alt_menubar_toggle()
    screen = mw.screen() or QApplication.primaryScreen()
    if screen is None:
        return
    available = screen.availableGeometry()
    bounds = _wallpaper_layout_rect(_get_config() if cfg is None else cfg, screen.geometry(), available)
    if mw.isFullScreen() or mw.isMaximized():
        mw.showNormal()
    _sync_bars_visibility()
    frame = mw.frameGeometry()
    client = mw.geometry()
    mw.resize(max(1, bounds.width() - (frame.width() - client.width())),
              max(1, bounds.height() - (frame.height() - client.height())))
    frame = mw.frameGeometry()
    # Respect the app's minimum size and keep a larger window centered on the subject.
    x = bounds.x() + (bounds.width() - frame.width()) // 2
    y = bounds.y() + (bounds.height() - frame.height()) // 2
    x = min(max(x, available.x()), max(available.x(), available.right() - frame.width() + 1))
    y = min(max(y, available.y()), max(available.y(), available.bottom() - frame.height() + 1))
    mw.move(x, y)


def _window_rect(cfg: dict[str, Any], prefix: str, screen_w: int, screen_h: int) -> tuple[int, int, int, int]:
    percent = cfg.get(f"{prefix}_unit") == "percent"
    w = int(cfg.get(f"{prefix}_width", 67 if percent else 667))
    h = int(cfg.get(f"{prefix}_height", 57 if percent else 570))
    if percent:
        w = round(screen_w * max(1, min(100, w)) / 100)
        h = round(screen_h * max(1, min(100, h)) / 100)
    w, h = max(1, min(screen_w, w)), max(1, min(screen_h, h))
    max_x, max_y = screen_w - w, screen_h - h
    placement = cfg.get(f"{prefix}_placement", "center")
    if placement == "custom":
        x = max(0, min(max_x, int(cfg.get(f"{prefix}_x", 0))))
        y = max(0, min(max_y, int(cfg.get(f"{prefix}_y", 0))))
    else:
        ax, ay = _WINDOW_ANCHORS.get(placement, (1, 1))
        x, y = max_x * ax // 2, max_y * ay // 2
    return x, y, w, h


def _apply_window_geometry(cfg: dict[str, Any], prefix: str) -> None:
    screen = mw.screen() or QApplication.primaryScreen()
    if mw.isFullScreen() or mw.isMaximized():
        mw.showNormal()
    _sync_bars_visibility()
    if screen is not None:
        avail = screen.availableGeometry()
        x, y, w, h = _window_rect(cfg, prefix, avail.width(), avail.height())
        mw.resize(w, h)
        mw.move(avail.x() + x, avail.y() + y)


def _apply_startup_deck_folding(col: Any) -> None:
    mode = _get_config().get("startup_deck_folding", "remember")
    if mode not in ("collapse", "expand"):
        return

    from anki.decks import DeckCollapseScope

    decks = col.decks.all()
    parent_names = {
        deck["name"].rpartition("::")[0].casefold()
        for deck in decks
        if "::" in deck["name"]
    }
    collapsed = mode == "collapse"
    for deck in decks:
        if deck["name"].casefold() in parent_names and bool(deck["collapsed"]) != collapsed:
            col.decks.set_collapsed(deck["id"], collapsed, DeckCollapseScope.REVIEWER)


def _startup_window_mode(cfg: dict[str, Any]) -> str:
    mode = cfg.get("startup_window_layout")
    if mode in ("remember", "alt0", "wallpaper", "fixed"):
        return mode
    return "alt0" if cfg.get("center_window_on_startup", False) else "remember"


def _apply_startup_layout() -> None:
    global _startup_layout_applied
    if _startup_layout_applied:
        return
    _startup_layout_applied = True
    cfg = _get_config()
    mode = _startup_window_mode(cfg)
    if mode == "alt0":
        _apply_window_geometry(cfg, "default_window")
    elif mode == "wallpaper":
        QTimer.singleShot(0, _fit_wallpaper_window)
    elif mode == "fixed":
        _apply_window_geometry(cfg, "startup_window")


def _bind_alt_shortcut(key_str: str, callback: Any) -> None:
    if mw is None or not key_str:
        return
    variants = [key_str]
    # On international Windows layouts (US-Int'l / Spanish / LatAm), Right Alt (AltGr)
    # reports as Ctrl+Alt, so bind the Ctrl+Alt+ equivalent alongside Alt+.
    if key_str.lower().startswith("alt+") and not key_str.lower().startswith("ctrl+"):
        variants.append("Ctrl+" + key_str)
    for v in variants:
        sc = QShortcut(QKeySequence(v), mw)
        sc.setContext(Qt.ShortcutContext.WindowShortcut)
        sc.setAutoRepeat(False)
        sc.activated.connect(callback)
        _fullscreen_shortcuts.append(sc)


def _setup_fullscreen_shortcuts() -> None:
    global _undo_shortcut
    if mw is None:
        return
    if _undo_shortcut is not None:
        _undo_shortcut.setEnabled(False)
        _undo_shortcut.deleteLater()
        _undo_shortcut = None
    for shortcut in _fullscreen_shortcuts:
        shortcut.setEnabled(False)
        shortcut.deleteLater()
    _fullscreen_shortcuts.clear()
    cfg = _get_config()
    keys = cfg.get("fullscreen_shortcuts", ["Alt+Return", "Alt+Enter"])
    if isinstance(keys, str):
        keys = [keys]
    for key in keys:
        _bind_alt_shortcut(str(key).strip(), _toggle_fullscreen)

    reset_key = str(cfg.get("reset_window_size_shortcut", "Alt+0")).strip()
    if reset_key:
        _bind_alt_shortcut(reset_key, _reset_window_size)
    fit_key = str(cfg.get("wallpaper_fit_shortcut", "Alt+9")).strip()
    _bind_alt_shortcut(fit_key, _fit_wallpaper_window)

    toggle_bars_key = str(cfg.get("toggle_bars_shortcut", "Alt+B")).strip()
    if toggle_bars_key:
        _bind_alt_shortcut(toggle_bars_key, _toggle_bars_manual)

    for name, default, callback in (
        ("oled_shortcut", "Shift+O", _toggle_oled_ui),
        ("compact_shortcut", "Shift+P", _toggle_compact_card),
    ):
        key = str(cfg.get(name, default)).strip()
        if key:
            _bind_alt_shortcut(key, callback)

    undo = str(cfg.get("undo_shortcut", "z")).strip()
    if undo:
        _undo_shortcut = QShortcut(QKeySequence(undo), mw)
        _undo_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        _undo_shortcut.activated.connect(_safe_undo)
        _update_undo_shortcut()


# --- 4. Toggle the menu bar with a solo Alt press ---

def _is_right_alt_down() -> bool:
    if sys.platform != "win32":
        return False
    try:
        # VK_RMENU = 0xA5
        return bool(ctypes.windll.user32.GetAsyncKeyState(0xA5) & 0x8000)
    except Exception:
        return False


class _AltMenuBarFilter(QObject):
    _ALT_KEYS = (Qt.Key.Key_Alt, Qt.Key.Key_AltGr)
    _ALT_VKEYS = (0x12, 0xA4, 0xA5)  # VK_MENU, VK_LMENU, VK_RMENU

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._alt_pressed = False
        self._other_key_pressed = False

    def cancel_alt(self) -> None:
        self._other_key_pressed = True

    def _is_alt_event(self, event: Any) -> bool:
        if event.key() in self._ALT_KEYS:
            return True
        if sys.platform == "win32" and hasattr(event, "nativeVirtualKey"):
            return int(event.nativeVirtualKey()) in self._ALT_VKEYS
        return False

    def eventFilter(self, obj: Any, event: Any) -> bool:
        global _manual_controls
        if mw is None or event is None:
            return False
        etype = event.type()
        if etype == QEvent.Type.WindowStateChange and obj is mw:
            was_fullscreen = bool(event.oldState() & Qt.WindowState.WindowFullScreen)
            if was_fullscreen != mw.isFullScreen():
                _menubar_overrides.pop("deck_fullscreen", None)
                _menubar_overrides.pop("review_fullscreen", None)
                _manual_controls = None
                QTimer.singleShot(0, _sync_bars_visibility)
        if etype in (QEvent.Type.Shortcut, QEvent.Type.ShortcutOverride):
            if self._alt_pressed:
                self._other_key_pressed = True
            return False
        if etype == QEvent.Type.WindowDeactivate:
            self._alt_pressed = False
            self._other_key_pressed = False
            return False
        if etype == QEvent.Type.WindowActivate and obj is mw:
            _schedule_sync_status_poll(min_interval_sec=10.0)
            return False
        if etype == QEvent.Type.KeyPress:
            key = event.key()
            nvkey = int(event.nativeVirtualKey()) if (sys.platform == "win32" and hasattr(event, "nativeVirtualKey")) else 0

            if self._is_alt_event(event):
                if not event.isAutoRepeat():
                    self._alt_pressed = True
                    self._other_key_pressed = False
                return False

            # Handle Right Alt (AltGr) combos via native Win32 virtual keys so they work
            # on international layouts (US-Int'l / Spanish / LatAm) where AltGr != standard Alt.
            if mw.isActiveWindow() and _is_right_alt_down() and not event.isAutoRepeat():
                cfg = _get_config()
                fullscreen_keys = cfg.get("fullscreen_shortcuts", ["Alt+Return", "Alt+Enter"])
                fullscreen_default = any(k in fullscreen_keys for k in ("Alt+Return", "Alt+Enter"))
                callback = None
                if fullscreen_default and (nvkey == 0x0D or key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
                    callback = _toggle_fullscreen
                elif nvkey == 0x30 and cfg.get("reset_window_size_shortcut", "Alt+0") == "Alt+0":
                    callback = _reset_window_size
                elif nvkey == 0x39 and cfg.get("wallpaper_fit_shortcut", "Alt+9") == "Alt+9":
                    callback = _fit_wallpaper_window
                elif nvkey == 0x42 and cfg.get("toggle_bars_shortcut", "Alt+B") == "Alt+B":
                    callback = _toggle_bars_manual
                if callback is not None:
                    self._other_key_pressed = True
                    callback()
                    return True

            if self._alt_pressed:
                # Ignore Windows' synthetic Ctrl event that accompanies AltGr
                if key != Qt.Key.Key_Control:
                    self._other_key_pressed = True
        elif etype == QEvent.Type.KeyRelease:
            if self._is_alt_event(event) and not event.isAutoRepeat():
                should_toggle = (
                    self._alt_pressed
                    and not self._other_key_pressed
                    and mw.isActiveWindow()
                    and mw.menuBar() is not None
                )
                self._alt_pressed = False
                self._other_key_pressed = False
                if should_toggle:
                    _toggle_menubar()
                    return True
        elif etype == QEvent.Type.MouseButtonPress and self._alt_pressed:
            self._other_key_pressed = True
        return False


def _setup_menubar() -> None:
    global _alt_menubar_filter
    if mw is None:
        return
    _sync_menubar_visibility(_get_config())
    app = QApplication.instance()
    if app is not None and _alt_menubar_filter is None:
        _alt_menubar_filter = _AltMenuBarFilter(app)
        app.installEventFilter(_alt_menubar_filter)


# --- 5. Custom Window Title ("Anki") & AMGI App Icon ---

def _apply_window_identity() -> None:
    global _setting_window_title, _native_window_icon, _native_window_title
    if mw is None:
        return
    cfg = _get_config()
    if _native_window_icon is None:
        _native_window_icon = QIcon(mw.windowIcon())
    if _native_window_title is None:
        _native_window_title = mw.windowTitle()
    mode = cfg.get("app_name_mode")
    if mode == "default":
        title = _native_window_title
    elif mode == "doom":
        title = "Doom Anki"
    else:
        title = str(cfg.get("window_title", "Anki")).strip() or _native_window_title
    if title and mw.windowTitle() != title:
        _setting_window_title = True
        try:
            mw.setWindowTitle(title)
        finally:
            _setting_window_title = False

    source = cfg.get("window_icon", "doom" if cfg.get("use_amgi_icon", True) else "anki")
    if source == "doom":
        assets = pathlib.Path(__file__).resolve().parent / "assets"
        name = "amgi_icon_dark" if theme_manager.night_mode else "amgi_icon"
        png = assets / f"{name}.png"
        icon = QIcon(str(assets / f"{name}.ico")) if sys.platform == "win32" else QIcon()
        if icon.isNull():
            icon = QIcon(str(png))
    elif source == "custom":
        icon = QIcon(str(cfg.get("window_icon_path") or ""))
    else:
        icon = _native_window_icon
    if icon.isNull():
        icon = _native_window_icon
    mw.setWindowIcon(icon)
    app = QApplication.instance()
    if app is not None:
        app.setWindowIcon(icon)
    if sys.platform == "darwin":
        window = mw.windowHandle()
        if window is not None:
            window.setIcon(icon)


class _WindowTitleFilter(QObject):
    def eventFilter(self, obj: Any, event: Any) -> bool:
        global _native_window_title
        if (
            obj is mw
            and event is not None
            and event.type() == QEvent.Type.WindowTitleChange
            and not _setting_window_title
        ):
            _native_window_title = mw.windowTitle()
            QTimer.singleShot(0, _apply_window_identity)
        return False


def _setup_window_identity() -> None:
    global _window_title_filter
    if mw is None:
        return
    _apply_window_identity()
    if _window_title_filter is None:
        _window_title_filter = _WindowTitleFilter(mw)
        mw.installEventFilter(_window_title_filter)


# --- 6. Monokai Pro Solid-Colored Answer Confirmation Pill ---

_ANSWER_PILL_DARK = {
    1: ("Again", "#FF6188", "#19181A"),
    2: ("Hard", "#FC9867", "#19181A"),
    3: ("Good", "#A9DC76", "#19181A"),
    4: ("Easy", "#78DCE8", "#19181A"),
}

_ANSWER_PILL_LIGHT = {
    1: ("Again", "#E14775", "#FAF4F2"),
    2: ("Hard", "#E16032", "#FAF4F2"),
    3: ("Good", "#269D69", "#FAF4F2"),
    4: ("Easy", "#1C8CA8", "#FAF4F2"),
}


def _start_answer_toast_fade() -> None:
    if _answer_toast_anim is not None:
        _answer_toast_anim.stop()
        _answer_toast_anim.setStartValue(1.0)
        _answer_toast_anim.setEndValue(0.0)
        _answer_toast_anim.start()


def _on_answer_toast_finished() -> None:
    if _answer_toast_label is not None:
        _answer_toast_label.hide()


def _on_reviewer_did_answer_card(reviewer: Any, card: Any, ease: int) -> None:
    global _answer_toast_label, _answer_toast_effect, _answer_toast_anim, _answer_toast_hold_timer
    if mw is None:
        return
    cfg = _get_config()
    if not cfg.get("answer_confirmation_pill", True):
        return

    palette = _ANSWER_PILL_DARK if theme_manager.night_mode else _ANSWER_PILL_LIGHT
    info = palette.get(int(ease))
    if not info:
        return
    text, bg, fg = info
    mono = _ui_mono(cfg)
    total_ms = max(250, int(cfg.get("answer_confirmation_ms", 600)))
    hold_ms = int(total_ms * 0.43)
    fade_ms = total_ms - hold_ms

    if _answer_toast_label is None:
        lbl = QLabel(mw)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        eff = QGraphicsOpacityEffect(lbl)
        lbl.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", lbl)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(_on_answer_toast_finished)
        timer = QTimer(mw)
        timer.setSingleShot(True)
        timer.timeout.connect(_start_answer_toast_fade)
        _answer_toast_label = lbl
        _answer_toast_effect = eff
        _answer_toast_anim = anim
        _answer_toast_hold_timer = timer

    assert _answer_toast_label is not None
    assert _answer_toast_effect is not None
    assert _answer_toast_anim is not None
    assert _answer_toast_hold_timer is not None

    _answer_toast_hold_timer.stop()
    _answer_toast_anim.stop()
    _answer_toast_anim.setDuration(fade_ms)

    _answer_toast_label.setText(text)
    _answer_toast_label.setStyleSheet(
        f"background-color: {bg}; color: {fg}; "
        f"font-family: {json.dumps(mono, ensure_ascii=False)}; font-size: 13px; font-weight: 700; "
        f"border-radius: 14px; padding: 6px 18px; border: none;"
    )
    _answer_toast_label.adjustSize()

    bottom_offset = 24
    bot_bar = getattr(mw, "bottomWeb", None)
    if bot_bar is not None and bot_bar.isVisible():
        bottom_offset = bot_bar.height() + 18

    x = (mw.width() - _answer_toast_label.width()) // 2
    y = max(12, mw.height() - _answer_toast_label.height() - bottom_offset)
    _answer_toast_label.move(x, y)
    _answer_toast_effect.setOpacity(1.0)
    _answer_toast_label.show()
    _answer_toast_label.raise_()
    _answer_toast_hold_timer.start(hold_ms)


# --- 7. 5-State Remote + Local Sync Status Indicator ---
# Blue = local only, Red = remote only, Purple = both, Yellow = full sync, Default = synced

_SYNC_TOOLTIPS = {
    "synced": "Sync (up to date)",
    "local": "Sync (local changes to push)",
    "remote": "Sync (newer changes on another device)",
    "both": "Sync (changes on both this device and another device)",
    "full": "Sync (full one-way sync required)",
}


def _apply_sync_badge(state: str) -> None:
    global _current_sync_state
    _current_sync_state = state
    if mw is None or not hasattr(mw, "toolbar") or mw.toolbar is None or not hasattr(mw.toolbar, "web"):
        return
    cfg = _get_config()
    enabled = cfg.get("smart_sync_indicator", True)
    mode = "dark" if _oled_ui_active(cfg) else _default_theme_mode()
    colors = _configured_colors(cfg, "sync_colors", mode, _SYNC_DEFAULTS[mode])
    color = colors.get(state, colors["synced"]) if enabled else None
    tip = _SYNC_TOOLTIPS.get(state, "Sync") if enabled else "Sync"
    js = (
        "(function(){"
        "var el = document.getElementById('sync');"
        "if (!el) return;"
        f"var color = {json.dumps(color)};"
        "if (color) el.style.setProperty('color', color, 'important');"
        "else el.style.removeProperty('color');"
        f"if (color) el.setAttribute('data-henry-sync', {json.dumps(state)});"
        "else el.removeAttribute('data-henry-sync');"
        f"el.setAttribute('title', {json.dumps(tip)});"
        "})();"
    )
    mw.toolbar.web.eval(js)


def _read_local_sync_snapshot() -> tuple[bool, int, int]:
    """Return (has_local_changes, local_usn, last_sync_ms). Main thread only."""
    if mw is None or getattr(mw, "col", None) is None:
        return (False, 0, 0)
    try:
        row = mw.col.db.first("SELECT mod, usn, ls FROM col")
        if not row:
            return (False, 0, 0)
        col_mod, local_usn, col_ls = int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)
        has_local = col_mod > col_ls
        if not has_local:
            for tbl in ("cards", "notes", "revlog", "graves"):
                if mw.col.db.scalar(f"SELECT 1 FROM {tbl} WHERE usn = -1 LIMIT 1"):
                    has_local = True
                    break
        return (has_local, local_usn, col_ls)
    except Exception:
        return (False, 0, 0)


def _fetch_remote_meta_usn(endpoint: str, hkey: str) -> tuple[int | None, int | None]:
    """Query Anki sync server /sync/meta (read-only) to get (server_usn, server_mod)."""
    if not endpoint or not hkey:
        return (None, None)
    url = endpoint.rstrip("/") + "/sync/meta"
    header = json.dumps({"v": 11, "k": hkey, "c": "Henry_Tweaks", "s": "0"})
    body = json.dumps({"v": 11, "cv": "anki,26.09.4,win"}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/octet-stream",
            "anki-sync": header,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            raw = resp.read()
        data = json.loads(raw.decode("utf-8"))
        usn = int(data["usn"]) if "usn" in data else None
        mod = int(data["mod"]) if "mod" in data else None
        return (usn, mod)
    except Exception:
        return (None, None)


def _schedule_sync_status_poll(min_interval_sec: float = 0.0) -> None:
    global _sync_poll_in_flight, _last_sync_poll_ts
    if mw is None or getattr(mw, "col", None) is None or getattr(mw, "pm", None) is None:
        return
    cfg = _get_config()
    if not cfg.get("smart_sync_indicator", True):
        return
    now = time.monotonic()
    if _sync_poll_in_flight or (min_interval_sec > 0 and (now - _last_sync_poll_ts) < min_interval_sec):
        return
    try:
        auth = mw.pm.sync_auth()
    except Exception:
        auth = None
    if auth is None:
        return

    has_local, local_usn, col_ls = _read_local_sync_snapshot()
    endpoint = getattr(auth, "endpoint", "") or ""
    if not endpoint and hasattr(mw.pm, "custom_sync_url"):
        try:
            endpoint = mw.pm.custom_sync_url() or ""
        except Exception:
            endpoint = ""
    hkey = getattr(auth, "hkey", "") or ""

    _sync_poll_in_flight = True
    _last_sync_poll_ts = now

    def _bg_check() -> tuple[str, bool]:
        try:
            from anki.sync_pb2 import SyncStatusResponse

            resp = mw.col.sync_status(auth)
            req = getattr(resp, "required", 0)
            if req == SyncStatusResponse.FULL_SYNC:
                return ("full", True)
            if req == SyncStatusResponse.NO_CHANGES:
                return ("synced", False)
            # NORMAL_SYNC: either local, remote, or both
            if not has_local:
                return ("remote", True)
            # Local has changes; check server USN/mod to see if remote ALSO changed
            srv_usn, srv_mod = _fetch_remote_meta_usn(endpoint, hkey)
            has_remote = False
            if srv_usn is not None and local_usn > 0:
                has_remote = srv_usn > local_usn
            elif srv_mod is not None and col_ls > 0:
                has_remote = srv_mod > col_ls
            return ("both" if has_remote else "local", has_remote)
        except Exception:
            # Offline / NAS unreachable: fall back quietly to local state
            return ("local" if has_local else "synced", _current_remote_dirty)

    def _on_done(fut: Any) -> None:
        global _sync_poll_in_flight, _current_remote_dirty
        _sync_poll_in_flight = False
        try:
            state, remote_dirty = fut.result()
        except Exception:
            return
        _current_remote_dirty = bool(remote_dirty)
        _apply_sync_badge(state)

    mw.taskman.run_in_background(_bg_check, _on_done, uses_collection=False)


def _on_sync_did_finish() -> None:
    global _current_remote_dirty
    _current_remote_dirty = False
    _apply_sync_badge("synced")
    QTimer.singleShot(800, lambda: _schedule_sync_status_poll(0.0))


def _on_profile_did_open_sync() -> None:
    global _sync_poll_timer
    if mw is None:
        return
    cfg = _get_config()
    if not cfg.get("smart_sync_indicator", True):
        return
    interval_sec = max(30, int(cfg.get("sync_poll_interval_sec", 120)))
    if _sync_poll_timer is None:
        _sync_poll_timer = QTimer(mw)
        _sync_poll_timer.timeout.connect(lambda: _schedule_sync_status_poll(10.0))
    _sync_poll_timer.start(interval_sec * 1000)
    QTimer.singleShot(1500, lambda: _schedule_sync_status_poll(0.0))


def _on_reviewer_did_answer_card_sync(reviewer: Any, card: Any, ease: int) -> None:
    if _current_sync_state != "full":
        _apply_sync_badge("both" if _current_remote_dirty else "local")


_tools_action: Any = None


def _open_doom_settings() -> None:
    from .dialog import DoomAnkiDialog

    oled_default = bool(_get_config().get("oled_ui_default", False))

    def _on_saved(_cfg: dict[str, Any]) -> None:
        global _manual_controls, _oled_ui_override
        nonlocal oled_default
        _manual_controls = None
        saved_oled_default = bool(_cfg.get("oled_ui_default", False))
        if oled_default != saved_oled_default:
            _oled_ui_override = None
            oled_default = saved_oled_default
        _menubar_overrides.clear()
        _refresh_oled_ui()
        _apply_reviewer_card_appearance()
        _apply_window_identity()
        _setup_fullscreen_shortcuts()
        _sync_bars_visibility()
        if mw.toolbar is not None:
            mw.toolbar.draw()
            mw.toolbar.redraw()
        if mw.state == "deckBrowser":
            mw.deckBrowser.refresh()
        elif mw.state == "overview":
            mw.overview.refresh()

    dlg = DoomAnkiDialog(__name__, _get_config, on_saved=_on_saved, parent=mw)
    try:
        dlg.exec()
    finally:
        dlg.deleteLater()


def _insert_tools_action_in_addons_section(action: Any) -> None:
    """Insert action alphabetically inside the bottom add-ons section of Tools (after Preferences)."""
    if mw is None or not hasattr(mw, "form") or not hasattr(mw.form, "menuTools"):
        return
    menu = mw.form.menuTools
    if action in menu.actions():
        menu.removeAction(action)
    actions = menu.actions()

    pref_idx = -1
    for i, act in enumerate(actions):
        if act is getattr(mw.form, "actionPreferences", None) or act.text().replace("&", "").strip().lower() == "preferences":
            pref_idx = i
            break

    section_start = len(actions)
    if pref_idx >= 0:
        if pref_idx + 1 < len(actions) and actions[pref_idx + 1].isSeparator():
            section_start = pref_idx + 2
        else:
            sep = menu.addSeparator()
            if pref_idx + 1 < len(actions):
                menu.removeAction(sep)
                menu.insertAction(actions[pref_idx + 1], sep)
            actions = menu.actions()
            section_start = actions.index(sep) + 1

    target_key = action.text().replace("&", "").strip().lower()
    for existing in actions[section_start:]:
        if existing.isSeparator():
            continue
        existing_key = existing.text().replace("&", "").strip().lower()
        if existing_key and target_key < existing_key:
            menu.insertAction(existing, action)
            return
    menu.addAction(action)


def _init() -> None:
    global _initialized, _tools_action
    if mw is None or _initialized:
        return
    _initialized = True
    _register_bundled_fonts()
    gui_hooks.top_toolbar_did_redraw.append(_on_top_toolbar_did_redraw)
    gui_hooks.deck_browser_did_render.append(_on_deck_browser_did_render)
    if hasattr(gui_hooks, "overview_did_refresh"):
        gui_hooks.overview_did_refresh.append(_on_overview_did_refresh)
    gui_hooks.reviewer_did_show_question.append(_on_reviewer_did_show_question)
    gui_hooks.reviewer_did_show_answer.append(_on_reviewer_did_show_answer)
    gui_hooks.reviewer_did_answer_card.append(_on_reviewer_did_answer_card)
    gui_hooks.reviewer_did_answer_card.append(_on_reviewer_did_answer_card_sync)
    gui_hooks.webview_will_set_content.append(_on_webview_will_set_content)
    gui_hooks.webview_did_receive_js_message.append(_on_review_background_message)
    gui_hooks.webview_did_receive_js_message.append(_on_start_studying_message)
    gui_hooks.state_did_change.append(_on_auto_session_state_change)
    if hasattr(gui_hooks, "webview_did_inject_style_into_page"):
        gui_hooks.webview_did_inject_style_into_page.append(_sync_toolbar_bg_to_congrats)
        gui_hooks.webview_did_inject_style_into_page.append(_sync_oled_webview)
    gui_hooks.state_did_change.append(_on_state_did_change)
    if hasattr(gui_hooks, "sync_did_finish"):
        gui_hooks.sync_did_finish.append(_on_sync_did_finish)
    if hasattr(gui_hooks, "theme_did_change"):
        gui_hooks.theme_did_change.append(_on_theme_did_change)
    gui_hooks.collection_did_load.append(_apply_startup_deck_folding)
    gui_hooks.profile_did_open.append(_apply_startup_layout)
    gui_hooks.profile_did_open.append(_on_profile_did_open_appearance)
    gui_hooks.profile_did_open.append(_apply_window_identity)
    gui_hooks.profile_did_open.append(_on_profile_did_open_sync)
    _apply_qt_monokai_theme()
    _setup_window_identity()
    _setup_menubar()
    _setup_fullscreen_shortcuts()
    # Register Tools -> Doom Anki alphabetically after Preferences
    from aqt.qt import QAction
    _tools_action = QAction("Doom Anki", mw)
    _tools_action.triggered.connect(_open_doom_settings)
    _insert_tools_action_in_addons_section(_tools_action)
    mw.form.menuTools.aboutToShow.connect(lambda: _insert_tools_action_in_addons_section(_tools_action))
    # Apply immediately if toolbar already rendered
    if hasattr(mw, "toolbar") and mw.toolbar is not None:
        _on_top_toolbar_did_redraw(mw.toolbar)


_init()
