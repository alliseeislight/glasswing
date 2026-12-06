<p align="center">
  <img src="media/screenshots/hero.jpg" alt="Glasswing — a glass shell for Hyprland" width="100%">
</p>

<p align="center">
  <a href="https://archlinux.org"><img alt="Arch Linux" src="https://img.shields.io/badge/OS-Arch%20Linux-1793d1?logo=archlinux&logoColor=white"></a>
  <a href="https://hypr.land"><img alt="Hyprland" src="https://img.shields.io/badge/compositor-Hyprland-58e1ff"></a>
  <img alt="Rust" src="https://img.shields.io/badge/Rust-GTK4%20%2B%20layer--shell-dea584?logo=rust">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-9ece6a">
</p>

<p align="center">
  <b>Glasswing</b> — a complete glass shell for Arch Linux on Hyprland.<br>
  Dock, launcher, popouts, desktop widgets, command palette, file manager and themes,<br>
  built with Rust, GTK4 and layer-shell.
</p>

---

## What it is

Glasswing is the program side of a translucent, macOS-flavoured Hyprland desktop.
It is not a dotfiles dump: the dock, popouts, widgets and Lucent are native Rust
(GTK4 + `gtk4-layer-shell`), the settings logic is Python/GTK, and Glass Files is
a full GTK4 file manager. Install it, point it at the matching
[dotfiles](https://github.com/alliseeislight/dotfiles), and you have a working
glass shell.

The name comes from the glasswing butterfly — transparent wings, a quiet
outline, and just enough colour to catch the light.

## Features

- **Glass dock** — pinned and running apps, wallpaper-tinted glass, position (bottom/left/right), icon size, auto-hide and exclusive zone, all live from Settings
- **Launcher** — centred application grid with search, categories and most-used ordering; right-click to inspect or uninstall an app
- **Popouts** — Wi-Fi, Bluetooth, volume, battery, calendar, clipboard, notes, media and settings panels, plus the volume/brightness OSD
- **Desktop widgets** — calendar, weather and photo card layered on the wallpaper
- **Lucent** — a frosted-glass command palette for apps, files, shell history, clipboard, snippets, calculations and system actions
- **Glass Files** — single-instance GTK4 file manager with tabs, split view, Quick Look, batch rename, archive tools, trash and undo
- **Settings** — macOS-style glass settings with live System stats, Dock, Keybinds, Startup and shell on/off switches
- **Three glass themes** — `dark`, `light` and `clear`, shared by the dock, widgets, popouts and Lucent
- **macOS-style SDDM greeter** — the QML login theme is included in `sddm-macos-lock/`
- **Notes and OSD** — keyboard-driven notepad and on-screen volume/brightness overlays

## Screenshots

| Desktop | Glass Files | Popouts |
| --- | --- | --- |
| ![Desktop](media/screenshots/shot-1.jpg) | ![Glass Files](media/screenshots/shot-2.jpg) | ![Popouts](media/screenshots/shot-3.jpg) |

*Artwork: `media/poster.jpg`. A compressed demo is available on the releases page.*

## Dependencies

Required:

```sh
sudo pacman -S gtk4 gtk4-layer-shell rust python-gobject \
  waybar swaync hyprland
```

Also useful, depending on which pieces you enable:

```sh
sudo pacman -S kitty fish grim slurp wl-clipboard libnotify \
  networkmanager bluez upower pipewire wireplumber
```

Optional integration: `hyprlock`, `hypridle`, `cliphist`, `wl-screenrec`,
`wallust`, `waypaper`, `mpvpaper`, `wlogout`.

Glasswing targets **Arch Linux** and a **Hyprland** build with Lua config
support. The installer handles the required packages unless you pass
`--no-deps`.

## Install

```sh
git clone https://github.com/alliseeislight/glasswing.git
cd glasswing
./install.sh
```

The installer:

1. installs missing Arch packages (`--no-deps` to skip),
2. builds the workspace (`glasswing-dock`, `glasswing-pop`, `glass-widgets`) and Lucent with `cargo build --release` (`--no-build` to reuse existing binaries),
3. installs the binaries to `~/.local/bin` by copying to `.new` and renaming, so running processes are replaced atomically,
4. copies the launcher scripts and the Python popout panels into place,
5. installs Glass Files to `~/.local/share/glasswing/glass-files`, with desktop entry, icon and D-Bus services,
6. seeds `~/.config/glass` defaults and the theme stylesheets without overwriting your settings,
7. applies the `dark` theme with `glass-theme dark`.

Then install the matching configs from
[**dotfiles**](https://github.com/alliseeislight/dotfiles) and log out and back
in:

```sh
git clone https://github.com/alliseeislight/dotfiles.git ~/dotfiles
cd ~/dotfiles && ./install.sh
```

## Themes

```sh
glass-theme dark    # smoky dark glass
glass-theme light   # bright frosted glass
glass-theme clear   # maximum transparency
```

`glass-theme` copies the chosen stylesheet to
`~/.config/glass/liquid-glass.css`, records the name in `~/.config/glass/theme`,
and restarts the dock, widgets, popouts and Lucent so the change is immediate.
The same command is available from **Settings → Look & feel**.

## Repository layout

```text
glasswing/
├── Cargo.toml              workspace: core, dock, pop, widgets
├── crates/
│   ├── core/               glasswing-core: config, accent, Hyprland IPC
│   ├── dock/               glasswing-dock
│   ├── pop/                glasswing-pop: popouts, launcher, settings, notes
│   └── widgets/            glass-widgets: calendar, weather, photo card
├── lucent/                 standalone GTK4 command palette
├── notepad/                Glass Notepad (PyQt6 + browser widget)
├── popouts/                Python/GTK popout panels and settings logic
├── glass-files/            Glass Files file manager
├── sddm-macos-lock/        macOS-style SDDM greeter theme
├── bin/                    launchers: glass-theme, glass-files, lock, idle, screenshots
├── config/glass/           default settings and dark/light/clear themes
├── media/                  screenshots and poster
├── install.sh
└── LICENSE
```

Lucent is kept out of the Cargo workspace: it tracks a newer GTK4 binding than
the shell crates, so it builds with its own lockfile (`cd lucent && cargo build
--release`).

## Development

```sh
cargo build --release                     # dock, popouts, widgets
cargo test  --release                     # parser, notes and launcher tests
cd lucent && cargo build --release         # Lucent
```

Glasswing reads `~/.config/glass/shell.json` live, so the dock follows edits
without a restart. The settings app writes
`~/.config/glass/hypr-user.lua`, loaded after the main Hyprland config — the
right place for per-machine overrides.

## Notes

- The installer never runs `sudo` for user files; `sudo` is only used for the
  package step.
- Runtime state (`runtime.json`, `files.json`, notes, logs, caches), backups and
  compiled binaries are deliberately not committed.
- The SDDM theme in `sddm-macos-lock/` is installed by copying it to your SDDM
  themes directory; it is not applied automatically.
- Wallpapers and the compressed demo video are excluded from the repository.

## License

[MIT](LICENSE) © alliseeislight
