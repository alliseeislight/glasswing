#!/usr/bin/env bash
. "$(dirname "$0")/common.sh"
B=/sys/class/power_supply/BAT0
[ -d $B ] || B=$(ls -d /sys/class/power_supply/BAT* | head -1)
info="󰁹  $(cat $B/capacity)%  ·  $(cat $B/status)"
cur=$(env PATH=/usr/bin /usr/bin/powerprofilesctl get)
sel=$(printf '%s\n%s\n%s\n%s\n' "$info" "󰓅  Performance" "󰾅  Balanced" "󰾆  Power saver" | menu "Battery ($cur)") || exit 0
case "$sel" in
  *Performance) env PATH=/usr/bin /usr/bin/powerprofilesctl set performance ;;
  *Balanced) env PATH=/usr/bin /usr/bin/powerprofilesctl set balanced ;;
  *"Power saver") env PATH=/usr/bin /usr/bin/powerprofilesctl set power-saver ;;
esac
