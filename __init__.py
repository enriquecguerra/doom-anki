from __future__ import annotations

import ctypes
import json
import pathlib
import sys
import time
import urllib.request
from urllib.parse import quote
from typing import Any, Callable

from aqt import gui_hooks, mw
from aqt.qt import (
    QApplication,
    QCursor,
    QDialog,
    QEasingCurve,
    QEvent,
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
    QShortcut,
    QTextEdit,
    QTimer,
    QWidget,
    Qt,
)
from aqt.theme import theme_manager


_fullscreen_shortcuts: list[QShortcut] = []
_reset_size_shortcut: QShortcut | None = None
_toggle_bars_shortcut: QShortcut | None = None
_manual_bars_hidden: bool | None = None
_windowed_menubar_shown = True
_review_menubar_override: bool | None = None
_fullscreen_menubar_override: bool | None = None
_startup_layout_applied = False
_was_maximized_before_fullscreen: bool = False
_fullscreen_hover_timer: QTimer | None = None
_titlebar_filter: QObject | None = None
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


def _get_config() -> dict[str, Any]:
    if mw is None:
        return {}
    return mw.addonManager.getConfig(__name__) or {}


# --- 1. Equal-width Atkinson Mono boxes + pixel-exact centering of Browse in the top toolbar ---

