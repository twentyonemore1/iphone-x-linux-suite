#!/usr/bin/env python3
"""RF Wardriver — Native PyQt6 Wi-Fi Spectrum, BLE Polar Radar & Net Recon for iPhone X (Omarchy A)."""
import csv
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, QThread, pyqtSignal, QPointF, QRectF
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QBrush, QRadialGradient
from PyQt6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMainWindow, QPushButton, QScrollArea, QStackedWidget,
    QTextEdit, QVBoxLayout, QWidget,
)

# Compact built-in OUI prefix table (uppercase XX:XX:XX -> vendor)
OUI_DB = {
    "00:0D:97": "Tropos/ABB", "00:1A:2B": "Ayecom", "00:1B:63": "Apple",
    "00:25:00": "Apple", "00:50:56": "VMware", "04:18:D6": "Ubiquiti",
    "0C:80:63": "TP-Link", "10:DA:43": "Netgear", "14:CC:20": "TP-Link",
    "18:E8:29": "Ubiquiti", "20:DF:B9": "Google", "24:5A:4C": "Ubiquiti",
    "28:CF:E9": "Apple", "34:49:5B": "Spectrum/Sagem", "38:F9:D3": "Apple",
    "3C:A3:08": "LED/BLE IoT", "40:B0:76": "Asus", "44:D9:E7": "Ubiquiti",
    "48:22:54": "TP-Link", "50:C7:BF": "TP-Link", "54:07:7D": "Eero/Mesh",
    "56:07:7D": "Eero/Mesh", "5A:07:7D": "Eero/Mesh", "5C:F9:38": "Apple",
    "60:38:E0": "Belkin", "62:7F:54": "Asus/Mesh", "68:FF:7B": "TP-Link",
    "70:8B:CD": "Asus", "74:AC:B9": "Ubiquiti", "78:8A:20": "Ubiquiti",
    "7C:10:C9": "Asus", "80:2A:A8": "Ubiquiti", "84:D8:1B": "TP-Link",
    "8C:85:90": "Apple", "94:F6:D6": "Apple", "98:DA:C4": "TP-Link",
    "A0:36:BC": "Asus", "A4:83:E7": "Apple", "AC:84:C6": "TP-Link",
    "AC:F4:73": "BLE Device", "B0:BE:76": "TP-Link", "B4:CF:49": "Verizon/Arcadyan",
    "B4:FB:E4": "Ubiquiti", "B8:27:EB": "Raspberry Pi", "BA:7F:54": "Asus/Mesh",
    "BC:96:E5": "Sagemcom", "C0:25:E9": "TP-Link", "C8:7F:54": "Asus",
    "CC:40:D0": "Netgear", "D0:21:F9": "Ubiquiti", "D8:3A:DD": "Raspberry Pi",
    "DC:A6:32": "Raspberry Pi", "E0:63:DA": "Ubiquiti", "E4:5F:01": "Raspberry Pi",
    "EC:08:6B": "TP-Link", "F0:9F:C2": "Ubiquiti", "F4:12:FA": "Espressif IoT",
    "FC:EC:DA": "Ubiquiti", "2C:CF:67": "Raspberry Pi", "74:24:9F": "Starlink",
}


def lookup_vendor(mac: str) -> str:
    if not mac or len(mac) < 8:
        return "Unknown"
    m = mac.upper().replace("-", ":")
    prefix = m[:8]
    if prefix in OUI_DB:
        return OUI_DB[prefix]
    try:
        first_byte = int(prefix[:2], 16)
        if first_byte & 0x02:
            return "Randomized/Local"
    except ValueError:
        pass
    return "OUI " + prefix


def sig_to_dbm(sig: int) -> int:
    return int(-100 + (sig * 0.6))


