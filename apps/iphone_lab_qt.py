#!/usr/bin/env python3
"""iPhone X Linux Lab — Native PyQt6 60 FPS Hardware Sensors, Gravity Orbs, Game of Life & OS Morpher."""
import math
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, QPointF
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QBrush
from PyQt6.QtWidgets import (
    QApplication, QGridLayout, QHBoxLayout, QLabel, QMainWindow,
    QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

IIO_BASE = Path("/sys/bus/iio/devices")
THEMES_DIR = Path("/usr/share/omarchy/themes")


class SensorReader:
    def __init__(self):
        self.paths = {}
        self._prev_cpu = None
        if IIO_BASE.exists():
            for d in sorted(IIO_BASE.glob("iio:device*")):
                try:
                    self.paths[(d / "name").read_text().strip()] = d
                except Exception:
                    pass

    @staticmethod
    def _rf(p, default=0.0):
        try:
            return float(Path(p).read_text().strip())
        except Exception:
            return default

    @staticmethod
    def _rt(p, default=""):
        try:
            return Path(p).read_text().strip()
        except Exception:
            return default

    def fast_imu(self):
        accel = [0.0, -5.0, -8.0]
        if "apple-aop-accel" in self.paths:
            d = self.paths["apple-aop-accel"]
            sc = self._rf(d / "in_accel_scale", 0.000149637)
            accel = [
                self._rf(d / "in_accel_x_raw") * sc,
                self._rf(d / "in_accel_y_raw") * sc,
                self._rf(d / "in_accel_z_raw") * sc,
            ]
        heading = 0.0
        if "apple-aop-compass" in self.paths:
            d = self.paths["apple-aop-compass"]
            sc = self._rf(d / "in_magn_scale", 0.000000152)
            mx = self._rf(d / "in_magn_x_raw") * sc
            my = self._rf(d / "in_magn_y_raw") * sc
            heading = (math.degrees(math.atan2(my, mx)) + 360.0) % 360.0
        return accel, heading

    def slow_stats(self):
        press = 0.0
        if "apple-aop-pressure" in self.paths:
            d = self.paths["apple-aop-pressure"]
            press = self._rf(d / "in_pressure_raw") * self._rf(d / "in_pressure_scale", 0.000015258) * 10.0
        als = 0
        if "apple-aop-als" in self.paths:
            als = int(self._rf(self.paths["apple-aop-als"] / "in_intensity0_raw", 0))
        bat = int(self._rf("/sys/class/power_supply/macsmc-battery/capacity", 0))
        bstat = self._rt("/sys/class/power_supply/macsmc-battery/status", "")
        temps = []
        for t in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
            v = self._rf(t, 0.0)
            if 1000 < v < 120000:
                temps.append(v / 1000.0)
        temp_c = max(temps) if temps else 0.0

        # CPU %
        cpu_pct = 0.0
        try:
            parts = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
            idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
            tot = sum(parts)
            if self._prev_cpu:
                dt = tot - self._prev_cpu[1]
                if dt > 0:
                    cpu_pct = 100.0 * (dt - (idle - self._prev_cpu[0])) / dt
            self._prev_cpu = (idle, tot)
        except Exception:
            pass

        freqs = []
        for f in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]/cpufreq/scaling_cur_freq")):
            v = self._rf(f, 0.0)
            if v > 0:
                freqs.append(int(v / 1000))

        mt = ma = 0
        for ln in Path("/proc/meminfo").read_text().splitlines():
            if ln.startswith("MemTotal:"):
                mt = int(ln.split()[1])
            elif ln.startswith("MemAvailable:"):
                ma = int(ln.split()[1])
        du = shutil.disk_usage("/")
        up = int(float(self._rt("/proc/uptime", "0").split()[0]))
        return {
            "press": press, "als": als, "bat": bat, "bstat": bstat,
            "temp": temp_c, "cpu": cpu_pct, "freqs": freqs,
            "mem_u": (mt - ma) / 1048576.0, "mem_t": mt / 1048576.0,
            "disk_u": du.used / (1024**3), "disk_t": du.total / (1024**3),
            "up": up, "kernel": os.uname().release,
        }


