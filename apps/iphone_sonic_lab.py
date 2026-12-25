#!/usr/bin/env python3
"""
iPhone Sonic Lab — Real-Time Audio Spectrum Analyzer, Pocket Synth & Bass Radio Deck
Built for Apple iPhone X native stereo speakers (CS35L26 + AOP SPUApp) & 4ch internal mics.
"""
import math
import os
import struct
import subprocess
import sys
import threading
import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

try:
    import numpy as np
    HAS_NP = True
except ImportError:
    HAS_NP = False

STATIONS = [
    ("Bassdrive", "Worldwide Drum & Bass · Live DJs", "https://ice.bassdrive.net/stream", "#38bdf8"),
    ("DNB Radio", "24/7 Live DJ Mixes · All DnB", "https://azura.drmnbss.org/listen/dnbradio/radio.mp3", "#a78bfa"),
    ("Dub Step Beyond", "SomaFM · Deep Dub & Bass", "https://ice6.somafm.com/dubstep-128-mp3", "#34d399"),
    ("Sub FM", "UK Bass · Dubstep & Garage", "https://fmsub.radioca.st/stream", "#fbbf24"),
    ("UK Bass Radio", "DnB · Garage · Bass Music", "https://www.ukbassradio.com/stream", "#fb7185"),
]

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def freq_to_note(freq: float) -> str:
    if freq < 35 or freq > 6000:
        return "--"
    midi = int(round(69 + 12 * math.log2(freq / 440.0)))
    name = NOTE_NAMES[midi % 12]
    octv = (midi // 12) - 1
    return f"{name}{octv}"


def play_pcm_async(pcm_bytes: bytes, rate: int = 48000, channels: int = 2):
    """Fire-and-forget low-latency stereo PCM playback via pw-play / aplay."""
    def _run():
        cmds = [
            ["pw-play", "--raw", "--rate", str(rate), "--channels", str(channels), "--format", "s16", "-"],
            ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(rate), "-c", str(channels)],
        ]
        for cmd in cmds:
            try:
                p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                p.communicate(pcm_bytes, timeout=4)
                return
            except FileNotFoundError:
                continue
            except Exception:
                return
    threading.Thread(target=_run, daemon=True).start()


def synth_note_pcm(freq: float, dur: float = 0.32, wave: str = "saw", pan: float = 0.0, rate: int = 48000) -> bytes:
    """Synthesize crisp 48kHz stereo S16LE note with soft ADSR envelope."""
    n = int(rate * dur)
    l_gain = math.sqrt(max(0.0, 0.5 * (1.0 - pan)))
    r_gain = math.sqrt(max(0.0, 0.5 * (1.0 + pan)))
    out = bytearray(n * 4)
    phase = 0.0
    inc = 2.0 * math.pi * freq / rate
    atk = max(1, int(rate * 0.012))
    rel = max(1, int(rate * 0.14))
    for i in range(n):
        if i < atk:
            env = i / atk
        elif i > n - rel:
            env = max(0.0, (n - i) / rel)
        else:
            env = 1.0
        if wave == "sine":
            s = math.sin(phase)
        elif wave == "square":
            s = 0.7 if math.sin(phase) >= 0 else -0.7
        elif wave == "fm":
            s = math.sin(phase + 2.2 * math.sin(phase * 2.0) * env)
        else:  # warm saw
            frac = (phase / (2.0 * math.pi)) % 1.0
            s = 0.75 * (2.0 * frac - 1.0) + 0.25 * math.sin(phase)
        val = s * env * 22000.0
        lv = max(-32767, min(32767, int(val * l_gain)))
        rv = max(-32767, min(32767, int(val * r_gain)))
        struct.pack_into("<hh", out, i * 4, lv, rv)
        phase += inc
    return bytes(out)


