#!/usr/bin/env bash
. "$(dirname "$0")/common.sh"
export LC_ALL=C
while true; do
  v=$(wpctl get-volume @DEFAULT_AUDIO_SINK@)
  pct=$(awk '{printf "%d", $2*100}' <<<"$v")
  filled=$(( (pct + 5) / 10 )); [ "$filled" -gt 10 ] && filled=10
  bar=""; for ((i=0;i<10;i++)); do if ((i<filled)); then bar+="█"; else bar+="░"; fi; done
  if grep -q MUTED <<<"$v"; then hdr="󰝟  Muted  $bar  $pct%"; mu="󰕾  Unmute"; else hdr="󰕾  $bar  $pct%"; mu="󰝟  Mute"; fi
  if wpctl get-volume @DEFAULT_AUDIO_SOURCE@ | grep -q MUTED; then mic="󰍬  Unmute mic"; else mic="󰍭  Mute mic"; fi
  cur=$(pactl get-default-sink)
  declare -A MAP=(); devs=""
  while IFS=$'\t' read -r name desc; do
    [ -z "$name" ] && continue
    if [ "$name" = "$cur" ]; then label="󰄬  $desc"; else label="󰓃  $desc"; fi
    MAP["$label"]=$name
    devs+="$label"$'\n'
  done < <(pactl list sinks | awk '/^[ \t]*Name: /{sub(/^[ \t]*Name: /,""); n=$0} /^[ \t]*Description: /{sub(/^[ \t]*Description: /,""); print n "\t" $0}')
  sel=$(printf '%s\n%s\n%s\n%s\n%s\n%s' "$hdr" "$mu" "$mic" "$devs" | sed '/^$/d' | menu "Volume") || exit 0
  case "$sel" in
    *mic) wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle ;;
    *Mute|*Unmute) wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle ;;
    *) n=${MAP[$sel]}
       if [ -n "$n" ]; then
         pactl set-default-sink "$n"
         pactl list short sink-inputs | awk '{print $1}' | while read -r id; do pactl move-sink-input "$id" "$n"; done
       fi ;;
  esac
done
