THEME="$HOME/.config/rofi/rounded-pink-dark"
POS='window {location: north east; anchor: north east; y-offset: 58px; x-offset: -12px; width: 360px;}'
NOSEARCH='inputbar {enabled: false;} mainbox {children: [message, listview];}'
menu() { rofi -dmenu -i -p "$1" -theme "$THEME" -theme-str "$POS $NOSEARCH"; }
