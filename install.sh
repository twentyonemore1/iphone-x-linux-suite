#!/usr/bin/env bash
# Installer for iPhone X Linux OLED App Suite (Arch Linux ARM64 / Omarchy A)
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${HOME}/.local/share/iphone-lab"
BIN_DIR="${HOME}/.local/bin"
ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
DESK_DIR="${HOME}/.local/share/applications"

echo "[1/3] Installing Arch Linux dependencies (requires sudo)..."
sudo pacman -S --needed --noconfirm python-pyqt6 python-numpy ffmpeg v4l-utils libva-utils nmap tcpdump iw

echo "[2/3] Installing scoped hardware helpers..."
sudo tee /usr/local/bin/iphone-hw-write >/dev/null << 'EOF'
#!/usr/bin/env bash
set -euo pipefail
kind="${1:-}"
val="${2:-}"
case "$kind" in
  torch)
    [[ "$val" =~ ^[0-9]+$ ]] && (( val >= 0 && val <= 255 ))
    [ -w /sys/class/leds/white:flash/brightness ] && printf '%s' "$val" > /sys/class/leds/white:flash/brightness
    ;;
  backlight)
    [[ "$val" =~ ^[0-9]+$ ]] && (( val >= 139 && val <= 2047 ))
    bl=$(ls -d /sys/class/backlight/* 2>/dev/null | head -n1)
    [ -n "$bl" ] && printf '%s' "$val" > "$bl/brightness"
    ;;
  *) exit 1 ;;
esac
EOF
sudo chmod 0755 /usr/local/bin/iphone-hw-write

sudo tee /usr/local/bin/iphone-keep-awake >/dev/null << 'EOF'
#!/usr/bin/env bash
set -euo pipefail
act="${1:-status}"
is_on() { ! systemctl is-active --quiet omarchy-powerd 2>/dev/null; }
case "$act" in
  status) is_on && echo "ON" || echo "OFF" ;;
  on)     systemctl stop omarchy-powerd 2>/dev/null || true; echo "KEEP AWAKE: ON" ;;
  off)    systemctl start omarchy-powerd 2>/dev/null || true; echo "KEEP AWAKE: OFF" ;;
  toggle) if is_on; then systemctl start omarchy-powerd 2>/dev/null || true; echo "KEEP AWAKE: OFF"; else systemctl stop omarchy-powerd 2>/dev/null || true; echo "KEEP AWAKE: ON"; fi ;;
esac
EOF
sudo chmod 0755 /usr/local/bin/iphone-keep-awake
sudo install -m 0755 "${REPO_DIR}/scripts/iphone-cam-verify.sh" /usr/local/bin/iphone-cam-verify

echo "[3/3] Installing OLED apps & desktop launchers..."
mkdir -p "$APP_DIR" "$BIN_DIR" "$ICON_DIR" "$DESK_DIR"
install -m 0755 "${REPO_DIR}"/apps/*.py "$APP_DIR/"

make_launcher() {
  local id="$1" title="$2" py="$3" color="$4" glyph="$5"
  [ -f "$APP_DIR/$py" ] || return 0
  printf '#!/usr/bin/env bash\nexec python3 "%s/%s" "$@"\n' "$APP_DIR" "$py" > "$BIN_DIR/$id"
  chmod 0755 "$BIN_DIR/$id"
  cat << SVG > "$ICON_DIR/$id.svg"
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <rect width="128" height="128" rx="28" fill="#070b14"/>
  <rect x="6" y="6" width="116" height="116" rx="24" fill="none" stroke="$color" stroke-width="5"/>
  <text x="64" y="82" text-anchor="middle" font-family="sans-serif" font-size="54" font-weight="bold" fill="$color">$glyph</text>
</svg>
SVG
  cat << DESK > "$DESK_DIR/$id.desktop"
[Desktop Entry]
Type=Application
Name=$title
Exec=$BIN_DIR/$id
Icon=$ICON_DIR/$id.svg
Terminal=false
Categories=Utility;
DESK
}

make_launcher "iphone-camera-pro" "iPhone Camera Pro"  "iphone_camera_pro.py" "#38bdf8" "◎"
make_launcher "iphone-sonic-lab"  "iPhone Sonic Lab"   "iphone_sonic_lab.py"  "#22d3ee" "♫"
make_launcher "iphone-hw-deck"    "iPhone HW Deck"     "iphone_hw_deck.py"    "#fbbf24" "⚡"
make_launcher "iphone-netops"     "iPhone NetOps"      "iphone_netops.py"     "#34d399" "⌘"
make_launcher "iphone-arcade"     "iPhone Tilt Arcade" "iphone_arcade.py"     "#f472b6" "★"
make_launcher "iphone-linux-lab"  "iPhone Linux Lab"   "iphone_lab_qt.py"     "#a78bfa" "◈"
make_launcher "iphone-wardriver"  "RF Wardriver"       "iphone_wardriver.py"  "#22c55e" "◉"

echo "Done! Launch any app from your Wayland/Omarchy app launcher."