# Doom Anki

Personal opinionated Anki desktop configuration add-on (Monokai Pro/Light-inspired theming, Atkinson Hyperlegible typography, pixel-aligned distraction-free layout, keyboard shortcuts, and smart 5-state Sync indicator).

> **Note:** Doom Anki is my personal Anki desktop config packaged as a standalone add-on so it can be toggled easily via **Tools → Doom Anki** or shared as an `.ankiaddon`.

## Features

### 1. Global Monokai Pro/Light-Inspired Theme
- Overrides all 59 Anki WebView CSS design tokens plus Qt QSS for native windows (Browse, Add, Preferences, Stats, Deck Options).
- **Dark palette:** `#2D2A2E` main canvas, `#221F22` dark chrome (borderless overhanging top toolbar pill, decklist card, bottom bar, menu bar), `#19181A` splitters/insets, `#403E41` controls, `#5B595C` scrollbar thumbs, `#FCFCFA` text, and `#78DCE8` / `#FF6188` / `#A9DC76` state accents.
- **Light palette:** `#FAF4F2` main canvas, `#EDE7E5` chrome, `#E0DAD9` borders, `#29242A` text, `#1C8CA8` / `#E14775` / `#269D69` accents.
- **Windows 11 title bar sync, custom Anki icon & clean title:** Syncs the native Windows 11 title bar via `DwmSetWindowAttribute`, sets the window title to `"Anki"`, and applies the custom Anki icon (`assets/amgi_icon.ico`) while keeping native Snap Layouts and resizing.

### 2. Typography & Distraction-Free Layout
- **Fonts:** `Atkinson Hyperlegible Next` for UI/card fallback; `Atkinson Hyperlegible Mono` (`tabular-nums`) for toolbar items, buttons, decklist, and counts.
- **Top toolbar:** Equal-width flex boxes centered on `Browse`; dynamic review top-bar background matching the active card; 5-state Monokai Pro `Sync` indicator (White = synced, Blue = local only, Red = remote only, Purple = both, Yellow = full sync).
- **Decklist & Reviewer:** Centered rounded decklist card with 4-digit zero-padded counts, hover-only reviewer counts & button intervals, and solid-colored Monokai Pro answer confirmation pills.

### 3. Shortcuts & Fullscreen Mode
- **`Z`:** Undo in `review`, `overview`, and `deckBrowser` (ignored while typing in text inputs).
- **`Alt` (solo tap):** Auto-hides the menu bar by default; tap `Alt` to show/hide it.
- **`Alt+Enter`:** Fullscreen with hidden bars and top/bottom edge hover-to-reveal.
- **`Alt+B`:** Toggle top/bottom bars in windowed mode.
- **`Alt+0`:** Reset window to centered `667 × 570`.

## Settings
Open **Tools → Doom Anki** for quick feature toggles, or edit `config.json` directly via **Tools → Add-ons → Doom Anki → Config**.