def _build_center_browse_js(mono_font: str, equal_boxes: bool) -> str:
    mono_css = f"'{mono_font}', ui-monospace, 'Cascadia Mono', Consolas, monospace"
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
        target.style.setProperty('gap', '0px', 'important');
        for (var i = 0; i < items.length; i++) {{
            items[i].style.setProperty('font-family', MONO, 'important');
            items[i].style.setProperty('font-variant-numeric', 'tabular-nums', 'important');
            items[i].style.setProperty('background', 'transparent', 'important');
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
            var maxBox = Math.floor((window.innerWidth - 16) / items.length);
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
    if cfg.get("center_toolbar_on_browse", True) and hasattr(toolbar, "web"):
        mono = str(cfg.get("ui_font_mono", "Atkinson Hyperlegible Mono"))
        eq = bool(cfg.get("equal_width_toolbar_items", True))
        toolbar.web.eval(_build_center_browse_js(mono, eq))
    _apply_sync_badge(_current_sync_state)
    if mw is not None:
        _sync_toolbar_bg_to_congrats(getattr(mw, "web", None))


# --- 1b. Monospace 4-digit zero-padded counts (XXXX + XXXX + XXXX) + Atkinson Mono buttons ---

def _build_center_counts_js(mono_font: str) -> str:
    mono_css = f"'{mono_font}', ui-monospace, 'Cascadia Mono', Consolas, monospace"
    return f"""
(function() {{
    var MONO = {mono_css!r};

    function padCountEl(el, digits) {{
        if (!el) return;
        var target = el.querySelector('u') || el;
        var raw = (target.textContent || '').trim();
        if (/^\\d+$/.test(raw) && raw.length < digits) {{
            target.textContent = raw.padStart(digits, '0');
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
            padCountEl(newEl, 4);
            padCountEl(learnEl, 4);
            padCountEl(revEl, 4);

            stat.style.setProperty('font-family', MONO, 'important');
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


def _set_toolbar_surrounding_bg(color: str | None) -> None:
    if mw is None or not hasattr(mw, "toolbar") or mw.toolbar is None or not hasattr(mw.toolbar, "web"):
        return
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
        if is_current() and isinstance(color, str) and color.startswith("rgb("):
            _set_toolbar_surrounding_bg(color)

    web.evalWithCallback(script, apply)


def _sync_toolbar_bg_to_card() -> None:
    if mw is None or str(getattr(mw, "state", "")) != "review":
        return
    web = getattr(getattr(mw, "reviewer", None), "web", None)
    if web is not None:
        _sync_toolbar_bg(web, lambda: mw is not None and mw.state == "review")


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
    if _get_config().get("monokai_pro_theme", True):
        color = "#2D2A2E" if theme_manager.night_mode else "#FAF4F2"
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
    if cfg.get("center_counts_on_learn", True):
        if mw and hasattr(mw, "reviewer") and hasattr(mw.reviewer, "bottom"):
            mono = str(cfg.get("ui_font_mono", "Atkinson Hyperlegible Mono"))
            mw.reviewer.bottom.web.eval(_build_center_counts_js(mono))
    _sync_toolbar_bg_to_card()
    QTimer.singleShot(50, _sync_toolbar_bg_to_card)


def _on_reviewer_did_show_answer(card: Any) -> None:
    _sync_toolbar_bg_to_card()


# --- 1d. Center Decklist table (Deck..Due, ignoring trailing gear column) & bottom deck buttons ---

_CENTER_DECKLIST_JS = r"""
(function() {
    function formatDeckTable(tbl) {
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

        // 2. Zero-pad all deck counts to 4 digits (e.g. 0000, 0001, 0044, 3968)
        // Anki marks 0 as .zero-count (gray) and non-zero as .new-count / .learn-count / .review-count (blue/red/green)
        var countCells = tbl.querySelectorAll('tr.deck td[align="end"]');
        for (var c = 0; c < countCells.length; c++) {
            var cell = countCells[c];
            var spans = cell.querySelectorAll('span:not(.bury-count)');
            if (spans.length > 0) {
                for (var s = 0; s < spans.length; s++) {
                    var raw = (spans[s].textContent || '').trim();
                    if (/^\d+$/.test(raw) && raw.length < 4) {
                        spans[s].textContent = raw.padStart(4, '0');
                    }
                }
            } else {
                var rawCell = (cell.textContent || '').trim();
                if (/^\d+$/.test(rawCell) && rawCell.length < 4) {
                    cell.textContent = rawCell.padStart(4, '0');
                }
            }
        }
    }

    function alignDecklist() {
        var viewCenter = window.innerWidth / 2.0;
        var tables = document.querySelectorAll('table');
        for (var i = 0; i < tables.length; i++) {
            var tbl = tables[i];
            var headerRow = tbl.querySelector('tr');
            if (!headerRow || headerRow.querySelectorAll('th').length < 4) continue;
            formatDeckTable(tbl);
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
    }
    alignDecklist();
    requestAnimationFrame(alignDecklist);
    setTimeout(alignDecklist, 80);
    if (!window.__henryDecklistResize) {
        window.__henryDecklistResize = true;
        window.addEventListener('resize', alignDecklist);
        var obs = new MutationObserver(function() {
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


def _on_deck_browser_did_render(deck_browser: Any) -> None:
    cfg = _get_config()
    if not cfg.get("center_decklist_on_browse", True):
        return
    if hasattr(deck_browser, "web"):
        deck_browser.web.eval(_CENTER_DECKLIST_JS)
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
"""


def _build_deckbrowser_css(mono_font: str) -> str:
    return f"""
<style id="henry-deckbrowser-style">
table, th, td, a.deck, .count, .collapse {{
    font-family: '{mono_font}', ui-monospace, 'Cascadia Mono', Consolas, monospace !important;
    font-variant-numeric: tabular-nums !important;
}}
th {{
    padding: 0 12px 6px 12px !important;
}}
th:first-child, td.decktd, a.deck {{
    text-align: left !important;
}}
th.count, tr.deck td[align="end"] {{
    text-align: center !important;
    min-width: 5em !important;
}}
body.nightMode .zero-count {{
    color: #727072 !important;
}}
body.nightMode.fancy table {{
    background: #221F22 !important;
    border: none !important;
}}
body.nightMode .current td,
body.nightMode tr:hover:not(.top-level-drag-row) td {{
    background: #2D2A2E !important;
}}
body:not(.nightMode).fancy table {{
    background: #EDE7E5 !important;
    border: none !important;
}}
body:not(.nightMode) .current td,
body:not(.nightMode) tr:hover:not(.top-level-drag-row) td {{
    background: #FAF4F2 !important;
}}
</style>
"""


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

/* Monokai Pro Answer Buttons (Dark) */
body.nightMode button[data-ease="1"] {
    color: #FF6188 !important;
    background: rgba(255, 97, 136, 0.14) !important;
    border: 1px solid rgba(255, 97, 136, 0.45) !important;
}
body.nightMode button[data-ease="1"]:hover {
    color: #19181A !important;
    background: #FF6188 !important;
    border-color: #FF6188 !important;
}
body.nightMode button[data-ease="1"] .nobold,
body.nightMode button[data-ease="1"]:hover .nobold {
    color: #FF6188 !important;
}
body.nightMode button[data-ease="2"] {
    color: #FC9867 !important;
    background: rgba(252, 152, 103, 0.14) !important;
    border: 1px solid rgba(252, 152, 103, 0.45) !important;
}
body.nightMode button[data-ease="2"]:hover {
    color: #19181A !important;
    background: #FC9867 !important;
    border-color: #FC9867 !important;
}
body.nightMode button[data-ease="2"] .nobold,
body.nightMode button[data-ease="2"]:hover .nobold {
    color: #FC9867 !important;
}
body.nightMode button[data-ease="3"] {
    color: #A9DC76 !important;
    background: rgba(169, 220, 118, 0.14) !important;
    border: 1px solid rgba(169, 220, 118, 0.45) !important;
}
body.nightMode button[data-ease="3"]:hover {
    color: #19181A !important;
    background: #A9DC76 !important;
    border-color: #A9DC76 !important;
}
body.nightMode button[data-ease="3"] .nobold,
body.nightMode button[data-ease="3"]:hover .nobold {
    color: #A9DC76 !important;
}
body.nightMode button[data-ease="4"] {
    color: #78DCE8 !important;
    background: rgba(120, 220, 232, 0.14) !important;
    border: 1px solid rgba(120, 220, 232, 0.45) !important;
}
body.nightMode button[data-ease="4"]:hover {
    color: #19181A !important;
    background: #78DCE8 !important;
    border-color: #78DCE8 !important;
}
body.nightMode button[data-ease="4"] .nobold,
body.nightMode button[data-ease="4"]:hover .nobold {
    color: #78DCE8 !important;
}

/* Monokai Pro Answer Buttons (Light) */
body:not(.nightMode) button[data-ease="1"] {
    color: #E14775 !important;
    background: rgba(225, 71, 117, 0.12) !important;
    border: 1px solid rgba(225, 71, 117, 0.45) !important;
}
body:not(.nightMode) button[data-ease="1"]:hover {
    color: #FAF4F2 !important;
    background: #E14775 !important;
    border-color: #E14775 !important;
}
body:not(.nightMode) button[data-ease="1"] .nobold,
body:not(.nightMode) button[data-ease="1"]:hover .nobold {
    color: #E14775 !important;
}
body:not(.nightMode) button[data-ease="2"] {
    color: #E16032 !important;
    background: rgba(225, 96, 50, 0.12) !important;
    border: 1px solid rgba(225, 96, 50, 0.45) !important;
}
body:not(.nightMode) button[data-ease="2"]:hover {
    color: #FAF4F2 !important;
    background: #E16032 !important;
    border-color: #E16032 !important;
}
body:not(.nightMode) button[data-ease="2"] .nobold,
body:not(.nightMode) button[data-ease="2"]:hover .nobold {
    color: #E16032 !important;
}
body:not(.nightMode) button[data-ease="3"] {
    color: #269D69 !important;
    background: rgba(38, 157, 105, 0.12) !important;
    border: 1px solid rgba(38, 157, 105, 0.45) !important;
}
body:not(.nightMode) button[data-ease="3"]:hover {
    color: #FAF4F2 !important;
    background: #269D69 !important;
    border-color: #269D69 !important;
}
body:not(.nightMode) button[data-ease="3"] .nobold,
body:not(.nightMode) button[data-ease="3"]:hover .nobold {
    color: #269D69 !important;
}
body:not(.nightMode) button[data-ease="4"] {
    color: #1C8CA8 !important;
    background: rgba(28, 140, 168, 0.12) !important;
    border: 1px solid rgba(28, 140, 168, 0.45) !important;
}
body:not(.nightMode) button[data-ease="4"]:hover {
    color: #FAF4F2 !important;
    background: #1C8CA8 !important;
    border-color: #1C8CA8 !important;
}
body:not(.nightMode) button[data-ease="4"] .nobold,
body:not(.nightMode) button[data-ease="4"]:hover .nobold {
    color: #1C8CA8 !important;
}
</style>
"""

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


def _rgb_to_colorref(r: int, g: int, b: int) -> int:
    return (r & 0xFF) | ((g & 0xFF) << 8) | ((b & 0xFF) << 16)


def _apply_windows_titlebar_color(widget: QWidget) -> None:
    if sys.platform != "win32":
        return
    cfg = _get_config()
    if not cfg.get("monokai_pro_theme", True):
        return
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        if theme_manager.night_mode:
            caption = _rgb_to_colorref(0x22, 0x1F, 0x22)  # #221F22
            text = _rgb_to_colorref(0xC1, 0xC0, 0xC0)     # #C1C0C0
            border = _rgb_to_colorref(0x40, 0x3E, 0x41)   # #403E41
        else:
            caption = _rgb_to_colorref(0xED, 0xE7, 0xE5)  # #EDE7E5
            text = _rgb_to_colorref(0x70, 0x6B, 0x6E)     # #706B6E
            border = _rgb_to_colorref(0xE0, 0xDA, 0xD9)   # #E0DAD9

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
        if (
            event is not None
            and event.type() == QEvent.Type.Show
            and isinstance(obj, (QMainWindow, QDialog))
        ):
            QTimer.singleShot(0, lambda w=obj: _apply_windows_titlebar_color(w))
        return False


def _apply_all_titlebars() -> None:
    app = QApplication.instance()
    if app is None:
        return
    for w in app.topLevelWidgets():
        if isinstance(w, (QMainWindow, QDialog)) and w.isVisible():
            _apply_windows_titlebar_color(w)


def _apply_qt_monokai_theme() -> None:
    global _titlebar_filter
    cfg = _get_config()
    if not cfg.get("monokai_pro_theme", True):
        return
    app = QApplication.instance()
    if app is None:
        return
    qss = _MONOKAI_PRO_QT_DARK_QSS if theme_manager.night_mode else _MONOKAI_PRO_QT_LIGHT_QSS
    existing = app.styleSheet() or ""
    marker = "/* HENRY_MONOKAI_PRO */"
    if marker in existing:
        existing = existing.split(marker, 1)[0]
    app.setStyleSheet(existing + "\n" + marker + "\n" + qss)
    if sys.platform == "win32":
        if _titlebar_filter is None:
            _titlebar_filter = _TitlebarColorFilter(app)
            app.installEventFilter(_titlebar_filter)
        _apply_all_titlebars()


def _on_theme_did_change() -> None:
    _apply_qt_monokai_theme()
    if mw is not None:
        _sync_toolbar_bg_to_congrats(getattr(mw, "web", None))


def _on_webview_will_set_content(web_content: Any, context: Any) -> None:
    # Standard overview HTML can replace Congrats without a screen change.
    if mw is not None and context is getattr(mw, "overview", None) and context is not None:
        _set_toolbar_surrounding_bg(None)
    cfg = _get_config()
    web_content.head += _bundled_fonts_css
    sans = str(cfg.get("ui_font_sans", "Atkinson Hyperlegible Next")).strip()
    mono = str(cfg.get("ui_font_mono", "Atkinson Hyperlegible Mono")).strip()

    if cfg.get("monokai_pro_theme", True):
        web_content.head += _MONOKAI_PRO_WEB_CSS

    ctx_name = type(context).__name__
    css_joined = " ".join(getattr(web_content, "css", []) or [])
    if ctx_name == "DeckBrowser":
        web_content.head += _build_deckbrowser_css(mono)
    elif cfg.get("monokai_pro_theme", True) and (ctx_name == "ReviewerBottomBar" or "reviewer-bottom.css" in css_joined):
        web_content.head += _BOTTOMBAR_MONOKAI_CSS
        if cfg.get("hover_only_counts_and_intervals", True):
            web_content.head += _HOVER_ONLY_COUNTS_INTERVALS_CSS

    font_css = f"""
    <style>
    body {{
        font-family: '{sans}', system-ui, -apple-system, sans-serif;
    }}
    button, .hitem, .stattxt, code, pre {{
        font-family: '{mono}', ui-monospace, 'Cascadia Mono', Consolas, monospace !important;
        font-variant-numeric: tabular-nums;
    }}
    </style>
    """
    web_content.head += font_css

    if cfg.get("stable_card_scrollbar_gutter", True) and mw and hasattr(mw, "reviewer") and context is mw.reviewer:
        web_content.head += _OVERLAY_SCROLLBAR_CSS


# --- 2. Map Z to Undo ---

def _safe_undo() -> None:
    if mw is None:
        return
    focused = QApplication.focusWidget()
    if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)):
        return
    if hasattr(mw, "onUndo"):
        mw.onUndo()


def _on_shortcuts_will_change(state: Any, state_shortcuts: list[tuple[str, Any]]) -> None:
    cfg = _get_config()
    key = str(cfg.get("undo_shortcut", "z")).strip()
    if not key:
        return
    allowed_states = set(cfg.get("undo_states", ["review", "overview", "deckBrowser"]))
    if str(state) in allowed_states:
        state_shortcuts.append((key, _safe_undo))


# --- 3. Full-screen (Alt+Enter) & Zen Review bar hiding with edge hover-to-reveal ---

def _bars_should_be_hidden() -> bool:
    if mw is None:
        return False
    cfg = _get_config()
    state = getattr(mw, "state", "")
    if state == "review" and _manual_bars_hidden is not None:
        return _manual_bars_hidden
    if mw.isFullScreen() and cfg.get("hide_bars_in_fullscreen", True):
        if state in ("deckBrowser", "overview") and cfg.get("keep_bars_on_fullscreen_deck_screens", False):
            return False
        return True
    return state == "review" and bool(cfg.get("hide_bars_in_review", False))


def _poll_fullscreen_hover() -> None:
    if mw is None or not _bars_should_be_hidden():
        _stop_fullscreen_hover_timer()
        return
    cfg = _get_config()
    if not cfg.get("hover_reveal_bars_in_fullscreen", True):
        return

    top_bar = getattr(mw, "toolbarWeb", None)
    bot_bar = getattr(mw, "bottomWeb", None)
    if not mw.isActiveWindow():
        if top_bar is not None and top_bar.isVisible():
            top_bar.setVisible(False)
        if bot_bar is not None and bot_bar.isVisible():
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

    if top_bar is not None:
        trigger_top = top_offset + 14
        keep_top = top_offset + max(top_bar.height() + 12, 48)
        if top_bar.isVisible():
            if not in_x or pos.y() > keep_top or pos.y() < top_offset:
                top_bar.setVisible(False)
        elif in_x and top_offset <= pos.y() <= trigger_top:
            top_bar.setVisible(True)

    if bot_bar is not None:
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
    shown = _windowed_menubar_shown
    if getattr(mw, "state", "") == "review" and cfg.get("hide_menubar_in_review", False):
        shown = bool(_review_menubar_override)
    if mw.isFullScreen():
        if _fullscreen_menubar_override is not None:
            shown = _fullscreen_menubar_override
        elif cfg.get("hide_menubar_in_fullscreen", True):
            shown = False
    _set_menubar_shown(shown)


def _toggle_menubar() -> None:
    global _windowed_menubar_shown, _review_menubar_override, _fullscreen_menubar_override
    cfg = _get_config()
    shown = not _is_menubar_shown()
    if mw.isFullScreen():
        _fullscreen_menubar_override = shown
    elif mw.state == "review" and cfg.get("hide_menubar_in_review", False):
        _review_menubar_override = shown
    else:
        _windowed_menubar_shown = shown
    _sync_menubar_visibility(cfg)


def _sync_bars_visibility() -> None:
    if mw is None:
        return
    _sync_menubar_visibility(_get_config())
    _sync_webview_bars()


def _sync_webview_bars() -> None:
    hidden = _bars_should_be_hidden()
    if hasattr(mw, "toolbarWeb") and mw.toolbarWeb is not None:
        mw.toolbarWeb.setVisible(not hidden)
    if hasattr(mw, "bottomWeb") and mw.bottomWeb is not None:
        mw.bottomWeb.setVisible(not hidden)
    if hidden:
        _start_fullscreen_hover_timer()
    else:
        _stop_fullscreen_hover_timer()


def _cancel_alt_menubar_toggle() -> None:
    if _alt_menubar_filter is not None and hasattr(_alt_menubar_filter, "cancel_alt"):
        _alt_menubar_filter.cancel_alt()


def _toggle_bars_manual() -> None:
    global _manual_bars_hidden
    _cancel_alt_menubar_toggle()
    if mw is None or mw.state != "review":
        return
    _manual_bars_hidden = not _bars_should_be_hidden()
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
    global _manual_bars_hidden, _review_menubar_override
    if mw is None:
        return
    if new_state == "review" and old_state != "review":
        _manual_bars_hidden = None
        _review_menubar_override = None
    if str(new_state) != "review":
        _set_toolbar_surrounding_bg(None)
    _sync_bars_visibility()


def _reset_window_size() -> None:
    _cancel_alt_menubar_toggle()
    if mw is None:
        return
    cfg = _get_config()
    w = int(cfg.get("default_window_width", 667))
    h = int(cfg.get("default_window_height", 570))

    if mw.isFullScreen() or mw.isMaximized():
        mw.showNormal()
    _sync_bars_visibility()

    mw.resize(w, h)
    screen = mw.screen() or QApplication.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        x = avail.x() + max(0, (avail.width() - w) // 2)
        y = avail.y() + max(0, (avail.height() - h) // 2)
        mw.move(x, y)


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


def _apply_startup_layout() -> None:
    global _startup_layout_applied
    if _startup_layout_applied:
        return
    _startup_layout_applied = True
    if _get_config().get("center_window_on_startup", False):
        _reset_window_size()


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
        sc.activated.connect(callback)
        _fullscreen_shortcuts.append(sc)


def _setup_fullscreen_shortcuts() -> None:
    if mw is None:
        return
    cfg = _get_config()
    keys = cfg.get("fullscreen_shortcuts", ["Alt+Return", "Alt+Enter"])
    if isinstance(keys, str):
        keys = [keys]
    for key in keys:
        _bind_alt_shortcut(str(key).strip(), _toggle_fullscreen)

    reset_key = str(cfg.get("reset_window_size_shortcut", "Alt+0")).strip()
    if reset_key:
        _bind_alt_shortcut(reset_key, _reset_window_size)

    toggle_bars_key = str(cfg.get("toggle_bars_shortcut", "Alt+B")).strip()
    if toggle_bars_key:
        _bind_alt_shortcut(toggle_bars_key, _toggle_bars_manual)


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
        global _fullscreen_menubar_override, _manual_bars_hidden
        if mw is None or event is None:
            return False
        etype = event.type()
        if etype == QEvent.Type.WindowStateChange and obj is mw:
            was_fullscreen = bool(event.oldState() & Qt.WindowState.WindowFullScreen)
            if was_fullscreen != mw.isFullScreen():
                _fullscreen_menubar_override = None
                _manual_bars_hidden = None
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
                if nvkey == 0x0D or key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self._other_key_pressed = True
                    _toggle_fullscreen()
                    return True
                if nvkey == 0x30:  # '0'
                    self._other_key_pressed = True
                    _reset_window_size()
                    return True
                if nvkey == 0x42:  # 'B'
                    self._other_key_pressed = True
                    _toggle_bars_manual()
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
                    and _get_config().get("auto_hide_menubar", True)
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
    global _setting_window_title
    if mw is None:
        return
    cfg = _get_config()
    title = cfg.get("window_title", "Anki")
    if isinstance(title, str) and title and mw.windowTitle() != title:
        _setting_window_title = True
        try:
            mw.setWindowTitle(title)
        finally:
            _setting_window_title = False

    if cfg.get("use_amgi_icon", True):
        assets = pathlib.Path(__file__).resolve().parent / "assets"
        icon_path = assets / "amgi_icon.ico"
        if not icon_path.exists():
            icon_path = assets / "amgi_icon.png"
        if icon_path.exists():
            icon = QIcon(str(icon_path))
            if not icon.isNull():
                mw.setWindowIcon(icon)
                app = QApplication.instance()
                if app is not None:
                    app.setWindowIcon(icon)


class _WindowTitleFilter(QObject):
    def eventFilter(self, obj: Any, event: Any) -> bool:
        if (
            obj is mw
            and event is not None
            and event.type() == QEvent.Type.WindowTitleChange
            and not _setting_window_title
        ):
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
    mono = str(cfg.get("ui_font_mono", "Atkinson Hyperlegible Mono")).strip()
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
        f"font-family: '{mono}', Consolas, monospace; font-size: 13px; font-weight: 700; "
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
    if not cfg.get("smart_sync_indicator", True):
        return
    tip = _SYNC_TOOLTIPS.get(state, "Sync")
    js = (
        "(function(){"
        "var el = document.getElementById('sync');"
        "if (!el) return;"
        f"el.setAttribute('data-henry-sync', {state!r});"
        f"el.setAttribute('title', {tip!r});"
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

    def _on_saved(_cfg: dict[str, Any]) -> None:
        _apply_qt_monokai_theme()
        _apply_window_identity()
        _sync_bars_visibility()
        if mw is not None and hasattr(mw, "toolbar") and mw.toolbar is not None:
            _on_top_toolbar_did_redraw(mw.toolbar)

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
    gui_hooks.reviewer_did_show_question.append(_on_reviewer_did_show_question)
    gui_hooks.reviewer_did_show_answer.append(_on_reviewer_did_show_answer)
    gui_hooks.reviewer_did_answer_card.append(_on_reviewer_did_answer_card)
    gui_hooks.reviewer_did_answer_card.append(_on_reviewer_did_answer_card_sync)
    gui_hooks.webview_will_set_content.append(_on_webview_will_set_content)
    if hasattr(gui_hooks, "webview_did_inject_style_into_page"):
        gui_hooks.webview_did_inject_style_into_page.append(_sync_toolbar_bg_to_congrats)
    gui_hooks.state_shortcuts_will_change.append(_on_shortcuts_will_change)
    gui_hooks.state_did_change.append(_on_state_did_change)
    if hasattr(gui_hooks, "sync_did_finish"):
        gui_hooks.sync_did_finish.append(_on_sync_did_finish)
    if hasattr(gui_hooks, "theme_did_change"):
        gui_hooks.theme_did_change.append(_on_theme_did_change)
    gui_hooks.collection_did_load.append(_apply_startup_deck_folding)
    gui_hooks.profile_did_open.append(_apply_startup_layout)
    gui_hooks.profile_did_open.append(_apply_qt_monokai_theme)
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
