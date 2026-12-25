# iPhone X Linux OLED Suite

A touch-first native **PyQt6 OLED application suite** and hardware verification toolkit built for **Apple iPhone X (`d22`/`d221`, Apple A11 Bionic / T8015)** running **Arch Linux ARM64 (Omarchy A / OrchardLinux)**.

Designed specifically for the iPhone X's 3x Retina Wayland scaling (`375x812` logical points on `1125x2436` OLED) and real on-device Linux kernel drivers (H10ISP cameras, Quad-LED True Tone flash, stereo speakers + 4ch internal microphones, Apple AOP 6-axis IMU/barometer/compass, SMC battery & thermal telemetry, and Mesa OpenGL ES 3.2 / Apple AVD).

## Included Apps

| App | File | Highlights |
| --- | --- | --- |
| **iPhone Camera Pro** | `apps/iphone_camera_pro.py` | Live 30 FPS V4L2 NV12 viewfinder for Apple H10ISP (Rear 1x Wide, 2x Telephoto, Front), AF/MF focus slider, Quad-LED Torch brightness slider (`/sys/class/leds/white:flash`), live AOP accelerometer horizon level, rule-of-thirds grid, JPEG capture & 1080p MP4 video+mic recording |
| **iPhone Sonic Lab** | `apps/iphone_sonic_lab.py` | Live 48 kHz internal-mic 28-band FFT spectrum analyzer, oscilloscope & musical tuner; playable 12-key OLED synth + 4-pad DnB drum kit + L/R speaker separation test; built-in internet bass radio deck (`ffmpeg \| pw-play --raw`) |
| **iPhone HW Deck** | `apps/iphone_hw_deck.py` | Quad-LED flashlight dimmer with Strobe & SOS modes, OLED backlight presets (`apple_dsi_bl`), 1-tap Keep-Awake toggle, live `macsmc-battery` voltage/current/wattage sparkline + charging logger, all 7 Apple SMC thermal zones, and kernel subsystem health |
| **iPhone NetOps** | `apps/iphone_netops.py` | Wi-Fi LAN sweep + top-50 TCP service scanner (`nmap`), live protocol flow chart (`TLS`/`TCP`/`UDP`/`DNS`/`ICMP`) + 15s PCAP capture, and A11 6-core SHA-256 / Apple ANS NVMe / Apple AVD HEVC decode benchmarks |
| **iPhone Tilt Arcade** | `apps/iphone_arcade.py` | 60 FPS accelerometer-driven Neon Tilt Labyrinth, Cyber Breakout (tilt or touch), and 150-orb Gravity Particle Synth with synthesized stereo SFX |
| **iPhone Linux Lab** | `apps/iphone_lab_qt.py` | Real-time tilt-reactive 3D neon hypercube, Apple A11 6-core clocks/thermals/OpenGL telemetry, barometer, compass, NVMe stats, gravity orbs, and Conway's Game of Life |
| **RF Wardriver** | `apps/iphone_wardriver.py` | 2.4/5 GHz Wi-Fi spectrum & AP scanner with OUI lookup + CSV export, animated BLE radar, LAN sweep, and packet sniffer |

## Hardware Verification Script

`scripts/iphone-cam-verify.sh` probes H10ISP cameras, V4L2 formats, `/sys/class/leds/white:flash`, stereo ALSA playback/capture, `macsmc-battery`, and `vainfo` (Apple AVD HEVC) in one shot.

## Upstream Kernel & Orchard Contributions

Built and verified alongside these upstream iPhone X (`d22` / `d221`) bring-up PRs:
- **Stereo Speakers & 4ch Microphones:** [OrchardLinux/linux#622](https://github.com/OrchardLinux/linux/pull/622) & [OrchardLinux/orchard#1053](https://github.com/OrchardLinux/orchard/pull/1053)
- **H10ISP Cameras & Quad-LED Torch:** [OrchardLinux/linux#635](https://github.com/OrchardLinux/linux/pull/635) & [OrchardLinux/orchard#1057](https://github.com/OrchardLinux/orchard/pull/1057)

## Quick Install (on iPhone X running Omarchy A / Arch Linux ARM)

```bash
git clone https://github.com/twentyonemore1/iphone-x-linux-suite.git
cd iphone-x-linux-suite
./install.sh
```

## License

MIT