#!/usr/bin/env bash
. "$(dirname "$0")/common.sh"
ACCENT="#ff5f57"
GRID="window {width: 360px; border-radius: 28px;} inputbar {enabled: false;} mainbox {children: [message, listview]; padding: 14px;} message {padding: 4px 10px 10px 10px; background-color: transparent; border: 0;} textbox {horizontal-align: 0; background-color: transparent;} listview {columns: 7; lines: 7; fixed-columns: true; spacing: 4px; scrollbar: false; background-color: transparent;} element {padding: 12px 0px; border-radius: 100%; background-color: transparent;} element-text {horizontal-align: 0.5; background-color: transparent; text-color: inherit;} element urgent {text-color: rgba(255,255,255,0.45);} element active {background-color: $ACCENT; text-color: #ffffff;} element selected.normal {background-color: rgba(255,255,255,0.18);} element selected.active {background-color: $ACCENT;}"
off=0
while true; do
  read -r y m <<<"$(date -d "$(date +%Y-%m-01) $off month" '+%Y %m')"
  title=$(date -d "$y-$m-01" '+%B' | tr '[:lower:]' '[:upper:]')
  data=$(/usr/bin/python3 - "$y" "$m" <<'PY'
import calendar, sys, datetime
y, m = int(sys.argv[1]), int(sys.argv[2])
cells = list(calendar.Calendar(firstweekday=6).itermonthdays(y, m))
while len(cells) < 42: cells.append(0)
t = datetime.date.today()
print(7 + cells.index(t.day) if (t.year, t.month) == (y, m) else -1)
for h in "SMTWTFS": print(h)
for d in cells: print(d if d else "\u2007")
PY
)
  act=$(head -n1 <<<"$data")
  args=(); [ "$act" -ge 0 ] && args+=(-a "$act")
  tail -n +2 <<<"$data" | rofi -dmenu -no-custom -p "" -u 0-6 "${args[@]}" \
    -markup-rows -mesg "<span foreground='$ACCENT' weight='bold' size='large'>$title</span>  <span foreground='#aaaaaa'>$y</span>" \
    -kb-custom-1 "Alt+Left" -kb-custom-2 "Alt+Right" -kb-custom-3 "Alt+Home" \
    -theme "$THEME" -theme-str "$POS $GRID" >/dev/null
  case $? in 10) off=$((off-1)) ;; 11) off=$((off+1)) ;; 12) off=0 ;; *) exit 0 ;; esac
done