class WifiScannerWorker(QThread):
    scanned = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self._running = True
        self._paused = False
        self._force = threading.Event()

    def set_paused(self, p: bool):
        self._paused = p

    def trigger_now(self):
        self._force.set()

    def stop(self):
        self._running = False
        self._force.set()

    def run(self):
        while self._running:
            if not self._paused:
                aps = self._scan_once()
                self.scanned.emit(aps)
            self._force.wait(timeout=4.5)
            self._force.clear()

    def _scan_once(self):
        try:
            out = subprocess.check_output(
                ["nmcli", "-t", "-e", "no", "-f", "SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY",
                 "dev", "wifi", "list", "--rescan", "yes"],
                stderr=subprocess.DEVNULL,
                timeout=8,
                text=True,
            )
        except Exception:
            try:
                out = subprocess.check_output(
                    ["nmcli", "-t", "-e", "no", "-f", "SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY",
                     "dev", "wifi", "list"],
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    text=True,
                )
            except Exception:
                return []

        aps = []
        for line in out.splitlines():
            if not line.strip():
                continue
            # BSSID contains 5 colons (AA:BB:CC:DD:EE:FF); parse from right
            # Fields: SSID : BSSID(6 octets) : CHAN : FREQ : SIGNAL : SECURITY
            m = re.match(
                r"^(.*):([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}):(\d+):(\d+\s*MHz):(\d+):(.*)$",
                line,
            )
            if not m:
                continue
            ssid, bssid, chan, freq, sig, sec = m.groups()
            ssid = ssid.strip()
            chan_i = int(chan)
            freq_i = int(freq.split()[0])
            sig_i = int(sig)
            sec = sec.strip() or "OPEN"
            band = "5G" if freq_i >= 4900 else "2.4G"
            aps.append({
                "ssid": ssid if ssid and ssid != "--" else "<HIDDEN>",
                "hidden": (not ssid or ssid == "--"),
                "bssid": bssid.upper(),
                "chan": chan_i,
                "freq": freq_i,
                "band": band,
                "signal": sig_i,
                "dbm": sig_to_dbm(sig_i),
                "security": sec,
                "vendor": lookup_vendor(bssid),
                "ts": time.time(),
            })
        aps.sort(key=lambda x: x["signal"], reverse=True)
        return aps