class SensorCubeWidget(QWidget):
    VERTS = [
        (-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
        (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1),
    ]
    EDGES = [
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7),
    ]

    def __init__(self):
        super().__init__()
        self.accel = [0.0, -5.0, -8.0]
        self.rx = 0.4
        self.ry = 0.0
        self.spin = 0.0
        self.setMinimumHeight(230)
        self.setMaximumHeight(320)

    def step(self, accel):
        self.accel = accel
        ax, ay, az = accel
        trx = math.atan2(ay, math.sqrt(ax * ax + az * az)) + 0.6
        try_ = math.atan2(ax, math.sqrt(ay * ay + az * az))
        self.rx += (trx - self.rx) * 0.16
        self.ry += (try_ - self.ry) * 0.16
        self.spin += 0.018
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#050812"))
        p.setPen(QPen(QColor("#1a2942"), 1))
        p.drawRoundedRect(1, 1, w - 2, h - 2, 14, 14)

        s = min(w, h) * 0.82
        cy, sy = math.cos(self.ry + self.spin), math.sin(self.ry + self.spin)
        cx, sx = math.cos(self.rx), math.sin(self.rx)

        def proj(x, y, z):
            x1 = x * cy - z * sy
            z1 = x * sy + z * cy
            y2 = y * cx - z1 * sx
            z2 = y * sx + z1 * cx
            f = s / (3.4 - z2)
            return QPointF(w / 2.0 + x1 * f, h / 2.0 + y2 * f)

        # Gyro ring
        p.setPen(QPen(QColor(56, 232, 255, 70), 2))
        prev = None
        for i in range(49):
            a = (i / 48.0) * math.tau
            pt = proj(math.cos(a) * 1.48, 0.0, math.sin(a) * 1.48)
            if prev is not None:
                p.drawLine(prev, pt)
            prev = pt

        # Inner cube (magenta)
        inner = [proj(v[0] * 0.46, v[1] * 0.46, v[2] * 0.46) for v in self.VERTS]
        p.setPen(QPen(QColor("#ff4fd8"), 2))
        for a, b in self.EDGES:
            p.drawLine(inner[a], inner[b])

        # Outer cube (cyan glow)
        pts = [proj(*v) for v in self.VERTS]
        p.setPen(QPen(QColor(56, 232, 255, 80), 6))
        for a, b in self.EDGES:
            p.drawLine(pts[a], pts[b])
        p.setPen(QPen(QColor("#38e8ff"), 2.6))
        for a, b in self.EDGES:
            p.drawLine(pts[a], pts[b])

        p.setBrush(QBrush(QColor("#ffffff")))
        p.setPen(Qt.PenStyle.NoPen)
        for pt in pts:
            p.drawEllipse(pt, 4.0, 4.0)

        p.setPen(QColor("#38e8ff"))
        p.setFont(QFont("JetBrainsMono Nerd Font", 8))
        ax, ay, az = self.accel
        p.drawText(12, 18, f"TILT CUBE // ACCEL X:{ax:+.1f} Y:{ay:+.1f} Z:{az:+.1f}")
        p.end()


