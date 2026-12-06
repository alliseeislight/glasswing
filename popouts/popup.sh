#!/usr/bin/env bash
# usage: popup.sh daemon
#        popup.sh wifi|bluetooth|battery|calendar|volume|clipboard|settings|media|notes   (toggle a popup)
#        popup.sh legacy "Page title"   (open a page of the classic settings window)
#        popup.sh osd volume up|down|mute      popup.sh osd brightness up|down
dir="$(dirname "$(readlink -f "$0")")"
APP=local.glass.daemon

start_daemon() {
  pgrep -f "glassd.py" >/dev/null && return 0
  LIB=$(ls /usr/lib/libgtk4-layer-shell.so* 2>/dev/null | head -1)
  env LD_PRELOAD="$LIB" setsid -f /usr/bin/python3 "$dir/glassd.py" >/tmp/glassd.log 2>&1 </dev/null
}

RUST_BIN="$HOME/.local/bin/glasswing-pop"
RUST_APP=local.glass.pop

start_rust() {
  pgrep -x glasswing-pop >/dev/null && return 0
  [ -x "$RUST_BIN" ] || return 1
  LIB=$(ls /usr/lib/libgtk4-layer-shell.so* 2>/dev/null | head -1)
  env LD_PRELOAD="$LIB" setsid -f "$RUST_BIN" >/tmp/glasswing-pop.log 2>&1 </dev/null
}

if [ "$1" = daemon ]; then start_daemon; start_rust; exit 0; fi

# popouts ported to Rust are served by glasswing-pop; everything else by the Python daemon
OTHER=$RUST_APP
case "$1" in
  volume|battery|osd|wifi|bluetooth|clipboard|calendar|notes|launcher)
    if [ -x "$RUST_BIN" ]; then
      APP=$RUST_APP; OTHER=local.glass.daemon
      start_daemon() { start_rust; }
    fi ;;
  settings|legacy)
    APP=local.glass.daemon; OTHER=$RUST_APP
    start_daemon() {
      pgrep -f "glassd.py" >/dev/null && return 0
      LIB=$(ls /usr/lib/libgtk4-layer-shell.so* 2>/dev/null | head -1)
      env LD_PRELOAD="$LIB" setsid -f /usr/bin/python3 "$dir/glassd.py" >/tmp/glassd.log 2>&1 </dev/null
    }
    ;;
esac

if [ "$1" = osd ]; then
  action=osd; arg="$2 $3"
elif [ "$1" = legacy ]; then
  # open a page of the classic Python settings window: popup.sh legacy "Page title"
  action=settingspage; arg="$2"
else
  x=$(hyprctl cursorpos 2>/dev/null | cut -d, -f1 | tr -d ' ')
  case "$x" in ''|*[!0-9-]*) x=1500 ;; esac
  action=toggle; arg="$1 $x"
fi

# only one popout open at a time, even across the two daemons
[ "$action" = toggle ] && gapplication action "$OTHER" hideall >/dev/null 2>&1

send() { gapplication action "$APP" "$action" "'$arg'" >/dev/null 2>&1; }

send && exit 0
start_daemon
for i in $(seq 1 24); do sleep 0.25; send && exit 0; done
exit 1
