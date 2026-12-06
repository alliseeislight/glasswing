#!/usr/bin/env bash
. "$(dirname "$0")/common.sh"
[ "$(nmcli radio wifi)" = enabled ] && tog="󰖪  Turn Wi-Fi off" || tog="󰖩  Turn Wi-Fi on"
nets=$(nmcli -t -f SIGNAL,SECURITY,SSID dev wifi list | awk -F: '$3!=""{printf "%s%%  %s  %s\n",$1,($2==""?"open":"secured"),$3}' | sort -nr | awk '!s[$0]++')
sel=$(printf '%s\n%s\n' "$tog" "$nets" | menu "Wi-Fi") || exit 0
case "$sel" in
  *"Turn Wi-Fi off") nmcli radio wifi off ;;
  *"Turn Wi-Fi on") nmcli radio wifi on ;;
  *) ssid=$(echo "$sel" | sed -E 's/^[0-9]+%  (open|secured)  //')
     nmcli dev wifi connect "$ssid" 2>/dev/null || {
       pw=$(rofi -dmenu -password -p "Password" -theme "$THEME" -theme-str "$POS") && nmcli dev wifi connect "$ssid" password "$pw"; } ;;
esac
