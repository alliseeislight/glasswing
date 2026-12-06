#!/usr/bin/env bash
# Glass Notepad Launcher
# Opens the notepad in a standalone browser window (no browser chrome)

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Try different browsers for app/kiosk mode
if command -v google-chrome-stable &>/dev/null; then
    exec google-chrome-stable --app="file://$DIR/index.html" --class="GlassNotepad" --name="Glass Notepad" "$@"
elif command -v chromium &>/dev/null; then
    exec chromium --app="file://$DIR/index.html" --class="GlassNotepad" --name="Glass Notepad" "$@"
elif command -v brave-browser &>/dev/null; then
    exec brave-browser --app="file://$DIR/index.html" --class="GlassNotepad" --name="Glass Notepad" "$@"
elif command -v vivaldi &>/dev/null; then
    exec vivaldi --app="file://$DIR/index.html" --class="GlassNotepad" --name="Glass Notepad" "$@"
elif command -v zen-browser &>/dev/null; then
    # Zen Browser (Firefox-based) - use --private-window for isolation
    exec zen-browser --private-window --new-window "file://$DIR/index.html" "$@"
elif command -v firefox &>/dev/null; then
    # Firefox doesn't have true app mode, use kiosk-ish
    exec firefox --new-window "file://$DIR/index.html" "$@"
else
    echo "No supported browser found. Open manually:"
    echo "  file://$DIR/index.html"
    exit 1
fi