#!/usr/bin/env python3
"""
iPhone NetOps & Hardware Bench Console
Tab 1: LAN Topology & Top-50 TCP Service Inspector (ARP + Nmap)
Tab 2: Live Packet Flow Analyzer & PCAP Capture (TCP/UDP/TLS/DNS/ICMP)
Tab 3: Apple A11 6-Core CPU, NVMe & Hardware HEVC (AVD) Benchmark Lab
"""
import hashlib
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime

from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

CAP_DIR = os.path.expanduser("~/Captures")


def get_primary_iface_and_cidr():
    try:
        out = subprocess.check_output(["ip", "-4", "-o", "addr", "show", "scope", "global"], text=True, timeout=3)
        cands = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[1] != "lo":
                cands.append((parts[1], parts[3]))
        for iface, cidr in cands:
            if iface.startswith(("wld", "wlan", "en", "eth")):
                return iface, cidr
        if cands:
            return cands[0]
    except Exception:
        pass
    return "wld0", "192.168.1.0/24"


class NetBridge(QObject):
    hosts_ready = pyqtSignal(list, str)
    scan_log = pyqtSignal(str)
    pkt_line = pyqtSignal(str, str)
    bench_log = pyqtSignal(str)


class FlowBarWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.counts = {"TLS": 0, "TCP": 0, "UDP": 0, "DNS": 0, "ICMP": 0}
        self.rates = []
        self.setFixedHeight(110)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#080e1c"))
        p.setPen(QPen(QColor("#1e293b"), 1))
        p.drawRect(0, 0, w - 1, h - 1)

        total = max(1, sum(self.counts.values()))
        colors = {"TLS": "#22d3ee", "TCP": "#38bdf8", "UDP": "#a78bfa", "DNS": "#34d399", "ICMP": "#fbbf24"}
        x = 8
        bw = (w - 16) // 5
        p.setFont(QFont("JetBrainsMono Nerd Font", 8, QFont.Weight.Bold))
        for k, col in colors.items():
            cnt = self.counts[k]
            frac = cnt / total
            bar_h = max(4, int(frac * (h - 42)))
            p.fillRect(x + 4, h - 22 - bar_h, bw - 10, bar_h, QColor(col))
            p.setPen(QColor(col))
            p.drawText(x + 4, 15, f"{k}:{cnt}")
            p.setPen(QColor("#94a3b8"))
            p.drawText(x + 4, h - 6, f"{int(frac*100)}%")
            x += bw


class NetOpsWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("iPhone NetOps Console")
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #060a14; color: #e2e8f0; font-family: 'JetBrainsMono Nerd Font', monospace; }
            QPushButton {
                background: #111b30; color: #e2e8f0; border: 1px solid #1e3a5f;
                border-radius: 9px; padding: 8px 6px; font-weight: 700; font-size: 10px;
            }
            QPushButton:pressed { background: #0284c7; }
            QPushButton[active="true"] { background: #0284c7; border: 1px solid #38bdf8; color: #ffffff; }
            QListWidget, QPlainTextEdit {
                background: #0a1020; color: #e2e8f0; border: 1px solid #1e293b;
                border-radius: 8px; font-size: 10px;
            }
        """)

        os.makedirs(CAP_DIR, exist_ok=True)
        self.iface, self.cidr = get_primary_iface_and_cidr()
        self.sniffer_proc = None
        self.pcap_proc = None
        self.bridge = NetBridge()
        self.bridge.hosts_ready.connect(self.on_hosts)
        self.bridge.scan_log.connect(self.on_scan_log)
        self.bridge.pkt_line.connect(self.on_pkt)
        self.bridge.bench_log.connect(self.on_bench_log)

        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        t = QLabel(f"NETOPS // {self.iface} {self.cidr}")
        t.setStyleSheet("color:#22d3ee; font-size:11px; font-weight:800;")
        hdr.addWidget(t)
        hdr.addStretch()
        bx = QPushButton("✕ EXIT")
        bx.setMinimumSize(78, 38)
        bx.setStyleSheet("background:#7f1d1d; border:2px solid #f43f5e; color:#ffffff; font-size:12px; font-weight:800;")
        bx.clicked.connect(self.force_exit)
        hdr.addWidget(bx)
        lay.addLayout(hdr)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_lan_tab())
        self.stack.addWidget(self._build_flow_tab())
        self.stack.addWidget(self._build_bench_tab())
        lay.addWidget(self.stack, stretch=1)

        tabs = QHBoxLayout()
        self.tab_btns = []
        for idx, name in enumerate(["LAN && PORTS", "PACKET FLOW", "HW BENCH"]):
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, i=idx: self.switch_tab(i))
            tabs.addWidget(b)
            self.tab_btns.append(b)
        lay.addLayout(tabs)
        self.switch_tab(0)

    def _build_lan_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        r = QHBoxLayout()
        b_sw = QPushButton("⚡ LAN SWEEP")
        b_sw.clicked.connect(self.run_lan_sweep)
        b_pt = QPushButton("🔍 PORT SCAN SELECTED")
        b_pt.clicked.connect(self.run_port_scan)
        r.addWidget(b_sw)
        r.addWidget(b_pt)
        v.addLayout(r)

        self.lan_status = QLabel("Tap LAN SWEEP to discover hosts on active subnet")
        self.lan_status.setStyleSheet("color:#94a3b8; font-size:10px;")
        v.addWidget(self.lan_status)

        self.host_list = QListWidget()
        v.addWidget(self.host_list, stretch=1)

        self.scan_out = QPlainTextEdit()
        self.scan_out.setReadOnly(True)
        self.scan_out.setMaximumHeight(210)
        self.scan_out.setPlaceholderText("Service & banner output appears here...")
        v.addWidget(self.scan_out)
        return w

    def _build_flow_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        r = QHBoxLayout()
        self.btn_sniff = QPushButton("▶ START LIVE FLOW")
        self.btn_sniff.clicked.connect(self.toggle_sniffer)
        self.btn_pcap = QPushButton("💾 SAVE PCAP (15s)")
        self.btn_pcap.clicked.connect(self.capture_pcap)
        r.addWidget(self.btn_sniff)
        r.addWidget(self.btn_pcap)
        v.addLayout(r)

        self.flow_bar = FlowBarWidget()
        v.addWidget(self.flow_bar)

        self.pkt_out = QPlainTextEdit()
        self.pkt_out.setReadOnly(True)
        self.pkt_out.setMaximumBlockCount(150)
        v.addWidget(self.pkt_out, stretch=1)
        return w

    def _build_bench_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        r1 = QHBoxLayout()
        b_cpu = QPushButton("🔥 A11 6-CORE CPU")
        b_cpu.clicked.connect(self.bench_cpu)
        b_nvme = QPushButton("💾 NVME SPEED")
        b_nvme.clicked.connect(self.bench_nvme)
        r1.addWidget(b_cpu)
        r1.addWidget(b_nvme)
        v.addLayout(r1)

        b_avd = QPushButton("🎬 APPLE AVD HW HEVC 1080p TEST")
        b_avd.clicked.connect(self.bench_avd)
        v.addWidget(b_avd)

        self.bench_out = QPlainTextEdit()
        self.bench_out.setReadOnly(True)
        self.bench_out.setPlainText(
            "Apple A11 Bionic (T8015) Benchmark Lab\n"
            "• A11 6-Core CPU: Multi-threaded SHA-256 + math throughput\n"
            "• NVMe Speed: Real Apple ANS NVMe seq write/read\n"
            "• Apple AVD HEVC: Verifies VAAPI hardware HEVC decode on d22"
        )
        v.addWidget(self.bench_out, stretch=1)
        return w

    def switch_tab(self, idx: int):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.tab_btns):
            b.setProperty("active", "true" if i == idx else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def run_lan_sweep(self):
        self.iface, self.cidr = get_primary_iface_and_cidr()
        self.lan_status.setText(f"Scanning {self.cidr} via nmap...")
        def _work():
            try:
                out = subprocess.check_output(
                    ["sudo", "-n", "nmap", "-sn", "-T4", self.cidr],
                    stderr=subprocess.STDOUT, text=True, timeout=35,
                )
                hosts = []
                cur_ip = None
                cur_mac = ""
                for line in out.splitlines():
                    m = re.search(r"Nmap scan report for (.+)", line)
                    if m:
                        if cur_ip:
                            hosts.append(f"{cur_ip}  {cur_mac}".strip())
                        cur_ip = m.group(1)
                        cur_mac = ""
                    m2 = re.search(r"MAC Address: ([0-9A-F:]+)\s*\(([^)]+)\)", line)
                    if m2:
                        cur_mac = f"[{m2.group(2)[:18]}]"
                if cur_ip:
                    hosts.append(f"{cur_ip}  {cur_mac}".strip())
                self.bridge.hosts_ready.emit(hosts, f"Found {len(hosts)} live hosts on {self.cidr}")
            except Exception as e:
                self.bridge.hosts_ready.emit([], f"Sweep error: {e}")
        threading.Thread(target=_work, daemon=True).start()

    def on_hosts(self, hosts, msg):
        self.lan_status.setText(msg)
        self.host_list.clear()
        for h in hosts:
            self.host_list.addItem(h)

    def run_port_scan(self):
        item = self.host_list.currentItem()
        if not item:
            self.scan_out.setPlainText("Select a host from the list first.")
            return
        m = re.search(r"(\d+\.\d+\.\d+\.\d+)", item.text())
        if not m:
            return
        ip = m.group(1)
        self.scan_out.setPlainText(f"Running top-50 service fingerprint on {ip}...")
        def _work():
            try:
                out = subprocess.check_output(
                    ["sudo", "-n", "nmap", "-sT", "--top-ports", "50", "--open", "-T4", ip],
                    stderr=subprocess.STDOUT, text=True, timeout=35,
                )
                self.bridge.scan_log.emit(out)
            except Exception as e:
                self.bridge.scan_log.emit(f"Port scan error: {e}")
        threading.Thread(target=_work, daemon=True).start()

    def on_scan_log(self, txt):
        self.scan_out.setPlainText(txt)

    def toggle_sniffer(self):
        if self.sniffer_proc:
            self.stop_sniffer()
        else:
            self.start_sniffer()

    def start_sniffer(self):
        self.flow_bar.counts = {"TLS": 0, "TCP": 0, "UDP": 0, "DNS": 0, "ICMP": 0}
        self.pkt_out.clear()
        self.btn_sniff.setText("■ STOP LIVE FLOW")
        self.btn_sniff.setProperty("active", "true")
        self.btn_sniff.style().unpolish(self.btn_sniff)
        self.btn_sniff.style().polish(self.btn_sniff)

        def _work():
            try:
                self.sniffer_proc = subprocess.Popen(
                    ["sudo", "-n", "tcpdump", "-l", "-n", "-q", "-i", self.iface],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                )
                for line in self.sniffer_proc.stdout:
                    s = line.strip()
                    low = s.lower()
                    cat = "TCP"
                    if ".443 " in s or ".443:" in s:
                        cat = "TLS"
                    elif ".53 " in s or ".53:" in s or "domain" in low:
                        cat = "DNS"
                    elif "icmp" in low:
                        cat = "ICMP"
                    elif "udp" in low:
                        cat = "UDP"
                    self.bridge.pkt_line.emit(cat, s[:110])
            except Exception as e:
                self.bridge.pkt_line.emit("TCP", f"Sniffer error: {e}")
        threading.Thread(target=_work, daemon=True).start()

    def stop_sniffer(self):
        if self.sniffer_proc:
            try:
                self.sniffer_proc.terminate()
            except Exception:
                pass
            self.sniffer_proc = None
        self.btn_sniff.setText("▶ START LIVE FLOW")
        self.btn_sniff.setProperty("active", "false")
        self.btn_sniff.style().unpolish(self.btn_sniff)
        self.btn_sniff.style().polish(self.btn_sniff)

    def on_pkt(self, cat, line):
        if cat in self.flow_bar.counts:
            self.flow_bar.counts[cat] += 1
        self.flow_bar.update()
        self.pkt_out.appendPlainText(line)

    def capture_pcap(self):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        outp = os.path.join(CAP_DIR, f"cap_{ts}.pcap")
        self.pkt_out.appendPlainText(f"[PCAP] Capturing 15s on {self.iface} -> {outp}")
        def _work():
            try:
                subprocess.run(
                    ["sudo", "-n", "timeout", "15", "tcpdump", "-i", self.iface, "-w", outp],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                sz = os.path.getsize(outp) if os.path.exists(outp) else 0
                self.bridge.pkt_line.emit("TCP", f"[PCAP] Saved {os.path.basename(outp)} ({sz//1024} KB)")
            except Exception as e:
                self.bridge.pkt_line.emit("TCP", f"[PCAP] Error: {e}")
        threading.Thread(target=_work, daemon=True).start()

    def bench_cpu(self):
        self.bench_out.setPlainText("Running Apple A11 6-core SHA-256 benchmark...")
        def _work():
            ncpu = os.cpu_count() or 6
            block = b"A11-BIONIC-ARCH-LINUX" * 4096
            t0 = time.monotonic()
            totals = [0] * ncpu
            def _worker(idx):
                h = hashlib.sha256
                cnt = 0
                end = t0 + 2.5
                while time.monotonic() < end:
                    h(block).digest()
                    cnt += 1
                totals[idx] = cnt
            threads = [threading.Thread(target=_worker, args=(i,)) for i in range(ncpu)]
            for th in threads: th.start()
            for th in threads: th.join()
            dt = time.monotonic() - t0
            mb = (sum(totals) * len(block)) / (1024 * 1024)
            self.bridge.bench_log.emit(
                f"=== APPLE A11 ({ncpu}-CORE) SHA-256 BENCH ===\n"
                f"Elapsed    : {dt:.2f} s\n"
                f"Data hashed: {mb:.1f} MB\n"
                f"Throughput : {mb/dt:.1f} MB/s across {ncpu} threads"
            )
        threading.Thread(target=_work, daemon=True).start()

    def bench_nvme(self):
        self.bench_out.setPlainText("Running 128 MB Apple NVMe seq write/read test...")
        def _work():
            tmp = "/tmp/nvme_bench.bin"
            try:
                w = subprocess.check_output(
                    ["dd", "if=/dev/zero", f"of={tmp}", "bs=4M", "count=32", "oflag=dsync"],
                    stderr=subprocess.STDOUT, text=True, timeout=30,
                )
                r = subprocess.check_output(
                    ["dd", f"if={tmp}", "of=/dev/null", "bs=4M", "count=32"],
                    stderr=subprocess.STDOUT, text=True, timeout=30,
                )
                os.remove(tmp)
                self.bridge.bench_log.emit("=== APPLE ANS NVME BENCH (128 MB) ===\n[WRITE]\n" + w.strip() + "\n\n[READ]\n" + r.strip())
            except Exception as e:
                self.bridge.bench_log.emit(f"NVMe bench error: {e}")
        threading.Thread(target=_work, daemon=True).start()

    def bench_avd(self):
        self.bench_out.setPlainText("Generating 1080p HEVC sample & testing Apple AVD hardware decoder...")
        def _work():
            sample = "/tmp/hevc_test_1080p.mp4"
            lines = ["=== APPLE AVD HEVC HARDWARE DECODE TEST ==="]
            try:
                subprocess.run(
                    ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                     "-i", "testsrc2=size=1920x1080:rate=30:duration=3",
                     "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p", sample],
                    timeout=45, check=True,
                )
                t0 = time.monotonic()
                r_hw = subprocess.run(
                    ["ffmpeg", "-hide_banner", "-hwaccel", "vaapi", "-i", sample, "-f", "null", "-"],
                    capture_output=True, text=True, timeout=30,
                )
                t_hw = time.monotonic() - t0
                t1 = time.monotonic()
                subprocess.run(
                    ["ffmpeg", "-hide_banner", "-i", sample, "-f", "null", "-"],
                    capture_output=True, text=True, timeout=30,
                )
                t_sw = time.monotonic() - t1
                if r_hw.returncode == 0:
                    lines.append(f"AVD VAAPI 1080p30 (90 frames): {t_hw:.2f}s ({3.0/max(0.01,t_hw):.1f}x realtime) ✓")
                else:
                    lines.append("VAAPI unavailable (check libva/renderD*): " + r_hw.stderr.strip()[-120:])
                lines.append(f"Software CPU HEVC (90 frames): {t_sw:.2f}s ({3.0/max(0.01,t_sw):.1f}x realtime)")
                os.remove(sample)
            except Exception as e:
                lines.append(f"Test error: {e}")
            self.bridge.bench_log.emit("\n".join(lines))
        threading.Thread(target=_work, daemon=True).start()

    def on_bench_log(self, txt):
        self.bench_out.setPlainText(txt)

    def force_exit(self):
        if self.sniffer_proc:
            try:
                self.sniffer_proc.kill()
            except Exception:
                pass
            self.sniffer_proc = None
        QApplication.instance().quit()
        threading.Timer(0.3, lambda: os._exit(0)).start()

    def closeEvent(self, event):
        self.force_exit()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    win = NetOpsWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