def synth_drum_pcm(kind: str, rate: int = 48000) -> bytes:
    """Synthesize punchy DnB drums (808 kick, snare, hat, reese bass)."""
    dur = 0.28 if kind != "reese" else 0.55
    n = int(rate * dur)
    out = bytearray(n * 4)
    seed = 1234567
    phase = 0.0
    p2 = 0.0
    for i in range(n):
        t = i / rate
        seed = (1103515245 * seed + 12345) & 0x7fffffff
        noise = (seed / 0x3fffffff) - 1.0
        if kind == "kick":
            f = 48.0 + 135.0 * math.exp(-t * 28.0)
            phase += 2.0 * math.pi * f / rate
            s = math.tanh(1.8 * math.sin(phase)) * math.exp(-t * 9.0)
        elif kind == "snare":
            f = 185.0 + 90.0 * math.exp(-t * 35.0)
            phase += 2.0 * math.pi * f / rate
            s = (0.55 * math.sin(phase) * math.exp(-t * 16.0) + 0.65 * noise * math.exp(-t * 14.0))
        elif kind == "hat":
            s = noise * math.exp(-t * 42.0) * 0.65
        else:  # reese bass
            phase += 2.0 * math.pi * 55.0 / rate
            p2 += 2.0 * math.pi * 55.9 / rate
            s1 = 2.0 * ((phase / (2.0 * math.pi)) % 1.0) - 1.0
            s2 = 2.0 * ((p2 / (2.0 * math.pi)) % 1.0) - 1.0
            env = min(1.0, t / 0.02) * math.exp(-t * 2.2)
            s = math.tanh(1.4 * (s1 + s2)) * 0.55 * env
        v = max(-32767, min(32767, int(s * 24000.0)))
        struct.pack_into("<hh", out, i * 4, v, v)
    return bytes(out)


class AudioBridge(QObject):
    spectrum_ready = pyqtSignal(list, list, float, float)


class SpectrumWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.bars = [0.05] * 28
        self.peaks = [0.05] * 28
        self.wave = [0.0] * 128
        self.db = -60.0
        self.peak_hz = 0.0
        self.setMinimumHeight(340)

    def update_data(self, bars, wave, db, peak_hz):
        self.bars = bars
        for i in range(min(len(bars), len(self.peaks))):
            self.peaks[i] = max(bars[i], self.peaks[i] * 0.91)
        self.wave = wave
        self.db = db
        self.peak_hz = peak_hz
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#060a14"))

        # Top oscilloscope region
        osc_h = int(h * 0.34)
        p.fillRect(6, 6, w - 12, osc_h, QColor("#0b1222"))
        p.setPen(QPen(QColor("#1e293b"), 1))
        p.drawLine(6, 6 + osc_h // 2, w - 6, 6 + osc_h // 2)

        if len(self.wave) > 2:
            p.setPen(QPen(QColor("#38bdf8"), 2))
            step = (w - 20) / (len(self.wave) - 1)
            mid = 6 + osc_h // 2
            amp = osc_h * 0.42
            for i in range(len(self.wave) - 1):
                x1 = int(10 + i * step)
                y1 = int(mid - self.wave[i] * amp)
                x2 = int(10 + (i + 1) * step)
                y2 = int(mid - self.wave[i + 1] * amp)
                p.drawLine(x1, y1, x2, y2)

        # Readout badges
        p.setFont(QFont("JetBrainsMono Nerd Font", 9, QFont.Weight.Bold))
        p.setPen(QColor("#22d3ee"))
        p.drawText(14, 24, f"MIC 48kHz  {self.db:5.1f} dBFS")
        p.setPen(QColor("#f472b6"))
        note = freq_to_note(self.peak_hz)
        p.drawText(w - 145, 24, f"PEAK {self.peak_hz:5.0f}Hz {note}")

        # Bottom 28-band RTA spectrum
        spec_top = osc_h + 16
        spec_h = h - spec_top - 18
        n = len(self.bars)
        bw = max(4, (w - 20) / n)
        grad = QLinearGradient(0, spec_top + spec_h, 0, spec_top)
        grad.setColorAt(0.0, QColor("#0284c7"))
        grad.setColorAt(0.55, QColor("#22d3ee"))
        grad.setColorAt(0.85, QColor("#f472b6"))
        grad.setColorAt(1.0, QColor("#fb7185"))

        for i, val in enumerate(self.bars):
            bh = max(3, int(val * spec_h))
            x = int(10 + i * bw)
            y = spec_top + spec_h - bh
            p.fillRect(x, y, max(2, int(bw - 3)), bh, grad)
            py = spec_top + spec_h - int(self.peaks[i] * spec_h)
            p.fillRect(x, max(spec_top, py - 2), max(2, int(bw - 3)), 2, QColor("#f8fafc"))

        p.setPen(QColor("#64748b"))
        p.setFont(QFont("JetBrainsMono Nerd Font", 8))
        for txt, frac in [("60Hz", 0.02), ("250Hz", 0.24), ("1kHz", 0.50), ("4kHz", 0.74), ("14kHz", 0.90)]:
            p.drawText(int(10 + frac * (w - 30)), h - 4, txt)


class SonicLabWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("iPhone Sonic Lab")
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #060a14; color: #e2e8f0; font-family: 'JetBrainsMono Nerd Font', monospace; }
            QPushButton {
                background: #111b30; color: #e2e8f0; border: 1px solid #1e3a5f;
                border-radius: 10px; padding: 9px 6px; font-weight: 700; font-size: 11px;
            }
            QPushButton:pressed { background: #0284c7; }
            QPushButton[active="true"] { background: #0284c7; border: 1px solid #38bdf8; color: #ffffff; }
            QSlider::groove:horizontal { height: 6px; background: #1e293b; border-radius: 3px; }
            QSlider::handle:horizontal { background: #22d3ee; width: 18px; margin: -6px 0; border-radius: 9px; }
        """)

        self.mic_stop = threading.Event()
        self.mic_proc = None
        self.radio_proc = None
        self.radio_play = None
        self.wave_type = "saw"
        self.octave = 4
        self.bridge = AudioBridge()
        self.bridge.spectrum_ready.connect(self.on_spectrum)

        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        # Header
        hdr = QHBoxLayout()
        lbl = QLabel("SONIC LAB // STEREO + 4CH MIC")
        lbl.setStyleSheet("color:#22d3ee; font-size:12px; font-weight:800;")
        hdr.addWidget(lbl)
        hdr.addStretch()
        b_x = QPushButton("✕ EXIT")
        b_x.setMinimumSize(78, 38)
        b_x.setStyleSheet("background:#7f1d1d; border:2px solid #f43f5e; color:#ffffff; font-size:12px; font-weight:800;")
        b_x.clicked.connect(self.force_exit)
        hdr.addWidget(b_x)
        lay.addLayout(hdr)

        # Stack pages
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_rta_page())
        self.stack.addWidget(self._build_synth_page())
        self.stack.addWidget(self._build_radio_page())
        lay.addWidget(self.stack, stretch=1)

        # Volume strip
        vol_row = QHBoxLayout()
        self.btn_mute = QPushButton("🔊 VOL")
        self.btn_mute.setFixedWidth(74)
        self.btn_mute.clicked.connect(self.toggle_mute)
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(45)
        self.vol_slider.valueChanged.connect(self.set_volume)
        self.lbl_vol = QLabel("45%")
        self.lbl_vol.setFixedWidth(36)
        vol_row.addWidget(self.btn_mute)
        vol_row.addWidget(self.vol_slider)
        vol_row.addWidget(self.lbl_vol)
        lay.addLayout(vol_row)

        # Bottom tabs
        tabs = QHBoxLayout()
        self.tab_btns = []
        for idx, name in enumerate(["LIVE RTA", "SYNTH && PADS", "BASS RADIO"]):
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, i=idx: self.switch_tab(i))
            tabs.addWidget(b)
            self.tab_btns.append(b)
        lay.addLayout(tabs)

        self.switch_tab(0)
        self.start_mic_stream()

    def _build_rta_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self.spec = SpectrumWidget()
        v.addWidget(self.spec, stretch=1)
        row = QHBoxLayout()
        b_l = QPushButton("TEST TOP (L)")
        b_l.clicked.connect(lambda: play_pcm_async(synth_note_pcm(523.25, 0.45, "sine", -1.0)))
        b_r = QPushButton("TEST BTM (R)")
        b_r.clicked.connect(lambda: play_pcm_async(synth_note_pcm(659.25, 0.45, "sine", 1.0)))
        b_s = QPushButton("CHORD (L+R)")
        b_s.clicked.connect(self.play_stereo_chord)
        row.addWidget(b_l)
        row.addWidget(b_r)
        row.addWidget(b_s)
        v.addLayout(row)
        return w

    def _build_synth_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        # Wave + octave controls
        top = QHBoxLayout()
        self.wave_btns = {}
        for wt in ("saw", "sine", "square", "fm"):
            b = QPushButton(wt.upper())
            b.clicked.connect(lambda _=False, t=wt: self.set_wave(t))
            top.addWidget(b)
            self.wave_btns[wt] = b
        b_om = QPushButton("OCT-")
        b_om.clicked.connect(lambda: self.shift_oct(-1))
        b_op = QPushButton("OCT+")
        b_op.clicked.connect(lambda: self.shift_oct(1))
        top.addWidget(b_om)
        top.addWidget(b_op)
        v.addLayout(top)
        self.set_wave("saw")

        self.oct_lbl = QLabel("OCTAVE 4  ·  TOUCH KEYS TO PLAY")
        self.oct_lbl.setStyleSheet("color:#94a3b8; font-size:10px;")
        v.addWidget(self.oct_lbl)

        # 12-note touch keyboard grid
        grid = QGridLayout()
        grid.setSpacing(5)
        for idx, name in enumerate(NOTE_NAMES):
            b = QPushButton(name)
            is_sharp = "#" in name
            b.setMinimumHeight(56)
            b.setStyleSheet(
                "background:#1e1b4b; border:1px solid #818cf8; color:#e0e7ff; font-size:13px;"
                if is_sharp else
                "background:#0f2942; border:1px solid #38bdf8; color:#f8fafc; font-size:14px;"
            )
            b.pressed.connect(lambda semi=idx: self.trigger_note(semi))
            grid.addWidget(b, idx // 4, idx % 4)
        v.addLayout(grid)

        # 4 DnB drum pads
        pad_lbl = QLabel("DRUM & BASS PADS")
        pad_lbl.setStyleSheet("color:#f472b6; font-size:10px; font-weight:800;")
        v.addWidget(pad_lbl)
        pads = QGridLayout()
        pads.setSpacing(6)
        for idx, (title, kind, col) in enumerate([
            ("808 KICK", "kick", "#ef4444"),
            ("DNB SNARE", "snare", "#f59e0b"),
            ("HI-HAT", "hat", "#22d3ee"),
            ("REESE BASS", "reese", "#a855f7"),
        ]):
            b = QPushButton(title)
            b.setMinimumHeight(62)
            b.setStyleSheet(f"background:#111827; border:2px solid {col}; color:#ffffff; font-size:12px;")
            b.pressed.connect(lambda k=kind: play_pcm_async(synth_drum_pcm(k)))
            pads.addWidget(b, idx // 2, idx % 2)
        v.addLayout(pads)
        v.addStretch()
        return w

    def _build_radio_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        self.radio_status = QLabel("Bass Radio Deck — Tap any station to stream")
        self.radio_status.setStyleSheet("color:#38bdf8; font-size:11px; font-weight:700;")
        v.addWidget(self.radio_status)

        for name, tag, url, col in STATIONS:
            b = QPushButton(f"▶  {name}\n{tag}")
            b.setMinimumHeight(60)
            b.setStyleSheet(
                f"text-align:left; padding:10px 14px; background:#0d1526; "
                f"border-left:4px solid {col}; border-top:1px solid #1e293b; "
                f"border-right:1px solid #1e293b; border-bottom:1px solid #1e293b;"
            )
            b.clicked.connect(lambda _=False, n=name, u=url: self.play_station(n, u))
            v.addWidget(b)

        b_stop = QPushButton("■  STOP STREAM")
        b_stop.setStyleSheet("background:#3f1221; border:1px solid #ef4444; color:#fecaca;")
        b_stop.clicked.connect(self.stop_station)
        v.addWidget(b_stop)
        v.addStretch()
        return w

    def switch_tab(self, idx: int):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.tab_btns):
            b.setProperty("active", "true" if i == idx else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def set_wave(self, wt: str):
        self.wave_type = wt
        for k, b in self.wave_btns.items():
            b.setProperty("active", "true" if k == wt else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def shift_oct(self, delta: int):
        self.octave = max(2, min(6, self.octave + delta))
        self.oct_lbl.setText(f"OCTAVE {self.octave}  ·  TOUCH KEYS TO PLAY")

    def trigger_note(self, semi: int):
        midi = 12 * (self.octave + 1) + semi
        freq = 440.0 * (2.0 ** ((midi - 69) / 12.0))
        play_pcm_async(synth_note_pcm(freq, 0.34, self.wave_type, 0.0))

    def play_stereo_chord(self):
        a = synth_note_pcm(440.0, 0.55, "sine", -0.6)
        b = synth_note_pcm(554.37, 0.55, "sine", 0.0)
        c = synth_note_pcm(659.25, 0.55, "sine", 0.6)
        n = min(len(a), len(b), len(c)) // 2
        out = bytearray(n * 2)
        for i in range(n):
            v = (struct.unpack_from("<h", a, i * 2)[0]
                 + struct.unpack_from("<h", b, i * 2)[0]
                 + struct.unpack_from("<h", c, i * 2)[0]) // 2
            struct.pack_into("<h", out, i * 2, max(-32767, min(32767, v)))
        play_pcm_async(bytes(out))

    def toggle_mute(self):
        subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def set_volume(self, val: int):
        self.lbl_vol.setText(f"{val}%")
        subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{val / 100.0:.2f}"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def play_station(self, name: str, url: str):
        self.stop_station()
        self.radio_status.setText(f"● STREAMING: {name}...")
        try:
            self.radio_proc = subprocess.Popen(
                ["ffmpeg", "-hide_banner", "-loglevel", "error",
                 "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5",
                 "-i", url,
                 "-vn", "-f", "s16le", "-ar", "48000", "-ac", "2", "pipe:1"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
            self.radio_play = subprocess.Popen(
                ["pw-play", "--raw", "--rate", "48000", "--channels", "2", "--format", "s16", "-"],
                stdin=self.radio_proc.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if self.radio_proc.stdout:
                self.radio_proc.stdout.close()
        except Exception as e:
            self.radio_status.setText(f"Stream error: {e}")

    def stop_station(self):
        for attr in ("radio_play", "radio_proc"):
            p = getattr(self, attr)
            if p:
                try:
                    p.terminate()
                    p.wait(timeout=1.5)
                except Exception:
                    try:
                        p.kill()
                    except Exception:
                        pass
                setattr(self, attr, None)
        self.radio_status.setText("Bass Radio Deck — Stopped")

    def start_mic_stream(self):
        t = threading.Thread(target=self._mic_worker, daemon=True)
        t.start()

    def _mic_worker(self):
        rate = 48000
        chunk = 2048
        cmd = ["parec", "--format=s16le", f"--rate={rate}", "--channels=1", "--latency-msec=40"]
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.mic_proc = proc
        except Exception:
            return

        edges = [40 * (16000 / 40) ** (i / 28.0) for i in range(29)]
        while not self.mic_stop.is_set():
            raw = proc.stdout.read(chunk * 2)
            if not raw or len(raw) < chunk * 2:
                break
            if HAS_NP:
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(arr * arr) + 1e-12))
                db = max(-72.0, 20.0 * math.log10(rms))
                win = np.hanning(len(arr))
                mag = np.abs(np.fft.rfft(arr * win)) / (len(arr) / 2.0)
                freqs = np.fft.rfftfreq(len(arr), 1.0 / rate)
                peak_idx = int(np.argmax(mag[2:]) + 2)
                peak_hz = float(freqs[peak_idx]) if mag[peak_idx] > 0.004 else 0.0
                bars = []
                for b in range(28):
                    mask = (freqs >= edges[b]) & (freqs < edges[b + 1])
                    v = float(np.max(mag[mask])) if np.any(mask) else 0.0
                    norm = max(0.03, min(1.0, (math.log10(v + 1e-5) + 4.0) / 3.4))
                    bars.append(norm)
                wave = arr[::16][:128].tolist()
            else:
                samples = struct.unpack(f"<{chunk}h", raw)
                rms = math.sqrt(sum(s * s for s in samples) / chunk) / 32768.0 + 1e-6
                db = max(-72.0, 20.0 * math.log10(rms))
                bars = [max(0.04, min(1.0, rms * 4.5 * (0.5 + 0.5 * math.sin(i * 0.4)))) for i in range(28)]
                wave = [samples[i] / 32768.0 for i in range(0, chunk, 16)][:128]
                peak_hz = 0.0
            self.bridge.spectrum_ready.emit(bars, wave, db, peak_hz)

    def on_spectrum(self, bars, wave, db, peak_hz):
        self.spec.update_data(bars, wave, db, peak_hz)

    def force_exit(self):
        self.mic_stop.set()
        self.stop_station()
        if self.mic_proc:
            try:
                self.mic_proc.kill()
            except Exception:
                pass
        QApplication.instance().quit()
        threading.Timer(0.3, lambda: os._exit(0)).start()

    def closeEvent(self, event):
        self.force_exit()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    win = SonicLabWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
