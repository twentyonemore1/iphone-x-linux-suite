#!/usr/bin/env python3
"""
iPhone Camera Pro — Native OLED V4L2 Camera & Quad-LED Torch Suite
Built for Apple iPhone X (T8015 / H10ISP) running Arch Linux ARM64 (Omarchy A).
Supports Rear 12MP Wide, Rear 12MP Telephoto (2x), Front 7MP, AF/MF, Quad-LED Torch,
live AOP accelerometer level horizon, high-res JPEG capture, and Video+Audio MP4 recording.
"""
import glob
import math
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime

from PyQt6.QtCore import Qt, QSize, QTimer, pyqtSignal, QObject
from PyQt6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

PIC_DIR = os.path.expanduser("~/Pictures/iPhoneX-Cam")
VID_DIR = os.path.expanduser("~/Videos/iPhoneX-Cam")
TORCH_LED = "/sys/class/leds/white:flash"
HIRES_SNAP = "/tmp/iphone_cam_hires.jpg"


def discover_cameras():
    """Scan /sys/class/video4linux for Apple H10ISP / V4L2 capture cameras."""
    cams = []
    for path in sorted(glob.glob("/sys/class/video4linux/video*")):
        dev = "/dev/" + os.path.basename(path)
        try:
            name = open(os.path.join(path, "name")).read().strip()
        except Exception:
            name = os.path.basename(path)
        low = name.lower()
        # Skip non-camera V4L2 nodes (video decoder/encoder/metadata)
        if any(skip in low for skip in ("avd", "ave", "vxd", "jpeg", "msr", "meta", "codec")):
            continue
        # Verify CAPTURE capability via v4l2-ctl if present
        role = "rear"
        label = "1x WIDE"
        if "tele" in low:
            role = "tele"
            label = "2x TELE"
        elif "front" in low:
            role = "front"
            label = "FRONT"
        elif "rear" in low or "isp" in low:
            role = "rear"
            label = "1x WIDE"
        else:
            label = name[:10].upper()
        cams.append({"dev": dev, "name": name, "role": role, "label": label})

    # Order cleanly: rear (1x), tele (2x), front
    order = {"rear": 0, "tele": 1, "front": 2}
    cams.sort(key=lambda c: (order.get(c["role"], 9), c["dev"]))
    return cams


def read_accel():
    """Read raw Apple AOP accelerometer for live horizon level."""
    for d in sorted(glob.glob("/sys/bus/iio/devices/iio:device*")):
        try:
            name = open(os.path.join(d, "name")).read().strip().lower()
            if "accel" not in name:
                continue
            scale = float(open(os.path.join(d, "in_accel_scale")).read().strip())
            x = float(open(os.path.join(d, "in_accel_x_raw")).read().strip()) * scale
            y = float(open(os.path.join(d, "in_accel_y_raw")).read().strip()) * scale
            z = float(open(os.path.join(d, "in_accel_z_raw")).read().strip()) * scale
            return x, y, z
        except Exception:
            continue
    return None


