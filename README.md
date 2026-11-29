# Doom Anki

Doom Anki takes its name and its approach to opinionated defaults from [Doom Emacs](https://github.com/doomemacs/core).

Personal opinionated Anki desktop configuration add-on (Monokai Pro/Light-inspired theming, Atkinson Hyperlegible typography, pixel-aligned distraction-free layout, keyboard shortcuts, and smart 5-state Sync indicator).

> **Note:** Doom Anki is my personal Anki desktop config packaged as a standalone add-on so it can be toggled easily via **Tools → Doom Anki** or shared as an `.ankiaddon`.

## Features

### 1. Global Monokai Pro/Light-Inspired Theme
- Overrides all 59 Anki WebView CSS design tokens plus Qt QSS for native windows (Browse, Add, Preferences, Stats, Deck Options).
- **Dark palette:** `#2D2A2E` main canvas, `#221F22` dark chrome (borderless overhanging top toolbar pill, decklist card, bottom bar, menu bar), `#19181A` splitters/insets, `#403E41` controls, `#5B595C` scrollbar thumbs, `#FCFCFA` text, and `#78DCE8` / `#FF6188` / `#A9DC76` state accents.
- **Light palette:** `#FAF4F2` main canvas, `#EDE7E5` chrome, `#E0DAD9` borders, `#29242A` text, `#1C8CA8` / `#E14775` / `#269D69` accents.
- **Windows 11 title bar sync, custom Anki icon & clean title:** Syncs the native Windows 11 title bar via `DwmSetWindowAttribute`, sets the window title to `"Anki"`, and applies the custom Anki icon (`assets/amgi_icon.ico`) while keeping native Snap Layouts and resizing.

### 2. Typography & Distraction-Free Layout
- **Fonts.** Bundles `Atkinson Hyperlegible Next` and `Atkinson Hyperlegible Mono`, including their variable-weight italics. No system font installation is required. Toolbar items, buttons, and deck counts use monospaced numerals.
- **Top toolbar.** Equal-width flex boxes center `Browse`, and the review top-bar background matches the active card.
- **Five-state sync indicator.** The read-only `Sync` indicator uses the theme's text color when up to date, blue for local changes, red for remote changes, purple for changes on both sides, and yellow when a full one-way sync is required.
- **Decklist & Reviewer:** Centered rounded decklist card with 4-digit zero-padded counts, hover-only reviewer counts & button intervals, and solid-colored Monokai Pro answer confirmation pills.

### 3. Shortcuts & Fullscreen Mode
- **`Z`:** Undo in `review`, `overview`, and `deckBrowser` (ignored while typing in text inputs).
- **`Alt` (solo tap):** The menu bar starts visible in windowed mode. Tap `Alt` to show or hide it. Clicking elsewhere keeps your choice.
- **`Alt+Enter`:** Fullscreen with hidden bars and top/bottom edge hover-to-reveal.
- **`Alt+B`:** Toggle the toolbar and bottom buttons during review. Use solo Alt for the menu bar. The top and bottom bars return to your defaults when you re-enter review or toggle fullscreen.
- **`Alt+0`:** Reset window to centered `667 × 570`.

## Settings
Open **Tools → Doom Anki** to set the Alt+0 window size, choose whether Anki starts in that centered layout, and choose which bars start hidden in the reviewer. By default, Anki restores its previous window geometry and all three bars start visible during windowed review. Enable **Keep bars visible on fullscreen deck screens** to keep the toolbar and bottom buttons visible in the deck list, overview, and finished-deck screen. Under **Deck folders on startup**, choose whether to restore the last fold state (Anki’s default), collapse all folders, or expand all folders. Advanced settings are available via **Tools → Add-ons → Doom Anki → Config**.

## Installation

In Anki Desktop, open **Tools → Add-ons → Get Add-ons** and enter `513671747`. You can also download `Doom_Anki.ankiaddon` from GitHub and use **Install from file**. [AnkiWeb listing](https://ankiweb.net/shared/info/513671747) · [GitHub releases](https://github.com/enriquecguerra/Doom-Anki/releases)

## License

GNU Affero General Public License v3.0. [License text](LICENSE)

The bundled fonts are distributed under the SIL Open Font License 1.1.
[Atkinson Hyperlegible Next license](assets/fonts/atkinson-next/OFL.txt) · [Atkinson Hyperlegible Mono license](assets/fonts/atkinson-mono/OFL.txt)

> This project was created by Enrique C. Guerra with the assistance of agentic AI.
