#!/usr/bin/env bash
if pgrep -f volume_popout.py >/dev/null; then pkill -f volume_popout.py; exit 0; fi
LIB=$(ls /usr/lib/libgtk4-layer-shell.so* 2>/dev/null | head -1)
exec env LD_PRELOAD="$LIB" /usr/bin/python3 "$(dirname "$0")/volume_popout.py"