class BleScannerWorker(QThread):
    updated = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self._running = True
        self._paused = False
        self._proc = None

    def set_paused(self, p: bool):
        self._paused = p

    def stop(self):
        self._running = False
        if self._proc:
            try:
                self._proc.terminate()
            except Exception:
                pass

    def run(self):
        # Kick off bluetoothctl scan in background
        try:
            self._proc = subprocess.Popen(
                ["bluetoothctl"],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            if self._proc.stdin:
                self._proc.stdin.write("power on\nscan on\n")
                self._proc.stdin.flush()
        except Exception:
            self._proc = None

        while self._running:
            if not self._paused:
                devs = self._poll_devices()
                self.updated.emit(devs)
            for _ in range(25):
                if not self._running:
                    break
                time.sleep(0.1)

        if self._proc:
            try:
                if self._proc.stdin:
                    self._proc.stdin.write("scan off\nquit\n")
                    self._proc.stdin.flush()
                self._proc.terminate()
            except Exception:
                pass

    def _poll_devices(self):
        try:
            out = subprocess.check_output(
                ["bluetoothctl", "devices"],
                stderr=subprocess.DEVNULL,
                timeout=3,
                text=True,
            )
        except Exception:
            return []

        devices = []
        for line in out.splitlines():
            m = re.match(r"^Device\s+([0-9A-Fa-f:]{17})\s+(.*)$", line.strip())
            if not m:
                continue
            mac, name = m.group(1).upper(), m.group(2).strip()
            rssi = -88
            mfg = ""
            try:
                info = subprocess.check_output(
                    ["bluetoothctl", "info", mac],
                    stderr=subprocess.DEVNULL,
                    timeout=1.5,
                    text=True,
                )
                rm = re.search(r"RSSI:\s+0x[0-9a-fA-F]+\s+\((-?\d+)\)", info)
                if not rm:
                    rm = re.search(r"RSSI:\s+(-?\d+)", info)
                if rm:
                    rssi = int(rm.group(1))
                if "ManufacturerData Key: 0x004c" in info:
                    mfg = "Apple BLE"
                elif "ManufacturerData Key: 0x0006" in info:
                    mfg = "Microsoft"
                elif "ManufacturerData Key: 0x0075" in info:
                    mfg = "Samsung"
                elif "ManufacturerData Key: 0x00e0" in info:
                    mfg = "Google"
                elif "ManufacturerData Key: 0x0059" in info:
                    mfg = "Nordic/IoT"
            except Exception:
                pass

            if not mfg:
                mfg = lookup_vendor(mac)
            is_anon = name.replace("-", ":").upper() == mac
            label = f"{mfg} Beacon" if is_anon else name
            devices.append({
                "mac": mac,
                "name": label,
                "mfg": mfg,
                "rssi": rssi,
                "ts": time.time(),
            })
        devices.sort(key=lambda d: d["rssi"], reverse=True)
        return devices


class SpectrumWidget(QWidget):
    """Live 2.4 GHz + 5 GHz Wi-Fi RF Channel Spectrum Visualizer."""

    def __init__(self):
        super().__init__()
        self.aps = []
        self.phase = 0.0
        self.setMinimumHeight(175)
        self.setMaximumHeight(200)

    def set_aps(self, aps):
        self.aps = aps
        self.update()

    def tick(self):
        self.phase += 0.09
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        p.fillRect(0, 0, w, h, QColor("#060a14"))
        p.setPen(QPen(QColor("#1a2942"), 1))
        p.drawRoundedRect(1, 1, w - 2, h - 2, 12, 12)

        mid = h // 2
        # Grid lines
        p.setPen(QPen(QColor(26, 45, 74, 130), 1, Qt.PenStyle.DotLine))
        p.drawLine(10, mid, w - 10, mid)
        for frac in (0.25, 0.75):
            y = int(h * frac)
            p.drawLine(10, y, w - 10, y)

        font_sm = QFont("JetBrainsMono Nerd Font", 8)
        p.setFont(font_sm)
        p.setPen(QColor("#38e8ff"))
        p.drawText(12, 16, "2.4 GHz SPECTRUM (CH 1 - 14)")
        p.setPen(QColor("#ff4fd8"))
        p.drawText(12, mid + 16, "5 GHz SPECTRUM (CH 36 - 165)")

        # Plot 2.4 GHz (top half: y from mid-12 up to 24)
        self._draw_band(p, [a for a in self.aps if a["band"] == "2.4G"], 1, 14, 24, mid - 12, w)
        # Plot 5 GHz (bottom half: y from h-12 up to mid+24)
        self._draw_band(p, [a for a in self.aps if a["band"] == "5G"], 36, 165, mid + 24, h - 14, w)
        p.end()

    def _draw_band(self, p, aps, ch_min, ch_max, y_top, y_bot, w):
        pad_x = 18
        span_x = max(1, w - 2 * pad_x)
        span_y = max(10, y_bot - y_top)

        # Baseline
        p.setPen(QPen(QColor("#1e314f"), 1))
        p.drawLine(pad_x, y_bot, w - pad_x, y_bot)

        for idx, ap in enumerate(aps[:16]):
            ch = max(ch_min, min(ch_max, ap["chan"]))
            cx = pad_x + ((ch - ch_min) / max(1, (ch_max - ch_min))) * span_x
            amp = (ap["signal"] / 100.0) * span_y * (0.94 + 0.06 * math.sin(self.phase + idx))
            bw = span_x * (0.09 if ch_max <= 14 else 0.045)

            if ap["security"] == "OPEN":
                col = QColor("#ff4466")
            elif "WPA3" in ap["security"]:
                col = QColor("#38e8ff")
            elif ap["hidden"]:
                col = QColor("#ffbe3d")
            else:
                col = QColor("#00ff88")

            fill = QColor(col.red(), col.green(), col.blue(), 42)
            pen = QPen(col, 2)
            p.setPen(pen)

            pts = []
            steps = 22
            for i in range(steps + 1):
                t = (i / steps) * 2.0 - 1.0  # -1..1
                x = cx + t * bw
                y = y_bot - amp * math.exp(-3.4 * t * t)
                pts.append(QPointF(x, y))

            # Draw curve + subtle vertical peak stem
            for i in range(len(pts) - 1):
                p.drawLine(pts[i], pts[i + 1])

            # Fill under bell softly with vertical strokes
            p.setPen(QPen(fill, 2))
            for pt in pts[2:-2:2]:
                p.drawLine(QPointF(pt.x(), pt.y()), QPointF(pt.x(), y_bot))

            # Label top strongest APs
            if idx < 4:
                p.setPen(col)
                lbl = ap["ssid"][:10]
                p.drawText(int(cx - 24), max(y_top + 8, int(y_bot - amp - 3)), lbl)


class BleRadarWidget(QWidget):
    """Animated Green Sweeping Polar Radar for Live BLE/BT Proximity."""

    def __init__(self):
        super().__init__()
        self.devices = []
        self.angle = 0.0
        self.setMinimumHeight(220)
        self.setMaximumHeight(250)

    def set_devices(self, devs):
        self.devices = devs
        self.update()

    def tick(self):
        self.angle = (self.angle + 4.5) % 360.0
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#040a07"))
        p.setPen(QPen(QColor("#123824"), 1))
        p.drawRoundedRect(1, 1, w - 2, h - 2, 12, 12)

        cx, cy = w / 2.0, h / 2.0
        R = min(w, h) * 0.43

        # Concentric rings
        for frac, lbl in ((0.33, "-55"), (0.66, "-75"), (1.0, "-95dBm")):
            r = R * frac
            p.setPen(QPen(QColor(0, 255, 136, 55), 1))
            p.drawEllipse(QPointF(cx, cy), r, r)
            p.setPen(QColor(0, 255, 136, 120))
            p.setFont(QFont("JetBrainsMono Nerd Font", 7))
            p.drawText(int(cx + 4), int(cy - r + 10), lbl)

        # Crosshairs
        p.setPen(QPen(QColor(0, 255, 136, 40), 1))
        p.drawLine(QPointF(cx - R, cy), QPointF(cx + R, cy))
        p.drawLine(QPointF(cx, cy - R), QPointF(cx, cy + R))

        # Sweep trail (pie sector)
        for step in range(18):
            a = math.radians(self.angle - step * 2.2)
            alpha = int(110 * (1.0 - step / 18.0))
            p.setPen(QPen(QColor(0, 255, 136, alpha), 2))
            p.drawLine(QPointF(cx, cy), QPointF(cx + math.cos(a) * R, cy + math.sin(a) * R))

        # Blips
        p.setFont(QFont("JetBrainsMono Nerd Font", 7))
        for d in self.devices[:24]:
            hval = int(hashlib.md5(d["mac"].encode()).hexdigest()[:4], 16)
            deg = (hval % 360)
            rad = math.radians(deg)
            # RSSI -35 (center) .. -100 (edge)
            norm = max(0.12, min(0.95, (-d["rssi"] - 35.0) / 65.0))
            bx = cx + math.cos(rad) * R * norm
            by = cy + math.sin(rad) * R * norm

            diff = (self.angle - deg) % 360.0
            glow = max(0.35, 1.0 - diff / 140.0)
            col = QColor("#38e8ff") if "Apple" in d["mfg"] else QColor("#00ff88")
            p.setBrush(QBrush(QColor(col.red(), col.green(), col.blue(), int(255 * glow))))
            p.setPen(Qt.PenStyle.NoPen)
            r_dot = 5.5 if glow > 0.7 else 3.8
            p.drawEllipse(QPointF(bx, by), r_dot, r_dot)

            if norm < 0.72 or glow > 0.75:
                p.setPen(QColor(col.red(), col.green(), col.blue(), int(230 * glow)))
                p.drawText(int(bx + 7), int(by + 3), d["name"][:11])

        # Center dot
        p.setBrush(QBrush(QColor("#00ff88")))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), 3.5, 3.5)

        p.setPen(QColor("#00ff88"))
        p.setFont(QFont("JetBrainsMono Nerd Font", 8))
        p.drawText(10, 16, f"BLE/BT POLAR RADAR · {len(self.devices)} LIVE")
        p.end()


