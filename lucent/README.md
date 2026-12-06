# Lucent

A frosted-glass command palette for Wayland — Spotlight for your shell and desktop.

Lucent opens as a compact glass search bar with a time-aware greeting (`Morning, sir. What are we searching for today?`, `Afternoon, sir. …`, or `Evening, sir. …`) as its placeholder. Typing expands it into a short results list; clearing the query collapses it back to the bar. Search covers **apps, executables, files, shell history, clipboard, snippets, calculations, and system actions**. If it isn't on your system, Lucent offers to search the web in your default browser.

## Install

```sh
cd ~/Projects/lucent
cargo build --release
install -Dm755 target/release/lucent ~/.local/bin/lucent
```

Or just run `./target/release/lucent` while developing.

### Hyprland

If your setup uses `hyprland.lua` (Hyprland 0.57+), add the snippets from [`hyprland/lucent.lua`](hyprland/lucent.lua) to `components/binds.lua`, `components/glass.lua`, and `components/autostart.lua`. `install.sh` does this automatically.

Otherwise, for the classic `hyprland.conf`:

```sh
cat hyprland/lucent.conf >> ~/.config/hypr/hyprland.conf
hyprctl reload
```

The important lines are:

```conf
layerrule = blur, lucent
bind = SUPER, SPACE, exec, lucent
exec-once = lucent
```

`blur` gives the panel real frosted glass (the compositor blurs what's behind the layer surface); `ignorealpha` keeps the transparent margin outside the rounded panel unblurred. Lucent's namespace is `lucent`.

## Use

| Key | Action |
| --- | --- |
| `Super Space` | toggle Lucent |
| type | search everything |
| `↑` `↓` / `Ctrl K` `Ctrl J` | move selection |
| `Enter` | run selected result |
| `Alt Enter` | alternate action (reveal file, copy command, xclip…) |
| `Tab` | apply the selected result's prefix to refine |
| `Esc` | hide |
| `Ctrl C` / `Ctrl Q` | quit Lucent |

### Search prefixes

Prefixes narrow the search when you already know what you want:

| Prefix | Source | Example |
| --- | --- | --- |
| `/` | files & directories | `/wallpaper` |
| `>` | commands on `PATH` | `>foot` |
| `@` | applications | `@firefox` |
| `~` | shell history | `~cargo` |
| `?` | web search | `?rust wayland layer shell` |
| `=` | calculator | `=sqrt(2)*10` |
| `#` | snippets | `#mail` |
| `$` | clipboard history | `$lucent` |
| `!` | system actions | `!lock` |

Without a prefix, all sources are searched together and results are ranked by fuzzy score. Dangerous actions (reboot etc.) only appear under `!`.

The web fallback is always the last result; when there are no local matches it's the first thing `Enter` runs.

## Configuration

`~/.config/lucent/config.toml` is created with defaults on first run. `lucent init` rewrites it from the bundled template. See [`config/default.toml`](config/default.toml) for every option, including:

- `search.roots` — where file search walks (default `~`)
- `search.exclude_dirs`, `max_depth`, `max_files` — keep searches fast
- `appearance.accent`, `opacity`, `corner_radius`, `width`, `top_offset_ratio`
- `general.terminal` — override terminal detection (`foot -- sh -c {}` style)
- `web.engine_url` — any search engine with a `{q}` placeholder
- `[snippets]` — named text fragments to copy
- `[[actions]]` — custom system actions

Clipboard history is stored in `~/.local/share/lucent/clipboard.json` and only records copies made while Lucent is running.

## Architecture

```
src/
  main.rs       CLI + app lifecycle
  ipc.rs        single-instance Unix socket (toggle/show/hide/quit)
  ui.rs         GTK4 layer-shell window, result list, styling
  search.rs     query parsing, providers, ranking
  desktop.rs    .desktop parsing
  history.rs    zsh/bash/fish history parsing
  fuzzy.rs      subsequence scoring + Pango highlighting
  calculator.rs safe expression evaluator
  clipboard.rs  clipboard history
  results.rs    result metadata + action dispatch
  config.rs     TOML config
```

Search is live: apps/commands are read from disk, history is re-read every time the palette opens, and the file list is walked in a background thread and refreshed every 45 seconds. There is no persistent index and no daemon beyond the single UI process.

## License

MIT
