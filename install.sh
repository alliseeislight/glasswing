#!/usr/bin/env bash
# Install Glasswing: the Rust dock, popouts, widgets and Lucent, the Python
# popout panels, Glass Files, the launchers and the glass themes.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="$HOME/.local/bin"
SHARE="$HOME/.local/share/glasswing"
CONFIG="$HOME/.config"
GLASS="$CONFIG/glass"

NO_DEPS=0
NO_BUILD=0
for arg in "$@"; do
  case "$arg" in
    --no-deps) NO_DEPS=1 ;;
    --no-build) NO_BUILD=1 ;;
    -h|--help)
      cat <<'EOF'
usage: ./install.sh [--no-deps] [--no-build]

  --no-deps   do not install Arch packages
  --no-build  reuse existing target/release binaries
EOF
      exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

say() { printf '\033[1;36m==>\033[0m %s\n' "$*"; }

install_file() {
  local src="$1" dst="$2"
  mkdir -p "$(dirname "$dst")"
  cp -f -- "$src" "$dst.new"
  chmod 755 -- "$dst.new"
  mv -f -- "$dst.new" "$dst"
}

# --- 1. Dependencies -------------------------------------------------------
if [ "$NO_DEPS" = 0 ]; then
  if command -v pacman >/dev/null 2>&1; then
    deps=(gtk4 gtk4-layer-shell rust python-gobject waybar swaync hyprland)
    missing=()
    for pkg in "${deps[@]}"; do
      pacman -Q "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
    done
    if [ "${#missing[@]}" -gt 0 ]; then
      say "Installing packages: ${missing[*]}"
      sudo pacman -S --needed --noconfirm "${missing[@]}"
    else
      say "All runtime packages are present"
    fi
  else
    say "pacman not found; install gtk4, gtk4-layer-shell, rust, python-gobject, waybar, swaync and hyprland yourself"
  fi
fi

# --- 2. Build the Rust components -----------------------------------------
if [ "$NO_BUILD" = 0 ]; then
  command -v cargo >/dev/null 2>&1 || { echo "cargo not found (rust package)" >&2; exit 1; }
  say "Building the dock, popouts and widgets"
  (cd "$ROOT" && cargo build --release)
  say "Building Lucent"
  (cd "$ROOT/lucent" && cargo build --release)
fi

# --- 3. Binaries -----------------------------------------------------------
say "Installing binaries to $BIN"
mkdir -p "$BIN"
for bin in glasswing-dock glasswing-pop glass-widgets; do
  if [ -x "$ROOT/target/release/$bin" ]; then
    install_file "$ROOT/target/release/$bin" "$BIN/$bin"
  else
    echo "warning: $ROOT/target/release/$bin is missing (build first)" >&2
  fi
done
if [ -x "$ROOT/lucent/target/release/lucent" ]; then
  install_file "$ROOT/lucent/target/release/lucent" "$BIN/lucent"
fi

# --- 4. Launchers ----------------------------------------------------------
say "Installing launchers"
for src in "$ROOT"/bin/*; do
  install_file "$src" "$BIN/$(basename "$src")"
done

# --- 5. Popout panels ------------------------------------------------------
say "Installing popout panels"
mkdir -p "$CONFIG/hypr/scripts/popouts"
for src in "$ROOT"/popouts/*; do
  install_file "$src" "$CONFIG/hypr/scripts/popouts/$(basename "$src")"
done

# --- 6. Glass Files + desktop integration ----------------------------------
say "Installing Glass Files"
mkdir -p "$SHARE" "$HOME/.local/share/applications" \
  "$HOME/.local/share/dbus-1/services" \
  "$HOME/.local/share/icons/hicolor/scalable/apps"
rm -rf "$SHARE/glass-files"
cp -a "$ROOT/glass-files" "$SHARE/glass-files"
chmod 755 "$SHARE/glass-files/run.py"

say "Installing Glass Notepad"
rm -rf "$SHARE/notepad"
cp -a "$ROOT/notepad" "$SHARE/notepad"
chmod 755 "$SHARE/notepad/glass_notepad.py" "$SHARE/notepad/web/launch.sh"

sed "s|@HOME@|$HOME|g" "$ROOT/glass-files/data/glass-files.desktop" \
  > "$HOME/.local/share/applications/glass-files.desktop"
for service in local.glass.files.service org.freedesktop.FileManager1.service; do
  sed "s|@HOME@|$HOME|g" "$ROOT/glass-files/data/$service" \
    > "$HOME/.local/share/dbus-1/services/$service"
done
install -m 644 "$ROOT/glass-files/data/local.glass.files.svg" \
  "$HOME/.local/share/icons/hicolor/scalable/apps/local.glass.files.svg"

# --- 7. Settings + themes --------------------------------------------------
say "Seeding settings and themes"
mkdir -p "$GLASS/themes"
for theme in dark light clear; do
  cp -f "$ROOT/config/glass/themes/$theme.css" "$GLASS/themes/$theme.css"
done
for file in shell.json settings.json accent.conf hypr-user.lua liquid-glass.css; do
  [ -e "$GLASS/$file" ] || cp -f "$ROOT/config/glass/$file" "$GLASS/$file"
done

# --- 8. Activate -----------------------------------------------------------
if [ -x "$BIN/glass-theme" ]; then
  say "Applying the dark glass theme"
  "$BIN/glass-theme" dark || true
fi

if command -v hyprctl >/dev/null 2>&1; then
  say "Reloading Hyprland"
  hyprctl reload >/dev/null 2>&1 || true
fi

cat <<EOF

Glasswing installed.

  Super + D      launcher (glasswing-pop)
  Super + Space  Lucent command palette
  Super + E      Glass Files
  Super + I      settings popout
  Super + W      next wallpaper

Configs live in ~/.config/glass, ~/.config/hypr and ~/.config/waybar.
Install the matching configs from https://github.com/alliseeislight/dotfiles
if you have not already.
EOF
