#!/usr/bin/env python3
"""
iPhone OLED Tilt Arcade & Physics Sandbox
Uses Apple AOP 6-axis accelerometer (/sys/bus/iio) + 60 FPS OLED rendering + retro synth audio!
Mode 1: NEON LABYRINTH (tilt marble through laser mazes to collect stars & reach portal)
Mode 2: CYBER BREAKOUT (tilt or touch paddle to smash glowing OLED neon bricks)
Mode 3: GRAVITY PARTICLES (160 glowing particles driven by real tilt gravity + touch attractor)
"""
import glob
import math
import os
import random
import struct
import subprocess
import sys
import threading

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def find_accel_dir():
    for d in sorted(glob.glob("/sys/bus/iio/devices/iio:device*")):
        try:
            if "accel" in open(os.path.join(d, "name")).read().lower():
                return d
        except Exception:
            pass
    return None


def beep(freq: float, dur: float = 0.06):
    def _play():
        rate = 48000
        n = int(rate * dur)
        out = bytearray(n * 4)
        for i in range(n):
            env = 1.0 - (i / n)
            s = math.sin(2.0 * math.pi * freq * i / rate) * env * 12000
            v = max(-32767, min(32767, int(s)))
            struct.pack_into("<hh", out, i * 4, v, v)
        try:
            p = subprocess.Popen(
                ["pw-play", "--raw", "--rate", "48000", "--channels", "2", "--format", "s16", "-"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            p.communicate(bytes(out), timeout=1.5)
        except Exception:
            pass
    threading.Thread(target=_play, daemon=True).start()


class ArcadeCanvas(QWidget):
    def __init__(self):
        super().__init__()
        self.accel_dir = find_accel_dir()
        self.accel_scale = 0.001
        if self.accel_dir:
            try:
                self.accel_scale = float(open(os.path.join(self.accel_dir, "in_accel_scale")).read().strip())
            except Exception:
                pass
        self.gx, self.gy = 0.0, 0.0
        self.mode = 0  # 0=Labyrinth, 1=Breakout, 2=Particles
        self.sound_on = True
        self.touch_pt = None

        # Mode 0: Neon Labyrinth
        self.level = 1
        self.score = 0
        self.ball = [40.0, 40.0, 0.0, 0.0]
        self.walls = []
        self.stars = []
        self.portal = (300.0, 520.0)

        # Mode 1: Cyber Breakout
        self.pad_x = 180.0
        self.br_ball = [180.0, 400.0, 3.6, -4.4]
        self.bricks = []
        self.br_score = 0

        # Mode 2: Gravity Particles
        self.particles = []

        self.setMinimumHeight(520)
        self._sized = False
        self.reset_mode(0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self._sized and self.width() > 200 and self.height() > 400:
            self._sized = True
            self.reset_mode(self.mode)

    def read_gravity(self):
        if not self.accel_dir:
            return
        try:
            x = float(open(os.path.join(self.accel_dir, "in_accel_x_raw")).read().strip()) * self.accel_scale
            y = float(open(os.path.join(self.accel_dir, "in_accel_y_raw")).read().strip()) * self.accel_scale
            self.gx = 0.7 * self.gx + 0.3 * x
            self.gy = 0.7 * self.gy + 0.3 * (-y)
        except Exception:
            pass

    def reset_mode(self, mode: int):
        self.mode = mode
        w = max(320, self.width())
        h = max(500, self.height())
        if mode == 0:
            self.build_labyrinth(w, h)
        elif mode == 1:
            self.build_breakout(w, h)
        else:
            self.build_particles(w, h)
        self.update()

    def build_labyrinth(self, w, h):
        self.ball = [36.0, 36.0, 0.0, 0.0]
        self.portal = (w - 38.0, h - 38.0)
        self.walls = []
        rows = 5
        gap = max(72, w // 4)
        for r in range(1, rows + 1):
            y = int(r * h / (rows + 1))
            gx = random.randint(24, max(30, w - gap - 24))
            self.walls.append((0, y, gx, 10))
            self.walls.append((gx + gap, y, w - (gx + gap), 10))
        self.stars = [
            [random.randint(30, w - 30), random.randint(60, h - 70), True]
            for _ in range(5)
        ]

    def build_breakout(self, w, h):
        self.pad_x = w / 2.0
        self.br_ball = [w / 2.0, h - 90.0, random.choice([-3.8, 3.8]), -4.8]
        self.bricks = []
        cols = 6
        bw = (w - 28) / cols
        palette = ["#f43f5e", "#f97316", "#facc15", "#22c55e", "#22d3ee", "#a855f7"]
        for r in range(6):
            for c in range(cols):
                self.bricks.append([14 + c * bw + 2, 42 + r * 26, bw - 4, 20, palette[r], True])

    def build_particles(self, w, h):
        palette = ["#22d3ee", "#f472b6", "#a855f7", "#34d399", "#fbbf24"]
        self.particles = [
            [random.uniform(20, w - 20), random.uniform(20, h - 20),
             random.uniform(-2, 2), random.uniform(-2, 2), random.choice(palette)]
            for _ in range(150)
        ]

    def mousePressEvent(self, e):
        self.touch_pt = (e.position().x(), e.position().y())

    def mouseMoveEvent(self, e):
        self.touch_pt = (e.position().x(), e.position().y())

    def mouseReleaseEvent(self, e):
        self.touch_pt = None

    def step(self):
        self.read_gravity()
        w, h = self.width(), self.height()
        if w < 100 or h < 100:
            return

        if self.mode == 0:
            bx, by, vx, vy = self.ball
            ax, ay = self.gx * 0.24, self.gy * 0.24
            if self.touch_pt:
                ax += (self.touch_pt[0] - bx) * 0.008
                ay += (self.touch_pt[1] - by) * 0.008
            vx = (vx + ax) * 0.96
            vy = (vy + ay) * 0.96
            bx = max(14.0, min(w - 14.0, bx + vx))
            by = max(14.0, min(h - 14.0, by + vy))
            for wx, wy, ww, wh in self.walls:
                if wx - 12 < bx < wx + ww + 12 and wy - 12 < by < wy + wh + 12:
                    if by < wy + wh / 2:
                        by = wy - 12
                    else:
                        by = wy + wh + 12
                    vy = -vy * 0.45
            for s in self.stars:
                if s[2] and math.hypot(bx - s[0], by - s[1]) < 22:
                    s[2] = False
                    self.score += 100
                    if self.sound_on:
                        beep(880, 0.05)
            if math.hypot(bx - self.portal[0], by - self.portal[1]) < 26:
                self.level += 1
                self.score += 500
                if self.sound_on:
                    beep(1174, 0.09)
                self.build_labyrinth(w, h)
                return
            self.ball = [bx, by, vx, vy]

        elif self.mode == 1:
            if self.touch_pt:
                self.pad_x = self.touch_pt[0]
            else:
                self.pad_x += self.gx * 2.4
            self.pad_x = max(46.0, min(w - 46.0, self.pad_x))
            bx, by, vx, vy = self.br_ball
            bx += vx
            by += vy
            if bx < 10 or bx > w - 10:
                vx = -vx
            if by < 10:
                vy = -vy
            py = h - 38
            if py - 10 <= by <= py + 12 and abs(bx - self.pad_x) <= 50 and vy > 0:
                vy = -abs(vy)
                vx = max(-7.5, min(7.5, (bx - self.pad_x) * 0.14))
                if self.sound_on:
                    beep(520, 0.04)
            alive = 0
            for br in self.bricks:
                if not br[5]:
                    continue
                alive += 1
                if br[0] <= bx <= br[0] + br[2] and br[1] <= by <= br[1] + br[3]:
                    br[5] = False
                    vy = -vy
                    self.br_score += 50
                    if self.sound_on:
                        beep(740, 0.04)
                    break
            if by > h + 20 or alive == 0:
                self.build_breakout(w, h)
                return
            self.br_ball = [bx, by, vx, vy]

        else:
            for pt in self.particles:
                ax, ay = self.gx * 0.12, self.gy * 0.12
                if self.touch_pt:
                    dx, dy = self.touch_pt[0] - pt[0], self.touch_pt[1] - pt[1]
                    d = math.hypot(dx, dy) + 18.0
                    ax += (dx / d) * 1.4
                    ay += (dy / d) * 1.4
                pt[2] = (pt[2] + ax) * 0.975
                pt[3] = (pt[3] + ay) * 0.975
                pt[0] += pt[2]
                pt[1] += pt[3]
                if pt[0] < 6 or pt[0] > w - 6:
                    pt[2] = -pt[2] * 0.75
                    pt[0] = max(6.0, min(w - 6.0, pt[0]))
                if pt[1] < 6 or pt[1] > h - 6:
                    pt[3] = -pt[3] * 0.75
                    pt[1] = max(6.0, min(h - 6.0, pt[1]))

        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#040710"))

        if self.mode == 0:
            # Portal
            px, py = int(self.portal[0]), int(self.portal[1])
            p.setPen(QPen(QColor("#22c55e"), 3))
            p.drawEllipse(px - 18, py - 18, 36, 36)
            p.setPen(QPen(QColor("#86efac"), 2))
            p.drawEllipse(px - 10, py - 10, 20, 20)
            # Laser walls
            for wx, wy, ww, wh in self.walls:
                p.fillRect(int(wx), int(wy), int(ww), int(wh), QColor("#f43f5e"))
            # Stars
            for sx, sy, alive in self.stars:
                if alive:
                    p.setBrush(QColor("#facc15"))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawEllipse(int(sx - 7), int(sy - 7), 14, 14)
            # Glowing cyan orb
            bx, by = self.ball[0], self.ball[1]
            g = QRadialGradient(bx, by, 18)
            g.setColorAt(0.0, QColor("#ffffff"))
            g.setColorAt(0.4, QColor("#22d3ee"))
            g.setColorAt(1.0, QColor(34, 211, 238, 0))
            p.setBrush(g)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(int(bx - 18), int(by - 18), 36, 36)
            p.setPen(QColor("#38bdf8"))
            p.setFont(QFont("JetBrainsMono Nerd Font", 10, QFont.Weight.Bold))
            p.drawText(10, 20, f"LVL {self.level}   SCORE {self.score}")

        elif self.mode == 1:
            for br in self.bricks:
                if br[5]:
                    p.fillRect(int(br[0]), int(br[1]), int(br[2]), int(br[3]), QColor(br[4]))
            p.fillRect(int(self.pad_x - 46), h - 40, 92, 12, QColor("#22d3ee"))
            p.setBrush(QColor("#ffffff"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(int(self.br_ball[0] - 8), int(self.br_ball[1] - 8), 16, 16)
            p.setPen(QColor("#f472b6"))
            p.setFont(QFont("JetBrainsMono Nerd Font", 10, QFont.Weight.Bold))
            p.drawText(10, 22, f"BREAKOUT  SCORE {self.br_score}  (TILT OR DRAG)")

        else:
            p.setPen(Qt.PenStyle.NoPen)
            for pt in self.particles:
                p.setBrush(QColor(pt[4]))
                p.drawEllipse(int(pt[0] - 4), int(pt[1] - 4), 8, 8)
            if self.touch_pt:
                p.setPen(QPen(QColor("#38bdf8"), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(int(self.touch_pt[0] - 24), int(self.touch_pt[1] - 24), 48, 48)
            p.setPen(QColor("#34d399"))
            p.setFont(QFont("JetBrainsMono Nerd Font", 10, QFont.Weight.Bold))
            p.drawText(10, 22, f"GRAVITY SYNTH  150 ORBS  G:({self.gx:+.1f},{self.gy:+.1f})")


class ArcadeWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("iPhone OLED Arcade")
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #040710; color: #e2e8f0; font-family: 'JetBrainsMono Nerd Font', monospace; }
            QPushButton {
                background: #111b30; color: #e2e8f0; border: 1px solid #1e3a5f;
                border-radius: 9px; padding: 8px 6px; font-weight: 700; font-size: 10px;
            }
            QPushButton[active="true"] { background: #0284c7; border: 1px solid #38bdf8; color: #ffffff; }
        """)
        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        t = QLabel("IPHONE X // TILT ARCADE 60FPS")
        t.setStyleSheet("color:#22d3ee; font-size:12px; font-weight:800;")
        hdr.addWidget(t)
        hdr.addStretch()
        self.btn_sfx = QPushButton("SFX: ON")
        self.btn_sfx.setProperty("active", "true")
        self.btn_sfx.clicked.connect(self.toggle_sfx)
        hdr.addWidget(self.btn_sfx)
        bx = QPushButton("✕ EXIT")
        bx.setMinimumSize(78, 38)
        bx.setStyleSheet("background:#7f1d1d; border:2px solid #f43f5e; color:#ffffff; font-size:12px; font-weight:800;")
        bx.clicked.connect(self.force_exit)
        hdr.addWidget(bx)
        lay.addLayout(hdr)

        self.canvas = ArcadeCanvas()
        lay.addWidget(self.canvas, stretch=1)

        row = QHBoxLayout()
        self.mode_btns = []
        for idx, name in enumerate(["LABYRINTH", "BREAKOUT", "PARTICLES"]):
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, i=idx: self.select_mode(i))
            row.addWidget(b)
            self.mode_btns.append(b)
        lay.addLayout(row)

        self.select_mode(0)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.canvas.step)
        self.timer.start(16)

    def select_mode(self, idx: int):
        self.canvas.reset_mode(idx)
        for i, b in enumerate(self.mode_btns):
            b.setProperty("active", "true" if i == idx else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def force_exit(self):
        QApplication.instance().quit()
        threading.Timer(0.25, lambda: os._exit(0)).start()

    def toggle_sfx(self):
        self.canvas.sound_on = not self.canvas.sound_on
        self.btn_sfx.setText("SFX: ON" if self.canvas.sound_on else "SFX: OFF")
        self.btn_sfx.setProperty("active", "true" if self.canvas.sound_on else "false")
        self.btn_sfx.style().unpolish(self.btn_sfx)
        self.btn_sfx.style().polish(self.btn_sfx)


def main():
    app = QApplication(sys.argv)
    win = ArcadeWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
