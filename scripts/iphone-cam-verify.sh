#!/usr/bin/env bash
# iPhone X (d22) Post-Boot Camera, Torch, Audio, Charging & AVD Verification Suite
set -u
echo "=================================================="
echo "  iPhone X (d22) Hardware Verification Suite"
echo "=================================================="
echo "Kernel: $(uname -srm)"
echo "Model : $(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo unknown)"
echo ""

echo "--- 1. Kernel ISP / Camera Probe ---"
dmesg 2>/dev/null | grep -iE 't8015-isp|isp@20f000000|camera|white:flash|dart-isp' | tail -n 25 || echo "(run with sudo for dmesg)"
echo ""

echo "--- 2. V4L2 Camera Devices ---"
for d in /sys/class/video4linux/video*; do
  [ -e "$d" ] || continue
  echo "  /dev/$(basename "$d"): $(cat "$d/name" 2>/dev/null)"
done
if command -v v4l2-ctl >/dev/null 2>&1; then
  v4l2-ctl --list-devices 2>/dev/null || true
fi
echo ""

echo "--- 3. Quad-LED Flash / Torch ---"
if [ -e /sys/class/leds/white:flash/brightness ]; then
  echo "  FOUND /sys/class/leds/white:flash (max=$(cat /sys/class/leds/white:flash/max_brightness 2>/dev/null))"
else
  echo "  NOT FOUND: /sys/class/leds/white:flash"
fi
echo ""

echo "--- 4. Camera Frame Capture Test (1 frame per ISP camera) ---"
mkdir -p ~/Pictures/iPhoneX-Cam/verify
for d in /sys/class/video4linux/video*; do
  [ -e "$d" ] || continue
  name="$(cat "$d/name" 2>/dev/null)"
  low="$(echo "$name" | tr 'A-Z' 'a-z')"
  echo "$low" | grep -qE 'rear|tele|front|isp' || continue
  dev="/dev/$(basename "$d")"
  safe="$(echo "$low" | tr -cs 'a-z0-9' '_')"
  out="$HOME/Pictures/iPhoneX-Cam/verify/test_${safe}.jpg"
  echo -n "  Capturing $dev ($name) -> $out ... "
  if timeout 15 ffmpeg -y -loglevel error -f v4l2 -i "$dev" -frames:v 1 "$out" 2>/dev/null && [ -s "$out" ]; then
    echo "OK ($(stat -c%s "$out") bytes)"
  else
    echo "FAILED"
  fi
done
echo ""

echo "--- 5. Stereo Audio & Mic Check ---"
aplay -l 2>/dev/null | grep '^card' || echo "  no playback cards"
arecord -l 2>/dev/null | grep '^card' || echo "  no capture cards"
echo ""

echo "--- 6. Battery & Charging Evidence (macsmc-battery) ---"
for ps in /sys/class/power_supply/*; do
  [ -e "$ps/type" ] || continue
  if [ "$(cat "$ps/type")" = "Battery" ]; then
    echo "  Supply  : $(basename "$ps")"
    echo "  Status  : $(cat "$ps/status" 2>/dev/null)"
    echo "  Capacity: $(cat "$ps/capacity" 2>/dev/null)%"
    echo "  Voltage : $(cat "$ps/voltage_now" 2>/dev/null) uV"
    echo "  Current : $(cat "$ps/current_now" 2>/dev/null) uA"
  fi
done
echo ""

echo "--- 7. Hardware HEVC Decode (apple-avd) ---"
if command -v vainfo >/dev/null 2>&1; then
  vainfo 2>&1 | grep -iE 'driver|hevc|apple|avd' | head -n 10 || true
else
  ls -la /dev/dri/ 2>/dev/null || true
fi
echo "=================================================="
