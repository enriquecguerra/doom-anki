# Doom Anki

Doom Anki takes its name and its approach to opinionated defaults from [Doom Emacs](https://github.com/doomemacs/core).

Personal opinionated Anki desktop configuration add-on (Monokai Pro/Light-inspired theming, Atkinson Hyperlegible typography, pixel-aligned distraction-free layout, keyboard shortcuts, and smart 5-state Sync indicator).

> **Note:** Doom Anki is my personal Anki desktop config packaged as a standalone add-on so it can be toggled easily via **Tools → Doom Anki** or shared as an `.ankiaddon`.

## Screenshots

![Doom Anki’s deck list in dark mode](docs/screenshots/doom-dashboard.png)

![Doom Anki’s Appearance settings](docs/screenshots/doom-settings.png)

In **Appearance → App name**, choose **Default (Anki)**, **Doom Anki**, or **Custom**. On Windows, Doom Anki and custom names replace matching shortcuts in your personal Start menu. Default restores the original shortcuts. Shortcuts installed for all users are left alone. Select **Default (Anki)** before uninstalling if you want to restore the original shortcut. On macOS and Linux, the setting changes the window title.

## Features

### 1. Global Monokai Pro/Light-Inspired Theme
- Overrides all 59 Anki WebView CSS design tokens plus Qt QSS for native windows (Browse, Add, Preferences, Stats, Deck Options).
- **Dark palette:** `#2D2A2E` main canvas, `#221F22` dark chrome (borderless overhanging top toolbar pill, decklist card, bottom bar, menu bar), `#19181A` splitters/insets, `#403E41` controls, `#5B595C` scrollbar thumbs, `#FCFCFA` text, and `#78DCE8` / `#FF6188` / `#A9DC76` state accents.
- **Light palette:** `#FAF4F2` main canvas, `#EDE7E5` chrome, `#E0DAD9` borders, `#29242A` text, `#1C8CA8` / `#E14775` / `#269D69` accents.
- **Window title and icon:** The Doom Anki icon follows the Anki light or dark appearance. It appears in the Windows title bar and the macOS Dock while Anki is running. Windows 11 title-bar colors retain native Snap Layouts and resizing. When the reviewer toolbar pill is hidden, the menu bar follows the card background. The title bar also follows the card when both reviewer bars are hidden, including in OLED UI mode. The window outline is hidden in OLED UI mode or when the title bar matches a pure-black card. On macOS, the title bar takes the same colors, and the window switches to its dark frame when the title bar is dark. On pure black, the grey outline and the thin strip at the top are removed too.

### 2. Typography & Distraction-Free Layout
- **Fonts.** Bundles `Atkinson Hyperlegible Next` and `Atkinson Hyperlegible Mono`, including their variable-weight italics. No system font installation is required. Toolbar items, buttons, and deck counts use monospaced numerals.
- **Top toolbar.** Equal-width flex boxes center `Browse`, and the review top-bar background matches the active card.
- **Five-state sync indicator.** The read-only `Sync` indicator uses the theme's text color when up to date, blue for local changes, red for remote changes, purple for changes on both sides, and yellow when a full one-way sync is required.
- **Decklist & Reviewer:** Centered rounded decklist card with 4-digit zero-padded counts, optional colored blur (click any count to reveal all) or a focused **Begin Session** mode, hover-only reviewer counts & button intervals, and solid-colored Monokai Pro answer confirmation pills. Counts above 9,999 display as `>9999`. In the deck overview, New, Learning, and To Review use the deck list’s digit and font settings, with zero totals in gray.

### 3. Shortcuts & Fullscreen Mode
- **`Z`:** Extra Undo shortcut in the reviewer, deck overview, and deck list. Anki’s built-in Undo shortcuts still work.
- **`Alt` (solo tap):** The menu bar starts visible in windowed mode. Tap `Alt` to show or hide it. Clicking elsewhere keeps your choice.
- **`Alt+Enter`:** Fullscreen with hidden bars and top/bottom edge hover-to-reveal.
- **`Alt+B`:** Toggle the toolbar and bottom buttons during review. Use solo Alt for the menu bar. The top and bottom bars return to your defaults when you re-enter review or toggle fullscreen.
- **`Alt+0`:** Apply the configured window size and position. The default is centered at `667 × 570`.
- **`Alt+9`:** Apply a window layout based on the shorter side of the current display. The centered preset is 90% wide and 88% tall, shifted up 1% to fit an Earth wallpaper with a halo. Change the percentages under **Window** and press the shortcut again after moving Anki to another display.
- **`Shift+O`:** Turn OLED black on or off for the app UI and review cards. The choice is saved. Text stays readable when Anki uses the light theme.
- **`Shift+P`:** Turn Compact cards on or off. Compact folds the first content after the cloze or answer line, such as Extra, behind a button. The choice is saved.

## Settings

Open **Tools → Doom Anki** to configure the add-on:

- **Window.** Choose how Anki opens and how Alt+0 places it. The preview shows the current screen, requested window size, and top-left origin. Custom X/Y offsets only appear when you choose a custom position. Edit and apply the percentage-based Alt+9 wallpaper layout or select it at startup. The tab also controls how deck folders start.
- **Deck and review.** Set the menu bar, toolbar pill, and bottom buttons independently under **Windowed** and **Fullscreen**, or choose **Restore last set**. Edge hover and reviewer counts and answer intervals on hover have separate controls.
- **Shortcuts.** Change the bindings for extra Undo, review controls, fullscreen, window layouts, OLED black, and Compact cards. Clear a field to turn that shortcut off. Tap Alt by itself to toggle the menu bar.
- **Appearance.** Set the app name and window icon, UI and monospace font families, count typography, deck screen count visibility (show, colored blur with click-to-reveal, or **Begin Session** mode with optional hidden counts), and answer confirmation pills under **General**. **Page text and menu bar** applies the UI font to text in Anki’s built-in browser panels, such as the deck list and review cards, and to the menu bar when the Doom Anki theme is on. Card templates can set their own fonts. **Across the UI** also applies the UI font to settings, dialogs, toolbar labels, and standard buttons. Use monospace or regular text with optional leading zeros. **Theme colors** shows deck and reviewer previews for the light and dark palettes and lets you edit the four reviewer rating colors. The reviewer preview uses the deck background as an example. Deck colors include the selected-deck highlight and the New, Learn, and Review counts. The Sync palette sits below the theme swatches, and its preview follows the toolbar pill color. The review card still determines the color around the toolbar.
- **Settings.** Export a JSON backup, import it into the editor, or load the shipped defaults after confirmation. Imported or reset settings take effect when you click **Save Settings**.
- **OLED black.** Enable **Use OLED black for the UI and cards** under **Appearance → Theme colors** to start with black app and card backgrounds.
- **Compact cards.** Under **Deck and review**, let each note type decide (the default), fold the first extra field on all cards, or always show it. Set exceptions for any note type. AnKing cards get an Extra button that matches their other resource buttons. Templates with their own fold buttons are left alone.
- **Personal setup.** Enable **Use Henry’s personal setup** under **Settings** to apply my own configuration in one click on any device. Turn it off to get your previous settings back. Window size and deck folding apply the next time Anki starts.

A fresh installation restores Anki’s saved window geometry and deck folds. Until a bar layout has been saved for a view, windowed views start with all bars visible and fullscreen views start with all bars hidden.

## Roadmap

- Replace layout dropdowns with a visual selector so users can scan layouts and choose one directly.
- Make the menu-bar toggle shortcut configurable, with a solo Alt tap as the default.

## Installation

In Anki Desktop, open **Tools → Add-ons → Get Add-ons** and enter `513671747`. You can also download `Doom_Anki.ankiaddon` from GitHub and use **Install from file**. [AnkiWeb listing](https://ankiweb.net/shared/info/513671747) · [GitHub releases](https://github.com/enriquecguerra/Doom-Anki/releases)

## License

GNU Affero General Public License v3.0. [License text](LICENSE)

The bundled fonts are distributed under the SIL Open Font License 1.1.
[Atkinson Hyperlegible Next license](assets/fonts/atkinson-next/OFL.txt) · [Atkinson Hyperlegible Mono license](assets/fonts/atkinson-mono/OFL.txt)

> This project was created by Enrique C. Guerra with the assistance of agentic AI.