class NetReconWorker(QThread):
    result = pyqtSignal(str, list)

    def __init__(self, mode="sweep", target=""):
        super().__init__()
        self.mode = mode
        self.target = target

    def run(self):
        if self.mode == "sweep":
            self._do_sweep()
        elif self.mode == "ports":
            self._do_ports()

    def _detect_subnet(self):
        try:
            out = subprocess.check_output(["ip", "-4", "-o", "addr", "show"], text=True, timeout=3)
            for iface in ("wld0", "wlan0", "usb0"):
                for line in out.splitlines():
                    if f" {iface} " in line:
                        m = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+/\d+)", line)
                        if m:
                            return iface, m.group(1)
        except Exception:
            pass
        return "usb0", "172.16.42.1/30"

    def _do_sweep(self):
        iface, cidr = self._detect_subnet()
        hosts = []
        lines = [f"[*] Interface: {iface}  Subnet: {cidr}"]
        try:
            cmd = ["sudo", "-n", "nmap", "-sn", "-T4", cidr]
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
            out = p.stdout if p.returncode == 0 else subprocess.check_output(
                ["nmap", "-sn", "-T4", cidr], text=True, stderr=subprocess.STDOUT, timeout=25
            )
            cur_ip = None
            cur_host = ""
            cur_mac = ""
            for ln in out.splitlines():
                m = re.search(r"Nmap scan report for (.+?) \((\d+\.\d+\.\d+\.\d+)\)", ln)
                if m:
                    if cur_ip:
                        hosts.append((cur_ip, cur_host, cur_mac))
                    cur_host, cur_ip, cur_mac = m.group(1), m.group(2), ""
                else:
                    m2 = re.search(r"Nmap scan report for (\d+\.\d+\.\d+\.\d+)", ln)
                    if m2:
                        if cur_ip:
                            hosts.append((cur_ip, cur_host, cur_mac))
                        cur_ip, cur_host, cur_mac = m2.group(1), "", ""
                mm = re.search(r"MAC Address:\s+([0-9A-Fa-f:]{17})\s+\((.+)\)", ln)
                if mm:
                    cur_mac = f"{mm.group(1)} ({mm.group(2)})"
            if cur_ip:
                hosts.append((cur_ip, cur_host, cur_mac))
            lines.append(f"[+] Found {len(hosts)} live hosts:")
            for ip, hname, mac in hosts:
                lines.append(f"  {ip}  {hname}  {mac}".strip())
        except Exception as e:
            lines.append(f"[!] Sweep error: {e}")
        self.result.emit("\n".join(lines), hosts)

    def _do_ports(self):
        if not self.target:
            return
        lines = [f"[*] Fast port scan: nmap -F --open {self.target}"]
        try:
            out = subprocess.check_output(
                ["nmap", "-F", "--open", "-T4", self.target],
                text=True, stderr=subprocess.STDOUT, timeout=30,
            )
            for ln in out.splitlines():
                if any(k in ln for k in ("open", "Nmap scan", "Host is", "MAC Address", "done:")):
                    lines.append(ln)
        except Exception as e:
            lines.append(f"[!] Port scan error: {e}")
        self.result.emit("\n".join(lines), [])


class WardriverWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RF Wardriver")
        self.unique_aps = {}
        self.unique_ble = {}
        self.latest_aps = []
        self.latest_ble = []
        self.selected_ip = ""

        self.setStyleSheet("""
            QMainWindow, QWidget { background-color: #04070d; color: #e6f2ff; font-family: 'JetBrainsMono Nerd Font', monospace; }
            QPushButton {
                background-color: #0e1628; color: #d8ebff; border: 1px solid #1e3254;
                border-radius: 10px; padding: 10px 6px; font-weight: bold; font-size: 11px;
            }
            QPushButton:pressed { background-color: #193052; }
            QPushButton#exitBtn { background-color: #2a0d18; border-color: #ff4466; color: #ff6680; padding: 5px 10px; }
            QPushButton#tabActive { background-color: #0b2b28; border-color: #00ff88; color: #00ff88; }
            QPushButton#actionGreen { background-color: #08291d; border-color: #00ff88; color: #00ff88; }
            QPushButton#actionCyan { background-color: #082436; border-color: #38e8ff; color: #38e8ff; }
            QPushButton#actionMag { background-color: #2c0c2a; border-color: #ff4fd8; color: #ff4fd8; }
            QListWidget {
                background-color: #070c17; border: 1px solid #1a2942; border-radius: 10px;
                padding: 4px; font-size: 10px; outline: none;
            }
            QListWidget::item {
                padding: 7px 6px; border-bottom: 1px solid #121e33; border-radius: 6px;
            }
            QListWidget::item:selected { background-color: #122845; color: #38e8ff; }
            QTextEdit {
                background-color: #050911; border: 1px solid #1a2942; border-radius: 10px;
                color: #5bff95; font-size: 11px; padding: 8px;
            }
        """)

        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(10, 8, 10, 10)
        main.setSpacing(8)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("RF WARDRIVER // A11")
        title.setStyleSheet("font-size: 14px; font-weight: 800; color: #00ff88;")
        self.status_lbl = QLabel("SCANNING")
        self.status_lbl.setStyleSheet(
            "font-size: 10px; color: #38e8ff; background: #0a1f30; border: 1px solid #38e8ff; "
            "border-radius: 8px; padding: 3px 7px;"
        )
        exit_btn = QPushButton("✕")
        exit_btn.setObjectName("exitBtn")
        exit_btn.setFixedSize(38, 32)
        exit_btn.clicked.connect(self.close)
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self.status_lbl)
        hdr.addWidget(exit_btn)
        main.addLayout(hdr)

        # Stacked views
        self.stack = QStackedWidget()
        main.addWidget(self.stack, 1)

        self._build_wifi_tab()
        self._build_ble_tab()
        self._build_recon_tab()

        # Bottom nav tabs
        nav = QHBoxLayout()
        nav.setSpacing(6)
        self.tab_btns = []
        for idx, label in enumerate(("WI-FI RADAR", "BLE RADAR", "NET RECON")):
            b = QPushButton(label)
            b.clicked.connect(lambda checked=False, i=idx: self.switch_tab(i))
            nav.addWidget(b)
            self.tab_btns.append(b)
        main.addLayout(nav)
        self.switch_tab(0)

        # Workers & animation timer
        self.wifi_worker = WifiScannerWorker()
        self.wifi_worker.scanned.connect(self.on_wifi_scanned)
        self.wifi_worker.start()

        self.ble_worker = BleScannerWorker()
        self.ble_worker.updated.connect(self.on_ble_updated)
        self.ble_worker.start()

        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._on_anim)
        self.anim_timer.start(45)

    def _build_wifi_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)

        # Stats strip
        self.wifi_stats = QLabel("LIVE: 0  |  UNIQUE: 0  |  HIDDEN: 0  |  5GHz: 0")
        self.wifi_stats.setStyleSheet(
            "background: #0b1222; border: 1px solid #1a2942; border-radius: 8px; "
            "padding: 7px 10px; font-size: 11px; color: #38e8ff; font-weight: bold;"
        )
        lay.addWidget(self.wifi_stats)

        self.spectrum = SpectrumWidget()
        lay.addWidget(self.spectrum)

        self.wifi_list = QListWidget()
        lay.addWidget(self.wifi_list, 1)

        bar = QHBoxLayout()
        btn_scan = QPushButton("Rescan Now")
        btn_scan.setObjectName("actionGreen")
        btn_scan.clicked.connect(lambda: self.wifi_worker.trigger_now())

        btn_log = QPushButton("Save Wardrive CSV")
        btn_log.setObjectName("actionCyan")
        btn_log.clicked.connect(self.save_wardrive_log)

        btn_wave = QPushButton("Wavemon")
        btn_wave.setObjectName("actionMag")
        btn_wave.clicked.connect(self.launch_wavemon)

        bar.addWidget(btn_scan)
        bar.addWidget(btn_log)
        bar.addWidget(btn_wave)
        lay.addLayout(bar)
        self.stack.addWidget(w)

    def _build_ble_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)

        self.ble_stats = QLabel("LIVE BLE/BT: 0  |  UNIQUE SEEN: 0")
        self.ble_stats.setStyleSheet(
            "background: #071911; border: 1px solid #12422b; border-radius: 8px; "
            "padding: 7px 10px; font-size: 11px; color: #00ff88; font-weight: bold;"
        )
        lay.addWidget(self.ble_stats)

        self.ble_radar = BleRadarWidget()
        lay.addWidget(self.ble_radar)

        self.ble_list = QListWidget()
        lay.addWidget(self.ble_list, 1)

        bar = QHBoxLayout()
        self.btn_ble_pause = QPushButton("Pause Radar")
        self.btn_ble_pause.setObjectName("actionGreen")
        self.btn_ble_pause.clicked.connect(self.toggle_ble_pause)
        btn_ble_save = QPushButton("Export BLE Log")
        btn_ble_save.setObjectName("actionCyan")
        btn_ble_save.clicked.connect(self.save_ble_log)
        bar.addWidget(self.btn_ble_pause)
        bar.addWidget(btn_ble_save)
        lay.addLayout(bar)
        self.stack.addWidget(w)

    def _build_recon_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)

        self.net_info = QLabel("Checking interfaces...")
        self.net_info.setStyleSheet(
            "background: #0b1222; border: 1px solid #1a2942; border-radius: 8px; "
            "padding: 8px 10px; font-size: 11px; color: #ffbe3d;"
        )
        lay.addWidget(self.net_info)

        bar = QHBoxLayout()
        btn_sweep = QPushButton("Nmap LAN Sweep")
        btn_sweep.setObjectName("actionGreen")
        btn_sweep.clicked.connect(self.run_lan_sweep)

        btn_ports = QPushButton("Port Scan Host")
        btn_ports.setObjectName("actionCyan")
        btn_ports.clicked.connect(self.run_port_scan)

        btn_sniff = QPushButton("Packet Sniffer")
        btn_sniff.setObjectName("actionMag")
        btn_sniff.clicked.connect(self.launch_sniffer)

        bar.addWidget(btn_sweep)
        bar.addWidget(btn_ports)
        bar.addWidget(btn_sniff)
        lay.addLayout(bar)

        self.host_list = QListWidget()
        self.host_list.setMaximumHeight(165)
        self.host_list.itemClicked.connect(self.on_host_clicked)
        lay.addWidget(self.host_list)

        self.recon_out = QTextEdit()
        self.recon_out.setReadOnly(True)
        self.recon_out.setPlainText(
            "Ready for recon.\n"
            "Tap 'Nmap LAN Sweep' to discover hosts on Wi-Fi or USB.\n"
            "Tap any discovered host, then tap 'Port Scan Host'.\n"
            "Tap 'Packet Sniffer' for live tcpdump traffic capture."
        )
        lay.addWidget(self.recon_out, 1)
        self.stack.addWidget(w)
        self._refresh_net_info()

    def _refresh_net_info(self):
        try:
            out = subprocess.check_output(["ip", "-4", "-br", "addr"], text=True, timeout=2)
            parts = [ln.strip() for ln in out.splitlines() if not ln.startswith("lo ")]
            self.net_info.setText("\n".join(parts) if parts else "No IPv4 link active")
        except Exception:
            self.net_info.setText("Interfaces unavailable")

    def switch_tab(self, idx):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.tab_btns):
            b.setObjectName("tabActive" if i == idx else "")
            b.style().unpolish(b)
            b.style().polish(b)
        if idx == 2:
            self._refresh_net_info()

    def _on_anim(self):
        cur = self.stack.currentIndex()
        if cur == 0:
            self.spectrum.tick()
        elif cur == 1:
            self.ble_radar.tick()

    def on_wifi_scanned(self, aps):
        self.latest_aps = aps
        for ap in aps:
            self.unique_aps[ap["bssid"]] = ap
        hidden = sum(1 for a in aps if a["hidden"])
        ghz5 = sum(1 for a in aps if a["band"] == "5G")
        self.wifi_stats.setText(
            f"LIVE: {len(aps)}  |  UNIQUE: {len(self.unique_aps)}  |  HIDDEN: {hidden}  |  5GHz: {ghz5}"
        )
        self.spectrum.set_aps(aps)
        self.wifi_list.clear()
        for ap in aps:
            bars = "█" * max(1, ap["signal"] // 20) + "░" * (5 - max(1, ap["signal"] // 20))
            line1 = f"{ap['ssid']:<20} {bars} {ap['dbm']}dBm"
            line2 = f"CH {ap['chan']:<3} {ap['band']:<4} {ap['security']:<10} {ap['bssid']} ({ap['vendor']})"
            item = QListWidgetItem(f"{line1}\n{line2}")
            if ap["security"] == "OPEN":
                item.setForeground(QColor("#ff5577"))
            elif "WPA3" in ap["security"]:
                item.setForeground(QColor("#38e8ff"))
            elif ap["hidden"]:
                item.setForeground(QColor("#ffbe3d"))
            else:
                item.setForeground(QColor("#b8ffd6"))
            self.wifi_list.addItem(item)

    def on_ble_updated(self, devs):
        self.latest_ble = devs
        for d in devs:
            self.unique_ble[d["mac"]] = d
        self.ble_stats.setText(f"LIVE BLE/BT: {len(devs)}  |  UNIQUE SEEN: {len(self.unique_ble)}")
        self.ble_radar.set_devices(devs)
        self.ble_list.clear()
        for d in devs:
            prox = "NEAR" if d["rssi"] > -62 else ("MID " if d["rssi"] > -80 else "FAR ")
            item = QListWidgetItem(f"{d['name']:<22} {d['rssi']:>4} dBm [{prox}]\n{d['mac']}  ·  {d['mfg']}")
            item.setForeground(QColor("#38e8ff") if "Apple" in d["mfg"] else QColor("#5bff95"))
            self.ble_list.addItem(item)

    def toggle_ble_pause(self):
        paused = self.btn_ble_pause.text() == "Pause Radar"
        self.ble_worker.set_paused(paused)
        self.btn_ble_pause.setText("Resume Radar" if paused else "Pause Radar")

    def save_wardrive_log(self):
        out_dir = Path.home() / "wardrives"
        out_dir.mkdir(exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        csv_path = out_dir / f"wifi-{ts}.csv"
        with open(csv_path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["MAC", "SSID", "AuthMode", "Channel", "FreqMHz", "RSSI", "Vendor", "Timestamp"])
            for ap in self.unique_aps.values():
                w.writerow([ap["bssid"], ap["ssid"], ap["security"], ap["chan"], ap["freq"], ap["dbm"], ap["vendor"], ts])
        self.status_lbl.setText(f"SAVED {len(self.unique_aps)} APs")

    def save_ble_log(self):
        out_dir = Path.home() / "wardrives"
        out_dir.mkdir(exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        jpath = out_dir / f"ble-{ts}.json"
        jpath.write_text(json.dumps(list(self.unique_ble.values()), indent=2))
        self.status_lbl.setText(f"SAVED {len(self.unique_ble)} BLE")

    def launch_wavemon(self):
        subprocess.Popen(["foot", "-e", "wavemon"], start_new_session=True)

    def launch_sniffer(self):
        subprocess.Popen(
            ["foot", "-e", "bash", "-c",
             "echo '=== LIVE PACKET SNIFFER (tcpdump) ==='; sudo -n tcpdump -nn -l -i any -c 200 2>&1 || tcpdump -nn -l; read -n 1 -p 'Done'"],
            start_new_session=True,
        )

    def run_lan_sweep(self):
        self.recon_out.setPlainText("[*] Running nmap host discovery sweep...")
        self.status_lbl.setText("SWEEPING")
        self._recon_worker = NetReconWorker("sweep")
        self._recon_worker.result.connect(self.on_sweep_done)
        self._recon_worker.start()

    def on_sweep_done(self, text, hosts):
        self.status_lbl.setText("SCANNING")
        self.recon_out.setPlainText(text)
        self.host_list.clear()
        for ip, hname, mac in hosts:
            it = QListWidgetItem(f"{ip}  {hname}  {mac}".strip())
            it.setData(Qt.ItemDataRole.UserRole, ip)
            self.host_list.addItem(it)
        if hosts:
            self.selected_ip = hosts[0][0]

    def on_host_clicked(self, item):
        self.selected_ip = item.data(Qt.ItemDataRole.UserRole) or ""
        self.status_lbl.setText(f"TGT {self.selected_ip}")

    def run_port_scan(self):
        if not self.selected_ip:
            self.recon_out.setPlainText("[!] Run 'Nmap LAN Sweep' first and tap a target host.")
            return
        self.recon_out.setPlainText(f"[*] Port scanning {self.selected_ip}...")
        self.status_lbl.setText("PORT SCAN")
        self._port_worker = NetReconWorker("ports", self.selected_ip)
        self._port_worker.result.connect(lambda txt, _: (self.recon_out.setPlainText(txt), self.status_lbl.setText("SCANNING")))
        self._port_worker.start()

    def closeEvent(self, ev):
        self.wifi_worker.stop()
        self.ble_worker.stop()
        super().closeEvent(ev)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("RF Wardriver")
    win = WardriverWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
