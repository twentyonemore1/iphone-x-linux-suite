#!/usr/bin/env python3
"""
iPhone Hardware & Power Deck — OLED Control Center, Torch, Power/Thermal Lab & Keep-Awake
Built for Apple iPhone X (T8015) running Arch Linux ARM64 (Omarchy A).
"""
import glob
import os
import subprocess
import sys
from datetime import datetime

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)


def read_text(path, default=""):
    try:
        return open(path).read().strip()
    except Exception:
        return default


def hw_write(kind: str, val: str) -> bool:
    try:
        r = subprocess.run(
            ["sudo", "-n", "/usr/local/bin/iphone-hw-write", kind, str(val)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        return r.returncode == 0
    except Exception:
        return False


def find_backlight():
    for d in sorted(glob.glob("/sys/class/backlight/*")):
        return d
    return None


def read_battery():
    for d in sorted(glob.glob("/sys/class/power_supply/*")):
        if read_text(os.path.join(d, "type")) == "Battery":
            cap = int(read_text(os.path.join(d, "capacity"), "0") or 0)
            status = read_text(os.path.join(d, "status"), "Unknown")
            uv = int(read_text(os.path.join(d, "voltage_now"), "0") or 0)
            ua = int(read_text(os.path.join(d, "current_now"), "0") or 0)
            mv = uv / 1000.0
            ma = ua / 1000.0
            watts = (mv * ma) / 1_000_000.0
            return {"path": d, "cap": cap, "status": status, "mv": mv, "ma": ma, "watts": watts}
    return {"path": "", "cap": 0, "status": "No Battery", "mv": 0.0, "ma": 0.0, "watts": 0.0}


def read_thermals():
    out = []
    for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        for inp in sorted(glob.glob(os.path.join(hw, "temp*_input"))):
            base = inp[:-6]
            lbl = read_text(base + "_label") or os.path.basename(base)
            try:
                c = int(read_text(inp, "0")) / 1000.0
                if -20 < c < 120:
                    out.append((lbl, c))
            except Exception:
                pass
    return out[:8]


class PowerSparkline(QWidget):
    def __init__(self):
        super().__init__()
        self.samples = []
        self.setFixedHeight(74)

    def push(self, ma: float):
        self.samples.append(ma)
        if len(self.samples) > 60:
            self.samples.pop(0)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#090f1d"))
        p.setPen(QPen(QColor("#1e293b"), 1))
        p.drawRect(0, 0, w - 1, h - 1)
        mid = h // 2
        p.drawLine(4, mid, w - 4, mid)
        if len(self.samples) < 2:
            return
        max_abs = max(250.0, max(abs(x) for x in self.samples) * 1.15)
        step = (w - 12) / max(1, len(self.samples) - 1)
        for i in range(len(self.samples) - 1):
            v1, v2 = self.samples[i], self.samples[i + 1]
            col = QColor("#22c55e") if v2 >= 0 else QColor("#f59e0b")
            p.setPen(QPen(col, 2))
            x1, x2 = int(6 + i * step), int(6 + (i + 1) * step)
            y1 = int(mid - (v1 / max_abs) * (h * 0.42))
            y2 = int(mid - (v2 / max_abs) * (h * 0.42))
            p.drawLine(x1, y1, x2, y2)


class HardwareDeckWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("iPhone Hardware Deck")
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #060b14; color: #e2e8f0; font-family: 'JetBrainsMono Nerd Font', monospace; }
            QFrame.card { background: #0c1424; border: 1px solid #1e293b; border-radius: 12px; }
            QPushButton {
                background: #111c33; color: #e2e8f0; border: 1px solid #1e3a5f;
                border-radius: 9px; padding: 8px 6px; font-weight: 700; font-size: 10px;
            }
            QPushButton:pressed { background: #0284c7; }
            QPushButton[active="true"] { background: #0284c7; border: 1px solid #38bdf8; color: #ffffff; }
            QSlider::groove:horizontal { height: 6px; background: #1e293b; border-radius: 3px; }
            QSlider::handle:horizontal { background: #38bdf8; width: 18px; margin: -6px 0; border-radius: 9px; }
        """)

        self.bl_dir = find_backlight()
        self.bl_max = int(read_text(os.path.join(self.bl_dir, "max_brightness"), "2047")) if self.bl_dir else 2047
        self.strobe_mode = 0  # 0=off, 1=strobe, 2=sos
        self.strobe_tick = 0
        self.sos_pattern = [1,0,1,0,1,0,0, 1,1,0,1,1,0,1,1,0,0, 1,0,1,0,1,0,0,0,0]

        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)

        hdr = QHBoxLayout()
        t = QLabel("IPHONE X // HARDWARE DECK")
        t.setStyleSheet("color:#38bdf8; font-size:13px; font-weight:800;")
        hdr.addWidget(t)
        hdr.addStretch()
        bx = QPushButton("✕ EXIT")
        bx.setMinimumSize(78, 38)
        bx.setStyleSheet("background:#7f1d1d; border:2px solid #f43f5e; color:#ffffff; font-size:12px; font-weight:800;")
        bx.clicked.connect(self.force_exit)
        hdr.addWidget(bx)
        outer.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        scroll.setWidget(body)
        outer.addWidget(scroll, stretch=1)

        # Card 1: Quad-LED Torch
        c_torch = QFrame()
        c_torch.setProperty("class", "card")
        tl = QVBoxLayout(c_torch)
        tl.setSpacing(6)
        th = QLabel("QUAD-LED TRUE TONE FLASHLIGHT")
        th.setStyleSheet("color:#fbbf24; font-size:10px; font-weight:800;")
        tl.addWidget(th)
        tr1 = QHBoxLayout()
        self.btn_t_on = QPushButton("TORCH ON")
        self.btn_t_on.clicked.connect(self.toggle_torch)
        self.btn_strobe = QPushButton("STROBE")
        self.btn_strobe.clicked.connect(lambda: self.set_strobe(1))
        self.btn_sos = QPushButton("SOS")
        self.btn_sos.clicked.connect(lambda: self.set_strobe(2))
        tr1.addWidget(self.btn_t_on)
        tr1.addWidget(self.btn_strobe)
        tr1.addWidget(self.btn_sos)
        tl.addLayout(tr1)
        tr2 = QHBoxLayout()
        self.torch_sl = QSlider(Qt.Orientation.Horizontal)
        self.torch_sl.setRange(0, 255)
        self.torch_sl.valueChanged.connect(self.on_torch_change)
        self.torch_lbl = QLabel("0%")
        self.torch_lbl.setFixedWidth(36)
        tr2.addWidget(self.torch_sl)
        tr2.addWidget(self.torch_lbl)
        tl.addLayout(tr2)
        lay.addWidget(c_torch)

        # Card 2: OLED Display & Keep-Awake
        c_disp = QFrame()
        c_disp.setProperty("class", "card")
        dl = QVBoxLayout(c_disp)
        dl.setSpacing(6)
        dh = QLabel("OLED BACKLIGHT & WAKE CONTROL")
        dh.setStyleSheet("color:#38bdf8; font-size:10px; font-weight:800;")
        dl.addWidget(dh)
        br = QHBoxLayout()
        cur_bl = int(read_text(os.path.join(self.bl_dir, "brightness"), "740")) if self.bl_dir else 740
        self.bl_sl = QSlider(Qt.Orientation.Horizontal)
        self.bl_sl.setRange(140, self.bl_max)
        self.bl_sl.setValue(max(140, min(self.bl_max, cur_bl)))
        self.bl_sl.valueChanged.connect(self.on_bl_change)
        self.bl_lbl = QLabel(f"{int(cur_bl * 100 / self.bl_max)}%")
        self.bl_lbl.setFixedWidth(36)
        br.addWidget(self.bl_sl)
        br.addWidget(self.bl_lbl)
        dl.addLayout(br)
        bp = QHBoxLayout()
        for label, frac in [("NIGHT", 0.08), ("25%", 0.25), ("60%", 0.60), ("MAX", 1.0)]:
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, f=frac: self.bl_sl.setValue(max(140, int(self.bl_max * f))))
            bp.addWidget(b)
        dl.addLayout(bp)

        wr = QHBoxLayout()
        self.btn_awake = QPushButton("KEEP AWAKE: CHECKING")
        self.btn_awake.clicked.connect(self.toggle_keep_awake)
        self.btn_mute = QPushButton("SPEAKER MUTE")
        self.btn_mute.clicked.connect(self.toggle_mute)
        wr.addWidget(self.btn_awake)
        wr.addWidget(self.btn_mute)
        dl.addLayout(wr)
        lay.addWidget(c_disp)

        # Card 3: Battery & Charging Lab
        c_pwr = QFrame()
        c_pwr.setProperty("class", "card")
        pl = QVBoxLayout(c_pwr)
        pl.setSpacing(5)
        ph = QLabel("BATTERY & CHARGING TELEMETRY (SMC)")
        ph.setStyleSheet("color:#34d399; font-size:10px; font-weight:800;")
        pl.addWidget(ph)
        self.bat_lbl = QLabel("Reading macsmc-battery...")
        self.bat_lbl.setStyleSheet("font-size:11px; color:#f8fafc;")
        pl.addWidget(self.bat_lbl)
        self.spark = PowerSparkline()
        pl.addWidget(self.spark)
        b_ev = QPushButton("SAVE CHARGING EVIDENCE LOG (UPSTREAM D22)")
        b_ev.clicked.connect(self.save_charging_evidence)
        pl.addWidget(b_ev)
        lay.addWidget(c_pwr)

        # Card 4: 7-Zone Apple SMC Thermals
        c_th = QFrame()
        c_th.setProperty("class", "card")
        thl = QVBoxLayout(c_th)
        th_title = QLabel("APPLE SMC THERMAL ZONES")
        th_title.setStyleSheet("color:#f472b6; font-size:10px; font-weight:800;")
        thl.addWidget(th_title)
        self.therm_lbl = QLabel("Reading sensors...")
        self.therm_lbl.setStyleSheet("font-size:10px; color:#cbd5e1;")
        thl.addWidget(self.therm_lbl)
        lay.addWidget(c_th)

        # Card 5: Hardware Subsystems Status
        c_hw = QFrame()
        c_hw.setProperty("class", "card")
        hwl = QVBoxLayout(c_hw)
        hw_title = QLabel("KERNEL HARDWARE SUBSYSTEMS")
        hw_title.setStyleSheet("color:#a78bfa; font-size:10px; font-weight:800;")
        hwl.addWidget(hw_title)
        self.hw_lbl = QLabel("Scanning...")
        self.hw_lbl.setStyleSheet("font-size:10px; color:#cbd5e1;")
        hwl.addWidget(self.hw_lbl)
        lay.addWidget(c_hw)

        self.status_lbl = QLabel("Ready")
        self.status_lbl.setStyleSheet("color:#94a3b8; font-size:10px;")
        outer.addWidget(self.status_lbl)

        self.strobe_timer = QTimer(self)
        self.strobe_timer.timeout.connect(self.tick_strobe)
        self.strobe_timer.start(160)

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self.refresh_all)
        self.poll_timer.start(1000)
        self.refresh_all()

    def toggle_torch(self):
        self.strobe_mode = 0
        self.update_strobe_btns()
        self.torch_sl.setValue(0 if self.torch_sl.value() > 0 else 200)

    def set_strobe(self, mode: int):
        self.strobe_mode = 0 if self.strobe_mode == mode else mode
        self.strobe_tick = 0
        self.update_strobe_btns()
        if self.strobe_mode == 0:
            hw_write("torch", "0")

    def update_strobe_btns(self):
        for btn, m in ((self.btn_strobe, 1), (self.btn_sos, 2)):
            btn.setProperty("active", "true" if self.strobe_mode == m else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def tick_strobe(self):
        if self.strobe_mode == 1:
            on = (self.strobe_tick % 2) == 0
            hw_write("torch", "220" if on else "0")
            self.strobe_tick += 1
        elif self.strobe_mode == 2:
            on = self.sos_pattern[self.strobe_tick % len(self.sos_pattern)] == 1
            hw_write("torch", "220" if on else "0")
            self.strobe_tick += 1

    def on_torch_change(self, val: int):
        self.strobe_mode = 0
        self.update_strobe_btns()
        ok = hw_write("torch", str(val))
        self.torch_lbl.setText(f"{int(round(val * 100 / 255))}%")
        self.btn_t_on.setText("TORCH OFF" if val > 0 else "TORCH ON")
        self.btn_t_on.setProperty("active", "true" if val > 0 else "false")
        self.btn_t_on.style().unpolish(self.btn_t_on)
        self.btn_t_on.style().polish(self.btn_t_on)
        if not ok and val > 0:
            self.status_lbl.setText("Torch requires camera DTB (white:flash LED)")

    def on_bl_change(self, val: int):
        self.bl_lbl.setText(f"{int(round(val * 100 / self.bl_max))}%")
        hw_write("backlight", str(val))

    def toggle_keep_awake(self):
        r = subprocess.run(["sudo", "-n", "/usr/local/bin/iphone-keep-awake", "toggle"],
                           capture_output=True, text=True, timeout=3)
        self.status_lbl.setText((r.stdout or r.stderr or "Toggled keep-awake").strip())
        self.refresh_all()

    def toggle_mute(self):
        subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.refresh_all()

    def save_charging_evidence(self):
        b = read_battery()
        p = os.path.expanduser("~/iphone-x-charging-evidence.txt")
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] status={b['status']} cap={b['cap']}% V={b['mv']:.1f}mV I={b['ma']:+.1f}mA P={b['watts']:+.2f}W\n"
        with open(p, "a") as f:
            f.write(line)
        self.status_lbl.setText(f"Appended to ~/iphone-x-charging-evidence.txt")

    def refresh_all(self):
        b = read_battery()
        self.spark.push(b["ma"])
        self.bat_lbl.setText(
            f"{b['cap']}%  [{b['status']}]   {b['mv']/1000:.3f} V\n"
            f"Current: {b['ma']:+.0f} mA   Power: {b['watts']:+.2f} W"
        )

        therms = read_thermals()
        if therms:
            lines = [f"{k:<18} {v:5.1f} °C" for k, v in therms]
            self.therm_lbl.setText("\n".join(lines))

        # Keep awake & mute state
        awake = subprocess.run(["/usr/local/bin/iphone-keep-awake", "status"],
                               capture_output=True, text=True).stdout.strip()
        is_awake = "ON" in awake
        self.btn_awake.setText("KEEP AWAKE: ON" if is_awake else "KEEP AWAKE: OFF")
        self.btn_awake.setProperty("active", "true" if is_awake else "false")
        self.btn_awake.style().unpolish(self.btn_awake)
        self.btn_awake.style().polish(self.btn_awake)

        vol = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
                             capture_output=True, text=True).stdout.strip()
        muted = "MUTED" in vol
        self.btn_mute.setText("SPEAKER: MUTED" if muted else "SPEAKER: LIVE")
        self.btn_mute.setProperty("active", "false" if muted else "true")
        self.btn_mute.style().unpolish(self.btn_mute)
        self.btn_mute.style().polish(self.btn_mute)

        # Hardware probe summary
        has_cam = len([p for p in glob.glob("/sys/class/video4linux/video*") if "isp" in read_text(p + "/name").lower() or "camera" in read_text(p + "/name").lower()])
        has_torch = os.path.exists("/sys/class/leds/white:flash/brightness")
        has_amp = os.path.exists("/sys/bus/i2c/drivers/cs35l26/0-0040")
        has_codec = os.path.exists("/sys/bus/spi/drivers/cs42l75/spi1.0")
        has_avd = len(glob.glob("/dev/dri/renderD*")) > 0 or os.path.exists("/sys/bus/platform/drivers/apple-avd")
        self.hw_lbl.setText(
            f"Cameras (H10ISP) : {'✓ ' + str(has_cam) + ' V4L2 nodes' if has_cam else '• Pending cam DTB'}\n"
            f"Quad-LED Torch   : {'✓ white:flash' if has_torch else '• Pending cam DTB'}\n"
            f"Stereo Audio     : {'✓ CS35L26 + CS42L75' if (has_amp and has_codec) else '• Checking'}\n"
            f"GPU / HEVC AVD   : {'✓ Mesa A11 + AVD' if has_avd else '• Checking'}"
        )

    def force_exit(self):
        self.strobe_mode = 0
        hw_write("torch", "0")
        QApplication.instance().quit()

    def closeEvent(self, event):
        self.force_exit()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    win = HardwareDeckWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