def set_torch_level(level: int):
    """Set Quad-LED True Tone flash torch brightness (0..255)."""
    level = max(0, min(255, int(level)))
    bpath = os.path.join(TORCH_LED, "brightness")
    if not os.path.exists(bpath):
        return False
    try:
        with open(bpath, "w") as f:
            f.write(str(level))
        return True
    except PermissionError:
        try:
            subprocess.run(
                ["sudo", "-n", "/usr/local/bin/iphone-hw-write", "torch", str(level)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
            )
            return True
        except Exception:
            return False
    except Exception:
        return False


def set_v4l2_ctrl(dev: str, ctrl: str, val: int):
    try:
        subprocess.run(
            ["v4l2-ctl", "-d", dev, f"--set-ctrl={ctrl}={int(val)}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
    except Exception:
        pass


class FrameBridge(QObject):
    frame_ready = pyqtSignal(QImage, float)
    status_changed = pyqtSignal(str)


class ViewfinderWidget(QWidget):
    tapped = pyqtSignal(int, int)

    def __init__(self):
        super().__init__()
        self.image = None
        self.zoom = 1.0
        self.show_grid = True
        self.show_level = True
        self.roll_deg = 0.0
        self.flash_alpha = 0
        self.focus_pt = None
        self.focus_alpha = 0
        self.status_text = "Initializing camera..."
        self.fps = 0.0
        self.rec_seconds = -1
        self.setMinimumHeight(420)

    def mousePressEvent(self, event):
        x, y = int(event.position().x()), int(event.position().y())
        self.focus_pt = (x, y)
        self.focus_alpha = 240
        self.tapped.emit(x, y)
        self.update()

    def set_frame(self, img: QImage, fps: float):
        self.image = img
        self.fps = fps
        self.update()

    def trigger_shutter_flash(self):
        self.flash_alpha = 210
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#070b14"))

        if self.image and not self.image.isNull():
            src_img = self.image
            if self.zoom > 1.01:
                iw, ih = src_img.width(), src_img.height()
                cw, ch = max(32, int(iw / self.zoom)), max(32, int(ih / self.zoom))
                src_img = src_img.copy((iw - cw) // 2, (ih - ch) // 2, cw, ch)
            pix = QPixmap.fromImage(src_img).scaled(
                w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.FastTransformation,
            )
            x = (w - pix.width()) // 2
            y = (h - pix.height()) // 2
            p.drawPixmap(x, y, pix)
        else:
            p.setPen(QColor("#38bdf8"))
            p.setFont(QFont("JetBrainsMono Nerd Font", 11, QFont.Weight.Bold))
            p.drawText(self.rect().adjusted(16, 16, -16, -16),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       self.status_text)

        # Rule-of-thirds grid
        if self.show_grid:
            p.setPen(QPen(QColor(255, 255, 255, 42), 1))
            for i in (1, 2):
                p.drawLine(int(w * i / 3), 0, int(w * i / 3), h)
                p.drawLine(0, int(h * i / 3), w, int(h * i / 3))

        # Live AOP accelerometer level horizon
        if self.show_level:
            cx, cy = w // 2, h // 2
            is_level = abs(self.roll_deg) < 2.2
            col = QColor("#22c55e") if is_level else QColor(250, 204, 21, 180)
            p.save()
            p.translate(cx, cy)
            p.rotate(-max(-35.0, min(35.0, self.roll_deg)))
            p.setPen(QPen(col, 2))
            p.drawLine(-42, 0, -12, 0)
            p.drawLine(12, 0, 42, 0)
            p.drawEllipse(-4, -4, 8, 8)
            p.restore()

        # Top HUD pill
        p.fillRect(10, 10, 200, 26, QColor(7, 11, 20, 180))
        p.setPen(QColor("#38bdf8"))
        p.setFont(QFont("JetBrainsMono Nerd Font", 9, QFont.Weight.Bold))
        ztxt = f"{self.zoom:.0f}x" if abs(self.zoom - round(self.zoom)) < 0.05 else f"{self.zoom:.1f}x"
        hud = f"H10ISP  {self.fps:4.1f} FPS  {ztxt}" if self.fps > 0 else f"H10ISP  STANDBY  {ztxt}"
        p.drawText(18, 27, hud)

        # REC badge
        if self.rec_seconds >= 0:
            mins, secs = divmod(self.rec_seconds, 60)
            p.fillRect(w - 110, 10, 100, 26, QColor(220, 38, 38, 215))
            p.setPen(QColor("#ffffff"))
            p.drawText(w - 100, 27, f"● REC {mins:02d}:{secs:02d}")

        # Tap-to-focus reticle animation
        if self.focus_alpha > 0 and self.focus_pt:
            fx, fy = self.focus_pt
            p.setPen(QPen(QColor(250, 204, 21, self.focus_alpha), 2))
            p.drawRect(fx - 26, fy - 26, 52, 52)
            self.focus_alpha = max(0, self.focus_alpha - 24)
            QTimer.singleShot(45, self.update)

        # Shutter flash overlay
        if self.flash_alpha > 0:
            p.fillRect(0, 0, w, h, QColor(255, 255, 255, self.flash_alpha))
            self.flash_alpha = max(0, self.flash_alpha - 45)
            QTimer.singleShot(30, self.update)


class GalleryDialog(QDialog):
    """Built-in touch-first OLED photo gallery for ~/Pictures/iPhoneX-Cam."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("iPhone X Photo Gallery")
        self.setStyleSheet("""
            QDialog, QWidget { background: #070b14; color: #e2e8f0; font-family: 'JetBrainsMono Nerd Font', monospace; }
            QPushButton {
                background: #111a2e; color: #e2e8f0; border: 1px solid #1e3a5f;
                border-radius: 10px; padding: 10px 10px; font-weight: 700; font-size: 11px;
            }
            QPushButton:pressed { background: #0284c7; }
        """)
        self.photos = []
        self.idx = 0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        self.title_lbl = QLabel("GALLERY")
        self.title_lbl.setStyleSheet("color:#38bdf8; font-size:12px; font-weight:800;")
        hdr.addWidget(self.title_lbl)
        hdr.addStretch()
        b_close = QPushButton("✕ BACK")
        b_close.setStyleSheet("background:#1e293b; border:1px solid #38bdf8; color:#f8fafc; padding:6px 12px;")
        b_close.clicked.connect(self.accept)
        hdr.addWidget(b_close)
        lay.addLayout(hdr)

        self.img_lbl = QLabel("No photos saved yet.")
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_lbl.setStyleSheet("background:#040710; border:1px solid #1e293b; border-radius:10px; color:#94a3b8;")
        self.img_lbl.setMinimumHeight(460)
        lay.addWidget(self.img_lbl, stretch=1)

        self.meta_lbl = QLabel("")
        self.meta_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.meta_lbl.setStyleSheet("color:#94a3b8; font-size:10px;")
        lay.addWidget(self.meta_lbl)

        nav = QHBoxLayout()
        self.btn_prev = QPushButton("◀ PREV")
        self.btn_prev.clicked.connect(lambda: self.step(-1))
        self.btn_del = QPushButton("🗑 DELETE")
        self.btn_del.setStyleSheet("background:#3f1221; border:1px solid #ef4444; color:#fecaca;")
        self.btn_del.clicked.connect(self.delete_current)
        self.btn_next = QPushButton("NEXT ▶")
        self.btn_next.clicked.connect(lambda: self.step(1))
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.btn_del)
        nav.addWidget(self.btn_next)
        lay.addLayout(nav)

        self.reload_photos()

    def reload_photos(self):
        self.photos = sorted(
            glob.glob(os.path.join(PIC_DIR, "*.jpg")) + glob.glob(os.path.join(PIC_DIR, "*.png")),
            key=os.path.getmtime,
            reverse=True,
        )
        self.idx = min(self.idx, max(0, len(self.photos) - 1))
        self.render_current()

    def render_current(self):
        if not self.photos:
            self.title_lbl.setText("GALLERY (0)")
            self.img_lbl.setPixmap(QPixmap())
            self.img_lbl.setText("No photos in ~/Pictures/iPhoneX-Cam")
            self.meta_lbl.setText("")
            self.btn_prev.setEnabled(False)
            self.btn_next.setEnabled(False)
            self.btn_del.setEnabled(False)
            return
        path = self.photos[self.idx]
        pix = QPixmap(path)
        self.title_lbl.setText(f"GALLERY  {self.idx + 1} / {len(self.photos)}")
        if not pix.isNull():
            target = self.img_lbl.size()
            tw = max(320, target.width() - 8)
            th = max(440, target.height() - 8)
            self.img_lbl.setPixmap(
                pix.scaled(tw, th, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            sz_kb = os.path.getsize(path) // 1024
            self.meta_lbl.setText(f"{os.path.basename(path)}  ·  {pix.width()}x{pix.height()}  ·  {sz_kb} KB")
        else:
            self.img_lbl.setText(f"Unable to read {os.path.basename(path)}")
            self.meta_lbl.setText("")
        self.btn_prev.setEnabled(self.idx > 0)
        self.btn_next.setEnabled(self.idx < len(self.photos) - 1)
        self.btn_del.setEnabled(True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.photos:
            self.render_current()

    def step(self, delta: int):
        if not self.photos:
            return
        self.idx = max(0, min(len(self.photos) - 1, self.idx + delta))
        self.render_current()

    def delete_current(self):
        if not self.photos:
            return
        path = self.photos[self.idx]
        try:
            os.remove(path)
        except Exception:
            pass
        self.reload_photos()


class CameraProWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("iPhone Camera Pro")
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #070b14; color: #e2e8f0; font-family: 'JetBrainsMono Nerd Font', monospace; }
            QPushButton {
                background: #111a2e; color: #e2e8f0; border: 1px solid #1e3a5f;
                border-radius: 10px; padding: 8px 10px; font-weight: 700; font-size: 11px;
            }
            QPushButton:pressed { background: #1d4ed8; }
            QPushButton[active="true"] { background: #0284c7; border: 1px solid #38bdf8; color: #ffffff; }
            QPushButton#shutter {
                background: #f8fafc; color: #070b14; border: 4px solid #38bdf8;
                border-radius: 30px; min-width: 60px; max-width: 60px; min-height: 60px; max-height: 60px;
                font-size: 18px; font-weight: 900;
            }
            QPushButton#recBtn {
                background: #991b1b; color: #ffffff; border: 2px solid #ef4444;
                border-radius: 22px; min-width: 46px; min-height: 44px; font-size: 11px;
            }
            QPushButton#recBtn[recording="true"] { background: #ef4444; border: 2px solid #ffffff; }
            QSlider::groove:horizontal { height: 6px; background: #1e293b; border-radius: 3px; }
            QSlider::handle:horizontal { background: #38bdf8; width: 18px; margin: -6px 0; border-radius: 9px; }
        """)

        os.makedirs(PIC_DIR, exist_ok=True)
        os.makedirs(VID_DIR, exist_ok=True)

        self.cams = discover_cameras()
        self.cur_idx = 0
        self.stream_proc = None
        self.stream_stop = threading.Event()
        self.latest_frame = None
        self._pending_frame = None
        self._pending_fps = 0.0
        self._frame_lock = threading.Lock()
        self.rec_proc = None
        self.rec_start = None
        self.torch_on = False
        self.af_auto = True

        self.bridge = FrameBridge()
        self.bridge.frame_ready.connect(self.on_frame)
        self.bridge.status_changed.connect(self.on_status)

        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("IPHONE X // CAMERA PRO")
        title.setStyleSheet("color: #38bdf8; font-size: 13px; font-weight: 800;")
        hdr.addWidget(title)
        hdr.addStretch()
        self.btn_grid = QPushButton("GRID")
        self.btn_grid.setProperty("active", "true")
        self.btn_grid.clicked.connect(self.toggle_grid)
        hdr.addWidget(self.btn_grid)
        btn_close = QPushButton("✕ EXIT")
        btn_close.setMinimumSize(78, 38)
        btn_close.setStyleSheet("background:#7f1d1d; border:2px solid #f43f5e; color:#ffffff; font-size:12px; font-weight:800;")
        btn_close.clicked.connect(self.force_exit)
        hdr.addWidget(btn_close)
        lay.addLayout(hdr)

        # Viewfinder
        self.vf = ViewfinderWidget()
        self.vf.tapped.connect(self.on_viewfinder_tap)
        lay.addWidget(self.vf, stretch=1)

        # Lens & Zoom selector row
        lens_row = QHBoxLayout()
        self.lens_btns = []
        if self.cams:
            for idx, cam in enumerate(self.cams):
                b = QPushButton(cam["label"])
                b.clicked.connect(lambda _=False, i=idx: self.select_camera(i))
                lens_row.addWidget(b)
                self.lens_btns.append(b)
        else:
            lbl = QLabel("No V4L2 camera found — boot dev-d22-audio-cam")
            lbl.setStyleSheet("color:#fbbf24; font-size:10px;")
            lens_row.addWidget(lbl)
        self.zoom_btns = []
        for z in (1.0, 2.0, 3.0):
            zb = QPushButton(f"{int(z)}x")
            zb.setFixedWidth(44)
            zb.setProperty("active", "true" if z == 1.0 else "false")
            zb.clicked.connect(lambda _=False, zv=z: self.set_zoom(zv))
            lens_row.addWidget(zb)
            self.zoom_btns.append((z, zb))
        lay.addLayout(lens_row)

        # Torch + Focus strip
        ctrl_box = QFrame()
        ctrl_box.setStyleSheet("background:#0d1424; border:1px solid #1e293b; border-radius:10px;")
        c_lay = QVBoxLayout(ctrl_box)
        c_lay.setContentsMargins(8, 6, 8, 6)
        c_lay.setSpacing(4)

        torch_row = QHBoxLayout()
        self.btn_torch = QPushButton("🔦 TORCH")
        self.btn_torch.setFixedWidth(84)
        self.btn_torch.clicked.connect(self.toggle_torch)
        self.torch_slider = QSlider(Qt.Orientation.Horizontal)
        self.torch_slider.setRange(0, 255)
        self.torch_slider.setValue(0)
        self.torch_slider.valueChanged.connect(self.on_torch_slider)
        self.lbl_torch = QLabel("0%")
        self.lbl_torch.setFixedWidth(34)
        torch_row.addWidget(self.btn_torch)
        torch_row.addWidget(self.torch_slider)
        torch_row.addWidget(self.lbl_torch)
        c_lay.addLayout(torch_row)

        focus_row = QHBoxLayout()
        self.btn_af = QPushButton("AF AUTO")
        self.btn_af.setFixedWidth(84)
        self.btn_af.setProperty("active", "true")
        self.btn_af.clicked.connect(self.toggle_af)
        self.focus_slider = QSlider(Qt.Orientation.Horizontal)
        self.focus_slider.setRange(0, 255)
        self.focus_slider.setValue(128)
        self.focus_slider.valueChanged.connect(self.on_focus_slider)
        self.lbl_focus = QLabel("AUTO")
        self.lbl_focus.setFixedWidth(34)
        focus_row.addWidget(self.btn_af)
        focus_row.addWidget(self.focus_slider)
        focus_row.addWidget(self.lbl_focus)
        c_lay.addLayout(focus_row)
        lay.addWidget(ctrl_box)

        # Shutter bar
        shut_row = QHBoxLayout()
        self.thumb_btn = QPushButton("GALLERY")
        self.thumb_btn.setFixedSize(58, 50)
        self.thumb_btn.setIconSize(QSize(54, 46))
        self.thumb_btn.setStyleSheet(
            "background:#111a2e; border:1px solid #38bdf8; border-radius:8px; "
            "padding:0px; font-size:9px; color:#94a3b8;"
        )
        self.thumb_btn.clicked.connect(self.open_gallery)
        shut_row.addWidget(self.thumb_btn)
        shut_row.addStretch()

        self.btn_shutter = QPushButton("●")
        self.btn_shutter.setObjectName("shutter")
        self.btn_shutter.clicked.connect(self.take_photo)
        shut_row.addWidget(self.btn_shutter)
        shut_row.addStretch()

        self.btn_rec = QPushButton("REC")
        self.btn_rec.setObjectName("recBtn")
        self.btn_rec.clicked.connect(self.toggle_record)
        shut_row.addWidget(self.btn_rec)
        lay.addLayout(shut_row)

        # Status footer
        self.status_lbl = QLabel("Ready — Pictures saved to ~/Pictures/iPhoneX-Cam")
        self.status_lbl.setStyleSheet("color:#94a3b8; font-size:10px;")
        lay.addWidget(self.status_lbl)

        # Timers: accel horizon + recording clock + coalesced UI frame pump (prevents touch starvation)
        self.sensor_timer = QTimer(self)
        self.sensor_timer.timeout.connect(self.poll_sensors)
        self.sensor_timer.start(150)

        self.frame_timer = QTimer(self)
        self.frame_timer.timeout.connect(self.pump_frame)
        self.frame_timer.start(50)

        self.refresh_latest_thumb()

        if self.cams:
            self.select_camera(0)
        else:
            self.vf.status_text = (
                "No /dev/video* ISP cameras active.\n\n"
                "Boot entry 'dev-d22-audio-cam' enables:\n"
                "• Rear 12MP Wide (H10ISP 0xa2)\n"
                "• Rear 12MP Telephoto 2x\n"
                "• Front 7MP Camera\n"
                "• Quad-LED True Tone Torch"
            )

    def poll_sensors(self):
        acc = read_accel()
        if acc:
            x, y, _z = acc
            self.vf.roll_deg = math.degrees(math.atan2(x, -y))
            self.vf.update()
        if self.rec_start is not None:
            self.vf.rec_seconds = int(time.time() - self.rec_start)
            self.vf.update()

    def set_zoom(self, z: float):
        self.vf.zoom = max(1.0, min(4.0, float(z)))
        for zv, zb in self.zoom_btns:
            zb.setProperty("active", "true" if abs(zv - self.vf.zoom) < 0.05 else "false")
            zb.style().unpolish(zb)
            zb.style().polish(zb)
        self.vf.update()
        self.status_lbl.setText(f"Zoom: {self.vf.zoom:.0f}x")

    def toggle_grid(self):
        self.vf.show_grid = not self.vf.show_grid
        self.btn_grid.setProperty("active", "true" if self.vf.show_grid else "false")
        self.btn_grid.style().unpolish(self.btn_grid)
        self.btn_grid.style().polish(self.btn_grid)
        self.vf.update()

    def toggle_torch(self):
        if self.torch_slider.value() > 0:
            self.torch_slider.setValue(0)
        else:
            self.torch_slider.setValue(180)

    def on_torch_slider(self, val: int):
        ok = set_torch_level(val)
        pct = int(round(val * 100 / 255))
        self.lbl_torch.setText(f"{pct}%")
        self.btn_torch.setProperty("active", "true" if val > 0 else "false")
        self.btn_torch.style().unpolish(self.btn_torch)
        self.btn_torch.style().polish(self.btn_torch)
        if not ok and val > 0:
            self.status_lbl.setText("Torch LED /sys/class/leds/white:flash unavailable")

    def on_viewfinder_tap(self, _x: int, _y: int):
        if not self.cams:
            return
        dev = self.cams[self.cur_idx]["dev"]
        if not self.af_auto:
            self.af_auto = True
            self.btn_af.setText("AF AUTO")
            self.btn_af.setProperty("active", "true")
            self.btn_af.style().unpolish(self.btn_af)
            self.btn_af.style().polish(self.btn_af)
            self.lbl_focus.setText("AUTO")
        threading.Thread(
            target=lambda: (
                set_v4l2_ctrl(dev, "focus_automatic_continuous", 1),
                set_v4l2_ctrl(dev, "auto_focus_start", 1),
            ),
            daemon=True,
        ).start()
        self.status_lbl.setText("Autofocus scanning (one-shot AF)...")

    def toggle_af(self):
        self.af_auto = not self.af_auto
        self.btn_af.setText("AF AUTO" if self.af_auto else "MF MAN")
        self.btn_af.setProperty("active", "true" if self.af_auto else "false")
        self.btn_af.style().unpolish(self.btn_af)
        self.btn_af.style().polish(self.btn_af)
        if self.cams:
            dev = self.cams[self.cur_idx]["dev"]
            set_v4l2_ctrl(dev, "focus_automatic_continuous", 1 if self.af_auto else 0)
            if self.af_auto:
                set_v4l2_ctrl(dev, "auto_focus_start", 1)
            self.lbl_focus.setText("AUTO" if self.af_auto else str(self.focus_slider.value()))

    def on_focus_slider(self, val: int):
        if not self.cams:
            return
        if self.af_auto:
            self.af_auto = False
            self.btn_af.setText("MF MAN")
            self.btn_af.setProperty("active", "false")
            self.btn_af.style().unpolish(self.btn_af)
            self.btn_af.style().polish(self.btn_af)
            set_v4l2_ctrl(self.cams[self.cur_idx]["dev"], "focus_automatic_continuous", 0)
        self.lbl_focus.setText(str(val))
        set_v4l2_ctrl(self.cams[self.cur_idx]["dev"], "focus_absolute", val)

    def select_camera(self, idx: int):
        if idx < 0 or idx >= len(self.cams):
            return
        if self.rec_proc is not None:
            self.stop_record()
        self.cur_idx = idx
        for i, b in enumerate(self.lens_btns):
            b.setProperty("active", "true" if i == idx else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self.start_preview(self.cams[idx])

    def stop_preview(self):
        self.stream_stop.set()
        if self.stream_proc:
            try:
                self.stream_proc.kill()
                self.stream_proc.wait(timeout=1.0)
            except Exception:
                pass
            self.stream_proc = None

    def start_preview(self, cam):
        self.stop_preview()
        self.latest_frame = None
        with self._frame_lock:
            self._pending_frame = None
        self.vf.image = None
        self.vf.fps = 0.0
        self.stream_stop.clear()
        try:
            if os.path.exists(HIRES_SNAP):
                os.remove(HIRES_SNAP)
        except Exception:
            pass
        self.vf.status_text = f"Opening {cam['name']} ({cam['dev']})..."
        self.vf.update()
        t = threading.Thread(target=self._preview_worker, args=(cam,), daemon=True)
        t.start()

    def _preview_worker(self, cam):
        pw, ph = 360, 480
        rot = "transpose=1,hflip" if cam["role"] == "front" else "transpose=1"
        fc = (
            f"[0:v]{rot},split=2[p][h];"
            f"[p]fps=20,scale={pw}:{ph}:force_original_aspect_ratio=increase,crop={pw}:{ph},format=rgb24[pout];"
            f"[h]fps=2[hout]"
        )

        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "v4l2", "-input_format", "nv12", "-video_size", "1600x1200", "-framerate", "24",
            "-i", cam["dev"],
            "-filter_complex", fc,
            "-map", "[pout]", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
            "-map", "[hout]", "-f", "image2", "-update", "1", "-atomic_writing", "1", "-q:v", "2", HIRES_SNAP,
        ]
        frame_bytes = pw * ph * 3

        # Retry briefly if H10ISP is still releasing the previous camera channel
        for attempt in range(4):
            if self.stream_stop.is_set():
                return
            if attempt > 0:
                time.sleep(0.5)
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.stream_proc = proc
            except Exception as e:
                self.bridge.status_changed.emit(f"Failed to start ffmpeg: {e}")
                return

            frames = 0
            t0 = time.monotonic()
            fps = 0.0

            while not self.stream_stop.is_set():
                buf = proc.stdout.read(frame_bytes)
                if not buf or len(buf) < frame_bytes:
                    break
                frames += 1
                now = time.monotonic()
                if now - t0 >= 0.5:
                    fps = frames / (now - t0)
                    frames = 0
                    t0 = now
                img = QImage(buf, pw, ph, pw * 3, QImage.Format.Format_RGB888).copy()
                with self._frame_lock:
                    self._pending_frame = img
                    self._pending_fps = fps
                self.latest_frame = img

            if frames > 0 or self.stream_stop.is_set():
                break
            try:
                proc.kill()
                proc.wait(timeout=0.5)
            except Exception:
                pass

        err = ""
        try:
            err = proc.stderr.read().decode("utf-8", "ignore").strip()
        except Exception:
            pass
        if not self.stream_stop.is_set() and frames == 0:
            self.bridge.status_changed.emit(
                f"Stream stopped on {cam['dev']}" + (f": {err[:120]}" if err else "")
            )

    def pump_frame(self):
        with self._frame_lock:
            img = self._pending_frame
            fps = self._pending_fps
            self._pending_frame = None
        if img is not None:
            self.vf.set_frame(img, fps)

    def on_frame(self, img: QImage, fps: float):
        self.vf.set_frame(img, fps)

    def on_status(self, msg: str):
        self.vf.status_text = msg
        self.status_lbl.setText(msg)
        self.vf.update()

    def refresh_latest_thumb(self):
        photos = sorted(
            glob.glob(os.path.join(PIC_DIR, "*.jpg")) + glob.glob(os.path.join(PIC_DIR, "*.png")),
            key=os.path.getmtime,
            reverse=True,
        )
        if photos:
            pix = QPixmap(photos[0])
            if not pix.isNull():
                self.thumb_btn.setText("")
                self.thumb_btn.setIcon(
                    QIcon(pix.scaled(54, 46, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation))
                )
                return
        self.thumb_btn.setIcon(QIcon())
        self.thumb_btn.setText("GALLERY")

    def open_gallery(self):
        dlg = GalleryDialog(self)
        dlg.resize(self.size())
        dlg.exec()
        self.refresh_latest_thumb()

    def take_photo(self):
        img = None
        if os.path.exists(HIRES_SNAP):
            cand = QImage(HIRES_SNAP)
            if not cand.isNull():
                img = cand
        if img is None:
            img = self.latest_frame
        if img is None:
            self.status_lbl.setText("No live frame to capture yet")
            return
        self.vf.trigger_shutter_flash()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        role = self.cams[self.cur_idx]["role"] if self.cams else "cam"
        outp = os.path.join(PIC_DIR, f"IMG_{ts}_{role}.jpg")
        if self.vf.zoom > 1.01:
            iw, ih = img.width(), img.height()
            cw, ch = max(32, int(iw / self.vf.zoom)), max(32, int(ih / self.vf.zoom))
            img = img.copy((iw - cw) // 2, (ih - ch) // 2, cw, ch)
        img.save(outp, "JPG", 94)
        self.refresh_latest_thumb()
        self.status_lbl.setText(f"Saved {os.path.basename(outp)} ({img.width()}x{img.height()})")

    def toggle_record(self):
        if self.rec_proc is None:
            self.start_record()
        else:
            self.stop_record()

    def start_record(self):
        if not self.cams:
            self.status_lbl.setText("No camera to record")
            return
        cam = self.cams[self.cur_idx]
        self.stop_preview()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        outp = os.path.join(VID_DIR, f"VID_{ts}_{cam['role']}.mp4")
        rot = "transpose=1,hflip" if cam["role"] == "front" else "transpose=1"
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "v4l2", "-input_format", "nv12", "-video_size", "1920x1080", "-framerate", "30",
            "-i", cam["dev"],
            "-f", "pulse", "-i", "default",
            "-vf", f"{rot},format=yuv420p",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", outp,
        ]
        try:
            self.rec_proc = subprocess.Popen(cmd)
            self.rec_start = time.time()
            self.vf.rec_seconds = 0
            self.vf.status_text = f"RECORDING VIDEO + STEREO MIC...\n{os.path.basename(outp)}"
            self.btn_rec.setText("STOP")
            self.btn_rec.setProperty("recording", "true")
            self.btn_rec.style().unpolish(self.btn_rec)
            self.btn_rec.style().polish(self.btn_rec)
            self.status_lbl.setText(f"Recording {os.path.basename(outp)}")
        except Exception as e:
            self.status_lbl.setText(f"Record failed: {e}")

    def stop_record(self):
        if self.rec_proc:
            try:
                self.rec_proc.terminate()
                self.rec_proc.wait(timeout=4)
            except Exception:
                try:
                    self.rec_proc.kill()
                except Exception:
                    pass
            self.rec_proc = None
        self.rec_start = None
        self.vf.rec_seconds = -1
        self.btn_rec.setText("REC")
        self.btn_rec.setProperty("recording", "false")
        self.btn_rec.style().unpolish(self.btn_rec)
        self.btn_rec.style().polish(self.btn_rec)
        self.status_lbl.setText("Video saved to ~/Videos/iPhoneX-Cam")
        if self.cams:
            self.start_preview(self.cams[self.cur_idx])

    def force_exit(self):
        self.stream_stop.set()
        threading.Thread(target=lambda: set_torch_level(0), daemon=True).start()
        for proc in (self.rec_proc, self.stream_proc):
            if proc:
                try:
                    proc.kill()
                except Exception:
                    pass
        QApplication.instance().quit()
        threading.Timer(0.35, lambda: os._exit(0)).start()

    def closeEvent(self, event):
        self.force_exit()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    win = CameraProWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
