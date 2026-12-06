#!/usr/bin/env bash
. "$(dirname "$0")/common.sh"
if bluetoothctl show | grep -q 'Powered: yes'; then tog="󰂲  Turn Bluetooth off"; else tog="󰂯  Turn Bluetooth on"; fi
declare -A MAC
list=""
while read -r _ mac name; do
  [ -z "$name" ] && continue
  [[ "$name" =~ ^([0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2}$ ]] && continue
  if bluetoothctl info "$mac" | grep -q 'Connected: yes'; then label="󰂱  $name  ·  connected"; else label="󰂯  $name"; fi
  MAC["$label"]=$mac
  list+="$label"$'\n'
done < <(bluetoothctl devices Paired 2>/dev/null || bluetoothctl devices)
sel=$(printf '%s\n%s' "$tog" "$list" | sed '/^$/d' | menu "Bluetooth") || exit 0
case "$sel" in
  *"Turn Bluetooth off") bluetoothctl power off ;;
  *"Turn Bluetooth on") bluetoothctl power on ;;
  *) mac=${MAC[$sel]}
     [ -n "$mac" ] || exit 0
     if bluetoothctl info "$mac" | grep -q 'Connected: yes'; then bluetoothctl disconnect "$mac"; else bluetoothctl connect "$mac"; fi ;;
esac