class GravityWidget(QWidget):
    MODES = ("Tilt Gravity", "Vortex", "Zero-G")

    def __init__(self):
        super().__init__()
        self.mode = 0
        self.accel = [0.0, -9.8, 0.0]
        self.particles = []
        self.setMinimumHeight(340)

    def spawn(self, x, y, count=10, speed=6.0):
        hues = (185, 310, 145, 42, 265)
        for _ in range(count):
            a = random.random() * math.tau
            sp = (0.3 + random.random()) * speed
            hue = (random.choice(hues) + random.randint(-12, 12)) % 360
            self.particles.append([x, y, math.cos(a) * sp, math.sin(a) * sp, 3.5 + random.random() * 5.0, hue])
        if len(self.particles) > 260:
            self.particles = self.particles[-260:]

    def supernova(self):
        self.spawn(self.width() / 2.0, self.height() / 2.0, 75, 13.0)

    def clear_all(self):
        self.particles.clear()

    def next_mode(self):
        self.mode = (self.mode + 1) % len(self.MODES)
        return self.MODES[self.mode]

    def mousePressEvent(self, ev):
        pos = ev.position()
        self.spawn(pos.x(), pos.y(), 12, 6.0)

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        self.spawn(pos.x(), pos.y(), 5, 5.0)

    def step(self, accel):
        self.accel = accel
        w, h = max(100, self.width()), max(100, self.height())
        if not self.particles:
            self.spawn(w / 2.0, h / 2.0, 65, 7.0)
        gx = accel[0] * 0.095
        gy = -accel[1] * 0.095
        for pt in self.particles:
            if self.mode == 0:
                pt[2] = (pt[2] + gx) * 0.992
                pt[3] = (pt[3] + gy) * 0.992
            elif self.mode == 1:
                dx, dy = w / 2.0 - pt[0], h / 2.0 - pt[1]
                dist = max(35.0, math.hypot(dx, dy))
                pt[2] = (pt[2] + (dx / dist) * 0.25 - (dy / dist) * 0.30) * 0.985
                pt[3] = (pt[3] + (dy / dist) * 0.25 + (dx / dist) * 0.30) * 0.985
            else:
                pt[2] *= 0.996
                pt[3] *= 0.996
            pt[0] += pt[2]
            pt[1] += pt[3]
            r = pt[4]
            if pt[0] < r:
                pt[0], pt[2] = r, -pt[2] * 0.82
            elif pt[0] > w - r:
                pt[0], pt[2] = w - r, -pt[2] * 0.82
            if pt[1] < r:
                pt[1], pt[3] = r, -pt[3] * 0.82
            elif pt[1] > h - r:
                pt[1], pt[3] = h - r, -pt[3] * 0.82
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#04060c"))
        p.setPen(QPen(QColor("#1a2942"), 1))
        p.drawRoundedRect(1, 1, w - 2, h - 2, 14, 14)

        p.setPen(Qt.PenStyle.NoPen)
        for x, y, vx, vy, r, hue in self.particles:
            c = QColor.fromHsl(hue, 255, 160)
            p.setBrush(QBrush(QColor(c.red(), c.green(), c.blue(), 65)))
            p.drawEllipse(QPointF(x, y), r * 1.9, r * 1.9)
            p.setBrush(QBrush(c))
            p.drawEllipse(QPointF(x, y), r, r)

        p.setPen(QColor("#38e8ff"))
        p.setFont(QFont("JetBrainsMono Nerd Font", 8))
        p.drawText(12, 18, f"{len(self.particles)} ORBS · {self.MODES[self.mode].upper()} · DRAG TO PAINT")
        p.end()


class LifeWidget(QWidget):
    COLS, ROWS = 30, 44

    def __init__(self):
        super().__init__()
        self.grid = [0] * (self.COLS * self.ROWS)
        self.running = True
        self.gen = 0
        self._tick = 0
        self.seed_random()
        self.setMinimumHeight(340)

    def seed_random(self):
        self.gen = 0
        self.grid = [1 if random.random() < 0.27 else 0 for _ in range(self.COLS * self.ROWS)]
        self.update()

    def seed_gun(self):
        self.gen = 0
        self.grid = [0] * (self.COLS * self.ROWS)
        pts = [
            (1, 5), (1, 6), (2, 5), (2, 6), (11, 5), (11, 6), (11, 7), (12, 4), (12, 8),
            (13, 3), (13, 9), (14, 3), (14, 9), (15, 6), (16, 4), (16, 8), (17, 5), (17, 6),
            (17, 7), (18, 6), (21, 3), (21, 4), (21, 5), (22, 3), (22, 4), (22, 5), (23, 2),
            (23, 6), (25, 1), (25, 2), (25, 6), (25, 7), (35, 3), (35, 4), (36, 3), (36, 4),
        ]
        for y, x in pts:
            cx, cy = x + 3, y + 3
            if cx < self.COLS and cy < self.ROWS:
                self.grid[cy * self.COLS + cx] = 1
        self.update()

    def clear_all(self):
        self.gen = 0
        self.grid = [0] * (self.COLS * self.ROWS)
        self.update()

    def _paint_at(self, pos):
        c = int((pos.x() / max(1, self.width())) * self.COLS)
        r = int((pos.y() / max(1, self.height())) * self.ROWS)
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                rr = (r + dr) % self.ROWS
                cc = (c + dc) % self.COLS
                self.grid[rr * self.COLS + cc] = 1
        self.update()

    def mousePressEvent(self, ev):
        self._paint_at(ev.position())

    def mouseMoveEvent(self, ev):
        self._paint_at(ev.position())

    def step(self):
        self._tick += 1
        if self.running and self._tick % 4 == 0:
            C, R, g = self.COLS, self.ROWS, self.grid
            ng = [0] * (C * R)
            for r in range(R):
                rm = ((r - 1) % R) * C
                r0 = r * C
                rp = ((r + 1) % R) * C
                for c in range(C):
                    cm = (c - 1) % C
                    cp = (c + 1) % C
                    n = g[rm + cm] + g[rm + c] + g[rm + cp] + g[r0 + cm] + g[r0 + cp] + g[rp + cm] + g[rp + c] + g[rp + cp]
                    ng[r0 + c] = 1 if (n == 3 or (g[r0 + c] and n == 2)) else 0
            self.grid = ng
            self.gen += 1
            self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#04060b"))
        p.setPen(QPen(QColor("#1a2942"), 1))
        p.drawRoundedRect(1, 1, w - 2, h - 2, 14, 14)

        cw, ch = w / self.COLS, h / self.ROWS
        p.setPen(Qt.PenStyle.NoPen)
        for r in range(self.ROWS):
            base = r * self.COLS
            for c in range(self.COLS):
                if self.grid[base + c]:
                    hue = (175 + (r + c) * 4) % 360
                    p.setBrush(QBrush(QColor.fromHsl(hue, 255, 155)))
                    p.drawRect(int(c * cw) + 1, int(r * ch) + 1, max(2, int(cw) - 2), max(2, int(ch) - 2))

        p.setPen(QColor("#5bff95"))
        p.setFont(QFont("JetBrainsMono Nerd Font", 8))
        p.drawText(12, 18, f"GEN {self.gen} · {'LIVE' if self.running else 'PAUSED'} · DRAW WITH FINGER")
        p.end()


class LabWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("iPhone Linux Lab")
        self.reader = SensorReader()
        self._slow_tick = 0

        self.setStyleSheet("""
            QMainWindow, QWidget { background-color: #05070d; color: #eef3ff; font-family: 'JetBrainsMono Nerd Font', monospace; }
            QPushButton {
                background-color: #10172b; color: #e2eeff; border: 1px solid #1f2e4f;
                border-radius: 10px; padding: 10px 6px; font-weight: bold; font-size: 11px;
            }
            QPushButton:pressed { background-color: #1c2c4d; }
            QPushButton#exitBtn { background-color: #2a0d18; border-color: #ff4466; color: #ff6680; padding: 6px 12px; }
            QPushButton#tabActive { background-color: #0a2538; border-color: #38e8ff; color: #38e8ff; }
            QPushButton#cyan { background-color: #092536; border-color: #38e8ff; color: #38e8ff; }
            QPushButton#mag { background-color: #2c0d2a; border-color: #ff4fd8; color: #ff4fd8; }
            QPushButton#lime { background-color: #09291c; border-color: #5bff95; color: #5bff95; }
            QLabel.card {
                background-color: #0d1323; border: 1px solid #1d2b48; border-radius: 10px;
                padding: 9px 10px; font-size: 11px;
            }
        """)

        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(10, 8, 10, 10)
        main.setSpacing(7)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("iPhone X // ARCH")
        title.setStyleSheet("font-size: 14px; font-weight: 800; color: #38e8ff;")
        self.pill = QLabel("Linux 7.4")
        self.pill.setStyleSheet(
            "font-size: 10px; color: #5bff95; background: #092418; border: 1px solid #5bff95; "
            "border-radius: 8px; padding: 3px 7px;"
        )
        exit_btn = QPushButton("✕")
        exit_btn.setObjectName("exitBtn")
        exit_btn.setFixedSize(38, 32)
        exit_btn.clicked.connect(self.close)
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self.pill)
        hdr.addWidget(exit_btn)
        main.addLayout(hdr)

        self.stack = QStackedWidget()
        main.addWidget(self.stack, 1)

        self._build_sensors_tab()
        self._build_gravity_tab()
        self._build_life_tab()
        self._build_morph_tab()

        # Bottom nav
        nav = QHBoxLayout()
        nav.setSpacing(5)
        self.tab_btns = []
        for idx, name in enumerate(("3D SENSORS", "GRAVITY", "LIFE", "OS FLEX")):
            b = QPushButton(name)
            b.clicked.connect(lambda checked=False, i=idx: self.switch_tab(i))
            nav.addWidget(b)
            self.tab_btns.append(b)
        main.addLayout(nav)
        self.switch_tab(0)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)  # ~30 FPS silky smooth, low CPU

    def _card(self, text, color="#eef3ff"):
        l = QLabel(text)
        l.setStyleSheet(
            f"background:#0d1323; border:1px solid #1d2b48; border-radius:10px; "
            f"padding:9px 10px; font-size:12px; font-weight:bold; color:{color};"
        )
        l.setWordWrap(True)
        return l

    def _build_sensors_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.cube = SensorCubeWidget()
        lay.addWidget(self.cube, 3)

        g = QGridLayout()
        g.setSpacing(10)
        self.lbl_cpu = self._card("Apple A11 (6-Core)\n--", "#eef3ff")
        self.lbl_press = self._card("Barometer\n-- hPa", "#38e8ff")
        self.lbl_comp = self._card("Compass\n--°", "#ff4fd8")
        self.lbl_bat = self._card("Battery / Light\n--", "#5bff95")
        self.lbl_mem = self._card("RAM / NVMe\n--", "#ffbe3d")
        g.addWidget(self.lbl_cpu, 0, 0, 1, 2)
        g.addWidget(self.lbl_press, 1, 0)
        g.addWidget(self.lbl_comp, 1, 1)
        g.addWidget(self.lbl_bat, 2, 0)
        g.addWidget(self.lbl_mem, 2, 1)
        lay.addLayout(g, 2)
        self.stack.addWidget(w)

    def _build_gravity_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.grav = GravityWidget()
        lay.addWidget(self.grav, 1)

        bar = QHBoxLayout()
        self.btn_gmode = QPushButton("Tilt Gravity")
        self.btn_gmode.setObjectName("cyan")
        self.btn_gmode.clicked.connect(lambda: self.btn_gmode.setText(self.grav.next_mode()))
        btn_burst = QPushButton("Supernova")
        btn_burst.setObjectName("mag")
        btn_burst.clicked.connect(self.grav.supernova)
        btn_clr = QPushButton("Clear")
        btn_clr.clicked.connect(self.grav.clear_all)
        bar.addWidget(self.btn_gmode)
        bar.addWidget(btn_burst)
        bar.addWidget(btn_clr)
        lay.addLayout(bar)
        self.stack.addWidget(w)

    def _build_life_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.life = LifeWidget()
        lay.addWidget(self.life, 1)

        bar = QHBoxLayout()
        self.btn_lplay = QPushButton("Pause")
        self.btn_lplay.setObjectName("lime")
        self.btn_lplay.clicked.connect(self._toggle_life)
        btn_gun = QPushButton("Glider Gun")
        btn_gun.setObjectName("cyan")
        btn_gun.clicked.connect(self.life.seed_gun)
        btn_rnd = QPushButton("Chaos")
        btn_rnd.setObjectName("mag")
        btn_rnd.clicked.connect(self.life.seed_random)
        btn_clr = QPushButton("Clear")
        btn_clr.clicked.connect(self.life.clear_all)
        bar.addWidget(self.btn_lplay)
        bar.addWidget(btn_gun)
        bar.addWidget(btn_rnd)
        bar.addWidget(btn_clr)
        lay.addLayout(bar)
        self.stack.addWidget(w)

    def _toggle_life(self):
        self.life.running = not self.life.running
        self.btn_lplay.setText("Pause" if self.life.running else "Play")

    def _build_morph_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none;")
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        h1 = QLabel("LAUNCH NATIVE DEMOS (1 TAP)")
        h1.setStyleSheet("color: #7f91b5; font-size: 11px; font-weight: bold;")
        lay.addWidget(h1)

        g1 = QGridLayout()
        g1.setSpacing(7)
        demos = [
            ("RF Wardriver", [str(Path.home() / ".local/bin/iphone-wardriver-launch")], "lime"),
            ("3D GPU Bench", ["glmark2-es2-wayland", "--fullscreen", "--run-forever", "-b", "jellyfish:duration=8", "-b", "shading:shading=phong:duration=8", "-b", "bump:bump-render=high-poly:duration=8", "-b", "ideas:duration=8"], "cyan"),
            ("Cyber Ops Deck", [str(Path.home() / ".local/bin/iphone-cyberdeck-launch")], "mag"),
            ("Arch Flex", [str(Path.home() / ".local/bin/iphone-flex-launch")], ""),
            ("btop 6-Core", ["foot", "-e", "btop"], ""),
            ("Matrix Rain", ["foot", "-e", "cmatrix", "-b", "-C", "green"], "lime"),
            ("ASCII Aquarium", ["foot", "-e", "asciiquarium"], "cyan"),
            ("3D Gears", ["es2gears_wayland"], ""),
        ]
        for idx, (lbl, cmd, style) in enumerate(demos):
            b = QPushButton(lbl)
            if style:
                b.setObjectName(style)
            b.clicked.connect(lambda checked=False, c=cmd, l=lbl: self._launch(c, l))
            g1.addWidget(b, idx // 2, idx % 2)
        lay.addLayout(g1)

        h2 = QLabel("MORPH LIVE OMARCHY OS THEME")
        h2.setStyleSheet("color: #7f91b5; font-size: 11px; font-weight: bold; margin-top: 6px;")
        lay.addWidget(h2)

        g2 = QGridLayout()
        g2.setSpacing(7)
        themes = [
            ("tokyo-night", "Tokyo Night"), ("hackerman", "Hackerman"),
            ("retro-82", "Retro-82"), ("lumon", "Lumon"),
            ("catppuccin", "Catppuccin"), ("vantablack", "Vantablack"),
            ("gruvbox", "Gruvbox"), ("rose-pine", "Rose Pine"),
            ("everforest", "Everforest"), ("kanagawa", "Kanagawa"),
            ("nord", "Nord"), ("starship", "Starship"),
        ]
        for idx, (tid, tlbl) in enumerate(themes):
            b = QPushButton(tlbl)
            b.clicked.connect(lambda checked=False, t=tid, l=tlbl: self._set_theme(t, l))
            g2.addWidget(b, idx // 2, idx % 2)
        lay.addLayout(g2)
        lay.addStretch()
        scroll.setWidget(inner)
        self.stack.addWidget(scroll)

    def _launch(self, cmd, label):
        self.pill.setText(label[:14])
        subprocess.Popen(cmd, start_new_session=True)

    def _set_theme(self, tid, label):
        self.pill.setText("Theme: " + label[:9])
        subprocess.Popen(["/usr/share/omarchy/bin/omarchy-theme-set", tid], start_new_session=True)

    def switch_tab(self, idx):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.tab_btns):
            b.setObjectName("tabActive" if i == idx else "")
            b.style().unpolish(b)
            b.style().polish(b)

    def _tick(self):
        cur = self.stack.currentIndex()
        if cur in (0, 1):
            accel, heading = self.reader.fast_imu()
            if cur == 0:
                self.cube.step(accel)
            else:
                self.grav.step(accel)
            self._slow_tick += 1
            if cur == 0 and self._slow_tick % 12 == 1:
                st = self.reader.slow_stats()
                self.pill.setText(st["kernel"].split("-")[0] + " ARM64")
                clks = " ".join(f"{m/1000:.1f}" for m in st["freqs"][:6])
                self.lbl_cpu.setText(f"Apple A11 (6-Core)  {st['cpu']:.0f}%  {st['temp']:.1f}°C\nGHz: {clks}  ·  Mesa OpenGL 4.0")
                self.lbl_press.setText(f"Barometer\n{st['press']:.1f} hPa")
                dirs = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
                d = dirs[int(round(heading / 45.0)) % 8]
                self.lbl_comp.setText(f"Compass\n{heading:.0f}° {d}")
                bolt = "⚡" if st["bstat"] == "Charging" else ""
                self.lbl_bat.setText(f"Battery {st['bat']}% {bolt}\nALS:{st['als']} Up:{st['up']//60}m")
                self.lbl_mem.setText(f"RAM {st['mem_u']:.1f}/{st['mem_t']:.1f}G\nNVMe {st['disk_u']:.1f}/{st['disk_t']:.0f}G")
        elif cur == 2:
            self.life.step()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("iPhone Linux Lab")
    win = LabWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
