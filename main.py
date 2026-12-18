import os
import sys
import json
import ctypes
import hashlib
from pathlib import Path

# Ensure bundled libmpv-2.dll and shaders folder in app directory are found first
APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
SHADERS_DIR = APP_DIR / "shaders"
os.environ["PATH"] = str(APP_DIR) + os.pathsep + os.environ.get("PATH", "")

import mpv
from PySide6.QtCore import Qt, QTimer, Signal, QObject, QPoint, QSize
from PySide6.QtGui import QAction, QCursor
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QSlider, QComboBox, QCheckBox, QFrame,
    QFileDialog, QProgressBar, QMenu, QScrollArea, QStyle
)

from engine_hardware import enumerate_gpus_and_hdr
from calibration_dialog import HDRCalibrationDialog

APPDATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "CinemaOLED"
APPDATA_DIR.mkdir(parents=True, exist_ok=True)
SETTINGS_FILE = APPDATA_DIR / "settings.json"
RESUME_FILE = APPDATA_DIR / "resume_db.json"
SCREENSHOT_DIR = Path.home() / "Pictures" / "CinemaOLED"
SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

VLC_ASPECT_RATIOS = [
    ("Default", "-1"),
    ("16:9", "16:9"),
    ("4:3", "4:3"),
    ("1:1", "1:1"),
    ("16:10", "16:10"),
    ("2.21:1", "2.21:1"),
    ("2.35:1", "2.35:1"),
    ("2.39:1", "2.39:1"),
    ("5:4", "5:4"),
]

VLC_CROP_RATIOS = [
    ("Default (No Crop)", None),
    ("16:9", 16 / 9),
    ("16:10", 16 / 10),
    ("1.85:1", 1.85),
    ("2.21:1", 2.21),
    ("2.35:1", 2.35),
    ("2.39:1", 2.39),
    ("4:3", 4 / 3),
    ("5:3", 5 / 3),
    ("5:4", 5 / 4),
    ("1:1", 1.0),
]

UPSCALER_MODES = [
    ("EWA Lanczos Sharp (Default)", "lanczos"),
    ("AI Neural Super-Res (FSRCNNX)", "fsrcnnx"),
    ("AMD FSR 1 Spatial (Sharpen)", "fsr1"),
    ("NVIDIA RTX Video Super Res", "rtx_vsr"),
]

HDR_OUTPUT_MODES = [
    ("Auto (HDR Only on HDR/DV Files)", "auto"),
    ("Force SDR (Clean BT.709 Output)", "sdr"),
    ("Force HDR Passthrough", "hdr"),
]

BUFFER_MODES = [
    ("Off (Data Saver ~20s)", "off", 20, "40MiB"),
    ("2.5 Min (Balanced)", "2.5m", 160, "250MiB"),
    ("5 Min (500 MB Cap)", "5m", 300, "500MiB"),
    ("10 Min (1 GB Cap)", "10m", 600, "1024MiB"),
    ("15 Min (1.5 GB Cap)", "15m", 900, "1536MiB"),
]

DEFAULT_SETTINGS = {
    "gpu_adapter": "Auto",
    "gpu_api": "d3d11",
    "hwdec": "auto-copy",
    "upscaler": "lanczos",
    "smart_buffer": "2.5m",
    "hdr_output_mode": "auto",
    "target_peak": 1050,
    "tone_mapping": "st2094-40",
    "interpolation": False,
    "deband": False,
    "audio_mode": "soundbar",
    "sub_color": "#D0D0D0",
    "sub_size": 40,
    "volume": 100,
}


def get_total_ram_gb():
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        return max(1, round(stat.ullTotalPhys / (1024 ** 3)))
    except Exception:
        return 8


def normalize_buffer_key(val):
    if val is True:
        return "2.5m"
    if val is False:
        return "off"
    valid = {b[1] for b in BUFFER_MODES}
    return val if val in valid else "2.5m"


def load_json(path, fallback):
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            merged = dict(fallback)
            merged.update(data)
            return merged
    except Exception:
        pass
    return dict(fallback)


def save_json(path, data):
    try:
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


class MPVBridge(QObject):
    time_pos_changed = Signal(float)
    duration_changed = Signal(float)
    buffering_changed = Signal(bool, int)
    media_title_changed = Signal(str)
    video_params_changed = Signal(dict)
    pause_changed = Signal(bool)


class CinemaOLEDPlayer(QMainWindow):
    def __init__(self, initial_media=None):
        super().__init__()
        self.setWindowTitle("CinemaOLED — HDR10+ & Dolby Vision Player")
        self.resize(1340, 780)
        self.setAcceptDrops(True)

        self.settings = load_json(SETTINGS_FILE, DEFAULT_SETTINGS)
        self.settings["smart_buffer"] = normalize_buffer_key(self.settings.get("smart_buffer", "2.5m"))
        self.resume_db = load_json(RESUME_FILE, {})
        self.gpus, self.win_hdr_nits = enumerate_gpus_and_hdr()
        self.total_ram_gb = get_total_ram_gb()
        self.current_media_key = None
        self.current_media_path = ""
        self.current_is_hdr = False
        self.banner_shown_for_current = False
        self.is_seeking = False
        self.stats_mode = 0

        self.bridge = MPVBridge()
        self._build_ui()
        self._init_mpv()
        self._connect_signals()

        self.idle_timer = QTimer(self)
        self.idle_timer.setInterval(3000)
        self.idle_timer.timeout.connect(self._on_idle_timeout)
        self.idle_timer.start()

        self.banner_timer = QTimer(self)
        self.banner_timer.setSingleShot(True)
        self.banner_timer.setInterval(3000)
        self.banner_timer.timeout.connect(self._hide_format_banner)

        # Automatic Stall-Recovery Watchdog for Stremio / HTTP streams
        self.stall_seconds = 0
        self.last_cache_pct = -1
        self.watchdog_timer = QTimer(self)
        self.watchdog_timer.setInterval(1000)
        self.watchdog_timer.timeout.connect(self._check_stream_stall)
        self.watchdog_timer.start()

        if initial_media:
            QTimer.singleShot(150, lambda: self.open_media(initial_media))

    def _build_ui(self):
        self.overlay_qss = """
            QWidget#hudBar {
                background-color: rgba(13, 17, 23, 228);
                border: 1px solid rgba(56, 68, 84, 180);
                border-radius: 12px;
            }
            QWidget#drawer {
                background-color: rgba(15, 19, 26, 238);
                border: 1px solid rgba(56, 68, 84, 190);
                border-radius: 12px;
            }
            QLabel { color: #E6E9EF; font-family: 'Segoe UI'; font-size: 12px; background: transparent; }
            QLabel#sectionTitle { color: #58A6FF; font-weight: 700; font-size: 11px; letter-spacing: 0.6px; margin-top: 6px; }
            QPushButton {
                background-color: rgba(27, 32, 40, 220);
                color: #E6E9EF;
                border: 1px solid #2E3542;
                border-radius: 6px;
                padding: 6px 10px;
                font-family: 'Segoe UI';
                font-size: 12px;
            }
            QPushButton:hover { background-color: #272E3A; border-color: #58A6FF; }
            QPushButton:checked { background-color: #1F6FEB; border-color: #58A6FF; color: #FFFFFF; font-weight: 600; }
            QComboBox {
                background-color: #1B2028;
                color: #E6E9EF;
                border: 1px solid #2E3542;
                border-radius: 6px;
                padding: 5px 8px;
            }
            QCheckBox { color: #E6E9EF; spacing: 8px; background: transparent; }
            QMenu { background-color: #161B22; color: #E6E9EF; border: 1px solid #30363D; padding: 4px; }
            QMenu::item { padding: 6px 26px 6px 12px; border-radius: 4px; }
            QMenu::item:selected { background-color: #1F6FEB; color: #FFFFFF; }
            QSlider::groove:horizontal { height: 5px; background: #262C36; border-radius: 2px; }
            QSlider::handle:horizontal { background: #58A6FF; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }
            QSlider::sub-page:horizontal { background: #1F6FEB; border-radius: 2px; }
        """
        self.setStyleSheet("QMainWindow { background-color: #000000; }" + self.overlay_qss)

        # Full-bleed Native HWND Video Surface
        self.video_surface = QWidget()
        self.video_surface.setAttribute(Qt.WA_NativeWindow)
        self.video_surface.setStyleSheet("background-color: #000000;")
        self.video_surface.setMouseTracking(True)
        self.video_surface.setContextMenuPolicy(Qt.CustomContextMenu)
        self.video_surface.customContextMenuRequested.connect(self._show_context_menu)
        self.video_surface.mouseDoubleClickEvent = lambda e: self.toggle_fullscreen()
        self.video_surface.mouseMoveEvent = lambda e: self._wake_hud()
        self.setCentralWidget(self.video_surface)

        # Floating 3-Second TV-Style Format Badge Banner (Dolby Vision / HDR10+ / HDR / SDR)
        self.format_banner = QWidget(self, Qt.Tool | Qt.FramelessWindowHint)
        self.format_banner.setAttribute(Qt.WA_TranslucentBackground)
        self.format_banner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.format_banner.setVisible(False)

        banner_shell = QVBoxLayout(self.format_banner)
        banner_shell.setContentsMargins(0, 0, 0, 0)
        self.banner_card = QWidget()
        self.banner_card.setObjectName("bannerCard")
        banner_shell.addWidget(self.banner_card)

        banner_lay = QVBoxLayout(self.banner_card)
        banner_lay.setContentsMargins(18, 10, 18, 10)
        banner_lay.setSpacing(2)

        self.banner_title = QLabel("DOLBY VISION PLAYING")
        self.banner_subtitle = QLabel("ST2094-40 Dynamic Tone Mapping · 1050 nits")
        banner_lay.addWidget(self.banner_title)
        banner_lay.addWidget(self.banner_subtitle)

        # Floating Right-Side Player Engine Drawer
        self.drawer = QWidget(self, Qt.Tool | Qt.FramelessWindowHint)
        self.drawer.setAttribute(Qt.WA_TranslucentBackground)
        self.drawer.setAttribute(Qt.WA_ShowWithoutActivating)
        self.drawer.setStyleSheet(self.overlay_qss)
        self.drawer.setVisible(False)

        drawer_shell_lay = QVBoxLayout(self.drawer)
        drawer_shell_lay.setContentsMargins(0, 0, 0, 0)
        drawer_card = QWidget()
        drawer_card.setObjectName("drawer")
        drawer_shell_lay.addWidget(drawer_card)

        drawer_outer = QVBoxLayout(drawer_card)
        drawer_outer.setContentsMargins(14, 12, 14, 12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("background: transparent;")
        drawer_content = QWidget()
        drawer_content.setStyleSheet("background: transparent;")
        d_lay = QVBoxLayout(drawer_content)
        d_lay.setSpacing(10)

        # 1. GPU, Decoder, AI Upscaler & Smart Buffer
        lbl_gpu = QLabel("PLAYER ENGINE, GPU & AI UPSCALER")
        lbl_gpu.setObjectName("sectionTitle")
        d_lay.addWidget(lbl_gpu)

        d_lay.addWidget(QLabel("Graphics Adapter (GPU):"))
        self.gpu_combo = QComboBox()
        self.gpu_combo.addItem("Auto")
        for g in self.gpus:
            self.gpu_combo.addItem(g)
        self.gpu_combo.setCurrentText(self.settings["gpu_adapter"])
        self.gpu_combo.currentTextChanged.connect(self._on_gpu_changed)
        d_lay.addWidget(self.gpu_combo)

        d_lay.addWidget(QLabel("Hardware / Software Decoder:"))
        self.hwdec_combo = QComboBox()
        self.hwdec_combo.addItems(["auto-copy (Recommended)", "d3d11va (Zero-Copy)", "no (Software CPU)"])
        hw_map = {"auto-copy": 0, "d3d11va": 1, "no": 2}
        self.hwdec_combo.setCurrentIndex(hw_map.get(self.settings["hwdec"], 0))
        self.hwdec_combo.currentIndexChanged.connect(self._on_hwdec_changed)
        d_lay.addWidget(self.hwdec_combo)

        d_lay.addWidget(QLabel("AI & Shader Upscaler (1080p/720p → 4K):"))
        self.upscaler_combo = QComboBox()
        for label, _ in UPSCALER_MODES:
            self.upscaler_combo.addItem(label)
        up_map = {"lanczos": 0, "fsrcnnx": 1, "fsr1": 2, "rtx_vsr": 3}
        self.upscaler_combo.setCurrentIndex(up_map.get(self.settings["upscaler"], 0))
        self.upscaler_combo.currentIndexChanged.connect(self._on_upscaler_changed)
        d_lay.addWidget(self.upscaler_combo)

        d_lay.addWidget(QLabel(f"Smart Buffer (Detected RAM: {self.total_ram_gb} GB):"))
        self.buffer_combo = QComboBox()
        for label, _, _, _ in BUFFER_MODES:
            self.buffer_combo.addItem(label)
        buf_map = {key: i for i, (_, key, _, _) in enumerate(BUFFER_MODES)}
        self.buffer_combo.setCurrentIndex(buf_map.get(self.settings["smart_buffer"], 1))
        self.buffer_combo.currentIndexChanged.connect(self._on_buffer_mode_changed)
        d_lay.addWidget(self.buffer_combo)

        buf_note = QLabel(
            "RAM Guide: 4 GB → Off (20s) | 8 GB → 2.5 Min | 16 GB → 5–10 Min | 32 GB+ → 15 Min\n"
            "Buffer is stored in system RAM sequentially ahead of playback. Too high a cap on low-RAM PCs can cause stuttering."
        )
        buf_note.setWordWrap(True)
        buf_note.setStyleSheet("color: #8B949E; font-size: 10px;")
        d_lay.addWidget(buf_note)

        # 2. HDR10+ & Dolby Vision
        lbl_hdr = QLabel("HDR10+ & DOLBY VISION TONE MAPPING")
        lbl_hdr.setObjectName("sectionTitle")
        d_lay.addWidget(lbl_hdr)

        d_lay.addWidget(QLabel("HDR / SDR Output Behavior:"))
        self.hdr_mode_combo = QComboBox()
        for label, _ in HDR_OUTPUT_MODES:
            self.hdr_mode_combo.addItem(label)
        hm_map = {"auto": 0, "sdr": 1, "hdr": 2}
        self.hdr_mode_combo.setCurrentIndex(hm_map.get(self.settings["hdr_output_mode"], 0))
        self.hdr_mode_combo.currentIndexChanged.connect(self._on_hdr_mode_changed)
        d_lay.addWidget(self.hdr_mode_combo)

        self.tm_check = QCheckBox("Dynamic Tone Mapping (ST2094-40)")
        self.tm_check.setChecked(self.settings["tone_mapping"] == "st2094-40")
        self.tm_check.toggled.connect(self._on_tm_toggled)
        d_lay.addWidget(self.tm_check)

        self.preset_combo = QComboBox()
        self.preset_combo.addItems([
            "Samsung S90D QD-OLED (1050 nits)",
            f"Windows HDR Calibrated ({self.win_hdr_nits} nits)",
            "Flagship Mini-LED (1500 nits)",
            "Standard OLED / Entry HDR (600 nits)",
            "SDR / Projector (150 nits)",
        ])
        self.preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        d_lay.addWidget(self.preset_combo)

        peak_row = QHBoxLayout()
        self.peak_label = QLabel(f"Target Peak: {self.settings['target_peak']} nits")
        self.peak_label.setStyleSheet("font-weight: 600; color: #58A6FF;")
        calib_btn = QPushButton("Test Pattern")
        calib_btn.clicked.connect(self._open_calibration_tool)
        peak_row.addWidget(self.peak_label)
        peak_row.addStretch()
        peak_row.addWidget(calib_btn)
        d_lay.addLayout(peak_row)

        self.peak_slider = QSlider(Qt.Horizontal)
        self.peak_slider.setRange(100, 3000)
        self.peak_slider.setSingleStep(10)
        self.peak_slider.setValue(self.settings["target_peak"])
        self.peak_slider.valueChanged.connect(self._on_peak_changed)
        d_lay.addWidget(self.peak_slider)

        # 3. VLC-Style Aspect Ratio, Crop & Motion
        lbl_pic = QLabel("VLC ASPECT RATIO, CROP & MOTION")
        lbl_pic.setObjectName("sectionTitle")
        d_lay.addWidget(lbl_pic)

        aspect_row = QHBoxLayout()
        aspect_row.addWidget(QLabel("Aspect Ratio (A):"))
        self.aspect_combo = QComboBox()
        for label, _ in VLC_ASPECT_RATIOS:
            self.aspect_combo.addItem(label)
        self.aspect_combo.currentIndexChanged.connect(self._on_aspect_changed)
        aspect_row.addWidget(self.aspect_combo, 1)
        d_lay.addLayout(aspect_row)

        crop_row = QHBoxLayout()
        crop_row.addWidget(QLabel("Video Crop (C):"))
        self.crop_combo = QComboBox()
        for label, _ in VLC_CROP_RATIOS:
            self.crop_combo.addItem(label)
        self.crop_combo.currentIndexChanged.connect(self._on_crop_changed)
        crop_row.addWidget(self.crop_combo, 1)
        d_lay.addLayout(crop_row)

        framing_row = QHBoxLayout()
        framing_row.addWidget(QLabel("Window Fit:"))
        self.framing_combo = QComboBox()
        self.framing_combo.addItems(["Best Fit (Default)", "Fill Screen (Pan-Scan)", "Stretch to Window", "Unscaled (1:1)"])
        self.framing_combo.currentIndexChanged.connect(self._on_framing_changed)
        btn_rot = QPushButton("Rotate 90°")
        btn_rot.clicked.connect(self._rotate_cw)
        framing_row.addWidget(self.framing_combo, 1)
        framing_row.addWidget(btn_rot)
        d_lay.addLayout(framing_row)

        zoom_row = QHBoxLayout()
        self.lbl_zoom = QLabel("Zoom: 0.00")
        btn_zm_out = QPushButton("-")
        btn_zm_in = QPushButton("+")
        btn_zm_rst = QPushButton("Reset")
        btn_zm_out.clicked.connect(lambda: self._adjust_zoom(-0.05))
        btn_zm_in.clicked.connect(lambda: self._adjust_zoom(0.05))
        btn_zm_rst.clicked.connect(lambda: self._set_zoom(0.0))
        zoom_row.addWidget(self.lbl_zoom)
        zoom_row.addStretch()
        zoom_row.addWidget(btn_zm_out)
        zoom_row.addWidget(btn_zm_in)
        zoom_row.addWidget(btn_zm_rst)
        d_lay.addLayout(zoom_row)

        self.motion_check = QCheckBox("24fps OLED Motion Smoothing")
        self.motion_check.setChecked(self.settings["interpolation"])
        self.motion_check.toggled.connect(self._on_motion_toggled)
        d_lay.addWidget(self.motion_check)

        pic_flags_row = QHBoxLayout()
        self.deband_check = QCheckBox("Deband (B)")
        self.deband_check.setChecked(self.settings["deband"])
        self.deband_check.toggled.connect(self._on_deband_toggled)
        self.deint_check = QCheckBox("Deinterlace (D)")
        self.deint_check.toggled.connect(lambda c: setattr(self.player, "deinterlace", "yes" if c else "no"))
        pic_flags_row.addWidget(self.deband_check)
        pic_flags_row.addWidget(self.deint_check)
        d_lay.addLayout(pic_flags_row)

        speed_row = QHBoxLayout()
        speed_row.addWidget(QLabel("Speed:"))
        self.speed_combo = QComboBox()
        self.speed_combo.addItems(["0.5x", "0.75x", "1.0x (Normal)", "1.25x", "1.5x", "2.0x"])
        self.speed_combo.setCurrentIndex(2)
        self.speed_combo.currentIndexChanged.connect(self._on_speed_changed)
        speed_row.addWidget(self.speed_combo, 1)
        d_lay.addLayout(speed_row)

        # 4. Audio Output & Sync
        lbl_aud = QLabel("AUDIO OUTPUT & SYNC")
        lbl_aud.setObjectName("sectionTitle")
        d_lay.addWidget(lbl_aud)

        aud_mode_row = QHBoxLayout()
        self.btn_soundbar = QPushButton("Soundbar Bitstream")
        self.btn_soundbar.setCheckable(True)
        self.btn_headphones = QPushButton("Earbuds / Stereo")
        self.btn_headphones.setCheckable(True)
        self.btn_soundbar.setChecked(self.settings["audio_mode"] == "soundbar")
        self.btn_headphones.setChecked(self.settings["audio_mode"] == "headphones")
        self.btn_soundbar.clicked.connect(lambda: self._set_audio_mode("soundbar"))
        self.btn_headphones.clicked.connect(lambda: self._set_audio_mode("headphones"))
        aud_mode_row.addWidget(self.btn_soundbar)
        aud_mode_row.addWidget(self.btn_headphones)
        d_lay.addLayout(aud_mode_row)

        adelay_row = QHBoxLayout()
        self.lbl_adelay = QLabel("Audio Delay: 0.0s")
        btn_ad_m = QPushButton("-0.1s")
        btn_ad_p = QPushButton("+0.1s")
        btn_ad_r = QPushButton("Reset")
        btn_ad_m.clicked.connect(lambda: self._adjust_delay("audio-delay", -0.1))
        btn_ad_p.clicked.connect(lambda: self._adjust_delay("audio-delay", 0.1))
        btn_ad_r.clicked.connect(lambda: self._set_delay("audio-delay", 0.0))
        adelay_row.addWidget(self.lbl_adelay)
        adelay_row.addStretch()
        adelay_row.addWidget(btn_ad_m)
        adelay_row.addWidget(btn_ad_p)
        adelay_row.addWidget(btn_ad_r)
        d_lay.addLayout(adelay_row)

        # 5. Subtitles & Sync
        lbl_sub = QLabel("OLED SUBTITLES & SYNC")
        lbl_sub.setObjectName("sectionTitle")
        d_lay.addWidget(lbl_sub)

        sub_row = QHBoxLayout()
        self.sub_color_combo = QComboBox()
        self.sub_color_combo.addItems(["Soft OLED Gray", "Pure White", "Cinema Yellow"])
        self.sub_color_combo.currentIndexChanged.connect(self._on_sub_color_changed)
        self.sub_size_combo = QComboBox()
        self.sub_size_combo.addItems(["Size: 34", "Size: 40", "Size: 48", "Size: 56"])
        self.sub_size_combo.setCurrentIndex(1)
        self.sub_size_combo.currentIndexChanged.connect(self._on_sub_size_changed)
        sub_row.addWidget(self.sub_color_combo)
        sub_row.addWidget(self.sub_size_combo)
        d_lay.addLayout(sub_row)

        sdelay_row = QHBoxLayout()
        self.lbl_sdelay = QLabel("Sub Delay: 0.0s")
        btn_sd_m = QPushButton("-0.1s")
        btn_sd_p = QPushButton("+0.1s")
        btn_sd_r = QPushButton("Reset")
        btn_sd_m.clicked.connect(lambda: self._adjust_delay("sub-delay", -0.1))
        btn_sd_p.clicked.connect(lambda: self._adjust_delay("sub-delay", 0.1))
        btn_sd_r.clicked.connect(lambda: self._set_delay("sub-delay", 0.0))
        sdelay_row.addWidget(self.lbl_sdelay)
        sdelay_row.addStretch()
        sdelay_row.addWidget(btn_sd_m)
        sdelay_row.addWidget(btn_sd_p)
        sdelay_row.addWidget(btn_sd_r)
        d_lay.addLayout(sdelay_row)

        d_lay.addStretch()
        scroll.setWidget(drawer_content)
        drawer_outer.addWidget(scroll)

        # Floating Bottom Control Bar (HUD)
        self.hud_window = QWidget(self, Qt.Tool | Qt.FramelessWindowHint)
        self.hud_window.setAttribute(Qt.WA_TranslucentBackground)
        self.hud_window.setAttribute(Qt.WA_ShowWithoutActivating)
        self.hud_window.setStyleSheet(self.overlay_qss)
        self.hud_window.setMouseTracking(True)
        self.hud_window.mouseMoveEvent = lambda e: self._wake_hud()

        hud_shell_lay = QVBoxLayout(self.hud_window)
        hud_shell_lay.setContentsMargins(0, 0, 0, 0)
        self.hud_bar = QWidget()
        self.hud_bar.setObjectName("hudBar")
        hud_shell_lay.addWidget(self.hud_bar)

        hud_layout = QVBoxLayout(self.hud_bar)
        hud_layout.setContentsMargins(14, 8, 14, 10)
        hud_layout.setSpacing(6)

        self.buffer_strip = QWidget()
        self.buffer_strip.setVisible(False)
        buf_row = QHBoxLayout(self.buffer_strip)
        buf_row.setContentsMargins(0, 0, 0, 2)
        self.buffer_label = QLabel("Buffering stream...")
        self.buffer_label.setStyleSheet("color: #58A6FF; font-weight: 600;")
        self.buffer_bar = QProgressBar()
        self.buffer_bar.setRange(0, 100)
        self.buffer_bar.setFixedHeight(12)
        self.buffer_bar.setStyleSheet(
            "QProgressBar { background: #1F242D; border-radius: 4px; color: white; text-align: center; font-size: 10px; }"
            "QProgressBar::chunk { background: #1F6FEB; border-radius: 4px; }"
        )
        buf_row.addWidget(self.buffer_label)
        buf_row.addWidget(self.buffer_bar, 1)
        hud_layout.addWidget(self.buffer_strip)

        seek_row = QHBoxLayout()
        self.lbl_time = QLabel("00:00:00")
        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.sliderPressed.connect(lambda: setattr(self, "is_seeking", True))
        self.seek_slider.sliderReleased.connect(self._on_seek_released)
        self.lbl_duration = QLabel("00:00:00")
        seek_row.addWidget(self.lbl_time)
        seek_row.addWidget(self.seek_slider, 1)
        seek_row.addWidget(self.lbl_duration)
        hud_layout.addLayout(seek_row)

        ctrl_row = QHBoxLayout()
        style = self.style()
        icon_sz = QSize(16, 16)

        btn_open = QPushButton()
        btn_open.setIcon(style.standardIcon(QStyle.SP_DialogOpenButton))
        btn_open.setIconSize(icon_sz)
        btn_open.setToolTip("Open File")
        btn_open.clicked.connect(self._browse_file)

        btn_back = QPushButton()
        btn_back.setIcon(style.standardIcon(QStyle.SP_MediaSeekBackward))
        btn_back.setIconSize(icon_sz)
        btn_back.setToolTip("Seek Backward 10s (Left)")
        btn_back.clicked.connect(lambda: self.player.command("seek", -10))

        self.btn_play = QPushButton()
        self.btn_play.setIcon(style.standardIcon(QStyle.SP_MediaPlay))
        self.btn_play.setIconSize(icon_sz)
        self.btn_play.setToolTip("Play / Pause (Space)")
        self.btn_play.clicked.connect(self._toggle_pause)

        btn_fwd = QPushButton()
        btn_fwd.setIcon(style.standardIcon(QStyle.SP_MediaSeekForward))
        btn_fwd.setIconSize(icon_sz)
        btn_fwd.setToolTip("Seek Forward 10s (Right)")
        btn_fwd.clicked.connect(lambda: self.player.command("seek", 10))

        btn_stop = QPushButton()
        btn_stop.setIcon(style.standardIcon(QStyle.SP_MediaStop))
        btn_stop.setIconSize(icon_sz)
        btn_stop.setToolTip("Stop")
        btn_stop.clicked.connect(lambda: self.player.command("stop"))

        self.btn_audio_tracks = QPushButton("Audio")
        self.btn_audio_tracks.clicked.connect(self._show_audio_menu)
        self.btn_sub_tracks = QPushButton("Subtitles")
        self.btn_sub_tracks.clicked.connect(self._show_sub_menu)
        self.btn_chapters = QPushButton("Chapters")
        self.btn_chapters.clicked.connect(self._show_chapter_menu)

        self.btn_aspect = QPushButton("Aspect: Auto")
        self.btn_aspect.clicked.connect(self._show_aspect_menu)
        self.btn_crop = QPushButton("Crop: Off")
        self.btn_crop.clicked.connect(self._show_crop_menu)

        self.btn_stats = QPushButton("HDR Stats: Off")
        self.btn_stats.clicked.connect(self._cycle_stats_mode)

        self.btn_drawer = QPushButton("Player Engine")
        self.btn_drawer.setCheckable(True)
        self.btn_drawer.clicked.connect(self._toggle_drawer)

        self.btn_mute = QPushButton()
        self.btn_mute.setIcon(style.standardIcon(QStyle.SP_MediaVolume))
        self.btn_mute.setIconSize(icon_sz)
        self.btn_mute.setToolTip("Mute / Unmute (M)")
        self.btn_mute.clicked.connect(self._toggle_mute)

        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setRange(0, 130)
        self.vol_slider.setFixedWidth(78)
        self.vol_slider.setValue(self.settings["volume"])
        self.vol_slider.valueChanged.connect(self._on_volume_changed)

        btn_fs = QPushButton()
        btn_fs.setIcon(style.standardIcon(QStyle.SP_TitleBarMaxButton))
        btn_fs.setIconSize(icon_sz)
        btn_fs.setToolTip("Fullscreen (F)")
        btn_fs.clicked.connect(self.toggle_fullscreen)

        ctrl_row.addWidget(btn_open)
        ctrl_row.addWidget(btn_back)
        ctrl_row.addWidget(self.btn_play)
        ctrl_row.addWidget(btn_fwd)
        ctrl_row.addWidget(btn_stop)
        ctrl_row.addSpacing(4)
        ctrl_row.addWidget(self.btn_audio_tracks)
        ctrl_row.addWidget(self.btn_sub_tracks)
        ctrl_row.addWidget(self.btn_chapters)
        ctrl_row.addWidget(self.btn_aspect)
        ctrl_row.addWidget(self.btn_crop)
        ctrl_row.addStretch()
        ctrl_row.addWidget(self.btn_mute)
        ctrl_row.addWidget(self.vol_slider)
        ctrl_row.addSpacing(4)
        ctrl_row.addWidget(self.btn_stats)
        ctrl_row.addWidget(self.btn_drawer)
        ctrl_row.addWidget(btn_fs)
        hud_layout.addLayout(ctrl_row)

    # --- Floating Overlay Positioning ---
    def _reposition_overlays(self):
        if not self.isVisible():
            return
        top_left = self.video_surface.mapToGlobal(QPoint(0, 0))
        w = self.video_surface.width()
        h = self.video_surface.height()

        self.format_banner.adjustSize()
        bw = max(self.format_banner.width(), 270)
        bh = max(self.format_banner.height(), 56)
        self.format_banner.setGeometry(
            top_left.x() + w - bw - 22,
            top_left.y() + 20,
            bw,
            bh
        )

        margin_x = 18
        hud_w = max(w - (margin_x * 2), 400)
        hud_h = 94 if self.buffer_strip.isVisible() else 76
        self.hud_window.setGeometry(
            top_left.x() + margin_x,
            top_left.y() + h - hud_h - 14,
            hud_w,
            hud_h
        )

        drawer_w = 365
        drawer_h = max(h - hud_h - 36, 260)
        self.drawer.setGeometry(
            top_left.x() + w - drawer_w - 16,
            top_left.y() + 14,
            drawer_w,
            drawer_h
        )

    def _show_format_banner(self, title, subtitle, accent_hex):
        self.banner_card.setStyleSheet(f"""
            QWidget#bannerCard {{
                background-color: rgba(12, 15, 22, 238);
                border: 1px solid {accent_hex};
                border-left: 5px solid {accent_hex};
                border-radius: 10px;
            }}
        """)
        self.banner_title.setStyleSheet(
            f"color: {accent_hex}; font-family: 'Segoe UI'; font-size: 14px; font-weight: 800; letter-spacing: 1.1px; background: transparent;"
        )
        self.banner_subtitle.setStyleSheet(
            "color: #D0D7DE; font-family: 'Segoe UI'; font-size: 11px; font-weight: 500; background: transparent;"
        )
        self.banner_title.setText(title)
        self.banner_subtitle.setText(subtitle)
        self._reposition_overlays()
        self.format_banner.show()
        self.format_banner.raise_()
        self.banner_timer.start(3000)

    def _hide_format_banner(self):
        self.format_banner.hide()

    def showEvent(self, event):
        super().showEvent(event)
        self._reposition_overlays()
        self.hud_window.show()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._reposition_overlays()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._reposition_overlays()

    def hideEvent(self, event):
        self.hud_window.hide()
        self.drawer.hide()
        self.format_banner.hide()
        super().hideEvent(event)

    def _init_mpv(self):
        wid = str(int(self.video_surface.winId()))
        spdif_codecs = "ac3,eac3,dts,dts-hd,truehd" if self.settings["audio_mode"] == "soundbar" else ""
        exclusive = "yes" if self.settings["audio_mode"] == "soundbar" else "no"
        initial_hint = "yes" if self.settings["hdr_output_mode"] == "hdr" else "no"

        buf_key = normalize_buffer_key(self.settings.get("smart_buffer", "2.5m"))
        buf_cfg = next((b for b in BUFFER_MODES if b[1] == buf_key), BUFFER_MODES[1])
        buf_secs, buf_bytes = buf_cfg[2], buf_cfg[3]

        kwargs = dict(
            wid=wid,
            vo="gpu-next",
            gpu_api=self.settings["gpu_api"],
            target_colorspace_hint=initial_hint,
            tone_mapping=self.settings["tone_mapping"],
            target_peak=self.settings["target_peak"],
            hdr_compute_peak="no",
            profile="high-quality",
            hwdec=self.settings["hwdec"],
            deband="yes" if self.settings["deband"] else "no",
            scale="ewa_lanczossharp",
            video_sync="display-resample" if self.settings["interpolation"] else "audio",
            interpolation="yes" if self.settings["interpolation"] else "no",
            tscale="oversample",
            audio_spdif=spdif_codecs,
            audio_exclusive=exclusive,
            alang="en,eng,hi,hin",
            audio_normalize_downmix="yes",
            volume=self.settings["volume"],
            volume_max=130,
            slang="en,eng",
            sub_auto="fuzzy",
            sub_font_size=self.settings["sub_size"],
            sub_color=self.settings["sub_color"],
            sub_border_size=2.5,
            sub_border_color="#000000",
            sub_shadow_offset=1,
            sub_shadow_color="#000000",
            sub_margin_y=35,
            osd_font="Consolas",
            osd_font_size=20,
            osd_color="#7EE787",
            osd_border_size=1.5,
            osd_back_color="#CC0A0D12",
            screenshot_directory=str(SCREENSHOT_DIR),
            screenshot_format="png",
            cache="yes",
            cache_pause="yes",
            cache_pause_initial="yes",
            cache_pause_wait=5,
            cache_secs=buf_secs,
            demuxer_readahead_secs=buf_secs,
            demuxer_max_bytes=buf_bytes,
            demuxer_max_back_bytes="30MiB",
            stream_lavf_o="reconnect=1,reconnect_streamed=1,reconnect_at_eof=1,reconnect_delay_max=3",
            network_timeout=15,
            keep_open="yes",
        )
        if self.settings["gpu_adapter"] != "Auto":
            kwargs["d3d11_adapter"] = self.settings["gpu_adapter"]

        self.player = mpv.MPV(**kwargs)
        self._apply_upscaler_mode(self.settings["upscaler"], notify=False)

        @self.player.property_observer("time-pos")
        def _on_time(_name, value):
            if value is not None:
                self.bridge.time_pos_changed.emit(float(value))

        @self.player.property_observer("duration")
        def _on_dur(_name, value):
            if value is not None:
                self.bridge.duration_changed.emit(float(value))

        @self.player.property_observer("pause")
        def _on_pause(_name, value):
            self.bridge.pause_changed.emit(bool(value))

        @self.player.property_observer("paused-for-cache")
        def _on_cache(_name, value):
            pct = self.player.cache_buffering_state or 0
            self.bridge.buffering_changed.emit(bool(value), int(pct))

        @self.player.property_observer("media-title")
        def _on_title(_name, value):
            if value:
                self.bridge.media_title_changed.emit(str(value))

        @self.player.property_observer("video-params")
        def _on_vparams(_name, value):
            if isinstance(value, dict):
                self.bridge.video_params_changed.emit(dict(value))

        self.osd_timer = QTimer(self)
        self.osd_timer.setInterval(500)
        self.osd_timer.timeout.connect(self._render_gpu_osd_stats)
        self.osd_timer.start()

    def _connect_signals(self):
        self.bridge.time_pos_changed.connect(self._update_time_ui)
        self.bridge.duration_changed.connect(self._update_duration_ui)
        self.bridge.pause_changed.connect(self._update_play_icon)
        self.bridge.buffering_changed.connect(self._update_buffering_ui)
        self.bridge.media_title_changed.connect(
            lambda t: self.setWindowTitle(f"{t} — CinemaOLED")
        )
        self.bridge.video_params_changed.connect(self._sync_hdr_colorspace)

    def _update_play_icon(self, is_paused):
        icon = QStyle.SP_MediaPlay if is_paused else QStyle.SP_MediaPause
        self.btn_play.setIcon(self.style().standardIcon(icon))

    # --- Format Detection, 3-Second TV Banner & Automatic SDR/HDR Switching ---
    def _detect_video_format_badge(self, vparams):
        cm = str(vparams.get("colormatrix", "")).lower()
        gamma = str(vparams.get("gamma", "")).lower()
        primaries = str(vparams.get("primaries", "")).lower()
        peak = self.settings["target_peak"]
        tm = self.settings["tone_mapping"].upper()

        dv_profile = None
        try:
            for t in (self.player.track_list or []):
                if t.get("type") == "video" and t.get("selected"):
                    dv_profile = t.get("dolby-vision-profile")
                    break
        except Exception:
            pass

        if cm == "dolbyvision" or dv_profile is not None or "dv" in str(vparams).lower():
            prof_str = f"Profile {dv_profile} · " if dv_profile is not None else ""
            return (
                "DOLBY VISION PLAYING",
                f"{prof_str}{tm} Dynamic Tone Mapping · {peak} nits",
                "#F5B041",
            )

        has_hdr10plus = False
        try:
            vout = self.player.video_out_params or {}
            if "2094" in str(vparams) or "2094" in str(vout) or "hdr10+" in self.current_media_path.lower() or "hdr10plus" in self.current_media_path.lower():
                has_hdr10plus = True
        except Exception:
            pass

        if has_hdr10plus:
            return (
                "HDR10+ PLAYING",
                f"Dynamic Tone Mapping ({tm}) · {peak} nits",
                "#38BDF8",
            )

        if gamma == "pq":
            return (
                "HDR10 PLAYING",
                f"BT.2020 PQ · Target Peak {peak} nits",
                "#58A6FF",
            )

        if gamma == "hlg":
            return (
                "HLG HDR PLAYING",
                f"Hybrid Log-Gamma · BT.2020 · {peak} nits",
                "#2DD4BF",
            )

        return (
            "SDR · BT.709 PLAYING",
            "Standard Dynamic Range · Accurate Gamma",
            "#94A3B8",
        )

    def _sync_hdr_colorspace(self, vparams):
        if not vparams:
            return
        gamma = str(vparams.get("gamma", "")).lower()
        primaries = str(vparams.get("primaries", "")).lower()
        cm = str(vparams.get("colormatrix", "")).lower()
        is_hdr_stream = (
            cm == "dolbyvision"
            or gamma in ("pq", "hlg")
            or (primaries == "bt.2020" and gamma not in ("bt.1886", "srgb", "gamma2.2", "gamma2.4"))
        )
        self.current_is_hdr = is_hdr_stream

        mode = self.settings["hdr_output_mode"]
        if mode == "auto":
            want_hdr_hint = "yes" if is_hdr_stream else "no"
        elif mode == "hdr":
            want_hdr_hint = "yes"
        else:
            want_hdr_hint = "no"

        try:
            if self.player["target-colorspace-hint"] != want_hdr_hint:
                self.player["target-colorspace-hint"] = want_hdr_hint
        except Exception:
            pass

        if not self.banner_shown_for_current and vparams.get("w"):
            self.banner_shown_for_current = True
            title, subtitle, accent = self._detect_video_format_badge(vparams)
            self._show_format_banner(title, subtitle, accent)

    def _on_hdr_mode_changed(self, idx):
        _, mode_key = HDR_OUTPUT_MODES[idx]
        self.settings["hdr_output_mode"] = mode_key
        save_json(SETTINGS_FILE, self.settings)
        vp = self.player.video_params or {}
        self._sync_hdr_colorspace(vp)

    # --- Live AI & Shader Upscaler Engine ---
    def _on_upscaler_changed(self, idx):
        _, mode_key = UPSCALER_MODES[idx]
        self.settings["upscaler"] = mode_key
        save_json(SETTINGS_FILE, self.settings)
        self._apply_upscaler_mode(mode_key, notify=True)

    def _apply_upscaler_mode(self, mode_key, notify=True):
        try:
            self.player["vf"] = ""
        except Exception:
            pass

        if mode_key == "lanczos":
            self.player["glsl-shaders"] = ""
            self.player["scale"] = "ewa_lanczossharp"
            if notify:
                self.player.show_text("Upscaler: EWA Lanczos Sharp (Default)", 1800)

        elif mode_key == "fsrcnnx":
            shader_path = SHADERS_DIR / "FSRCNNX_x2_8-0-4-1.glsl"
            if shader_path.exists():
                self.player["glsl-shaders"] = str(shader_path)
                if notify:
                    self.player.show_text("Upscaler: AI Neural Super-Res (FSRCNNX)", 1800)
            else:
                self.player["glsl-shaders"] = ""
                if notify:
                    self.player.show_text(f"Missing shader: {shader_path.name}", 2800)

        elif mode_key == "fsr1":
            shader_path = SHADERS_DIR / "FSR.glsl"
            if shader_path.exists():
                self.player["glsl-shaders"] = str(shader_path)
                if notify:
                    self.player.show_text("Upscaler: AMD FSR 1 Spatial", 1800)
            else:
                self.player["glsl-shaders"] = ""
                if notify:
                    self.player.show_text(f"Missing shader: {shader_path.name}", 2800)

        elif mode_key == "rtx_vsr":
            self.player["glsl-shaders"] = ""
            try:
                self.player["hwdec"] = "d3d11va"
                self.player["vf"] = "d3d11vpp=scale=2:nvidia-true-hdr=no"
                if notify:
                    self.player.show_text("Upscaler: NVIDIA RTX Video Super Resolution", 1800)
            except Exception:
                if notify:
                    self.player.show_text("RTX VSR requires an NVIDIA RTX GPU + d3d11va", 2500)

    # --- VLC-Style Aspect Ratio & Crop Engine ---
    def _on_aspect_changed(self, idx):
        label, ratio_val = VLC_ASPECT_RATIOS[idx]
        self.player["video-aspect-override"] = ratio_val
        self.btn_aspect.setText("Aspect: Auto" if idx == 0 else f"Aspect: {label}")
        self.player.show_text(f"Aspect Ratio: {label}", 1500)

    def _cycle_aspect_ratio(self):
        next_idx = (self.aspect_combo.currentIndex() + 1) % len(VLC_ASPECT_RATIOS)
        self.aspect_combo.setCurrentIndex(next_idx)

    def _on_crop_changed(self, idx):
        label, target_ratio = VLC_CROP_RATIOS[idx]
        if target_ratio is None:
            self.player["video-crop"] = ""
            self.btn_crop.setText("Crop: Off")
            self.player.show_text("Crop: Default (Off)", 1500)
            return

        w = int(self.player.width or 0)
        h = int(self.player.height or 0)
        if w <= 0 or h <= 0:
            self.player.show_text("Open a video first to apply crop", 1500)
            return

        src_ratio = w / float(h)
        if src_ratio > target_ratio:
            new_w = int(round(h * target_ratio))
            new_h = h
            x = max((w - new_w) // 2, 0)
            y = 0
        else:
            new_w = w
            new_h = int(round(w / target_ratio))
            x = 0
            y = max((h - new_h) // 2, 0)

        self.player["video-crop"] = f"{new_w}x{new_h}+{x}+{y}"
        self.btn_crop.setText(f"Crop: {label}")
        self.player.show_text(f"Crop: {label} ({new_w}x{new_h})", 1500)

    def _cycle_crop_ratio(self):
        next_idx = (self.crop_combo.currentIndex() + 1) % len(VLC_CROP_RATIOS)
        self.crop_combo.setCurrentIndex(next_idx)

    def _show_aspect_menu(self):
        menu = QMenu(self)
        cur = self.aspect_combo.currentIndex()
        for idx, (label, _) in enumerate(VLC_ASPECT_RATIOS):
            act = QAction(label, self, checkable=True)
            act.setChecked(idx == cur)
            act.triggered.connect(lambda checked=False, i=idx: self.aspect_combo.setCurrentIndex(i))
            menu.addAction(act)
        menu.exec(QCursor.pos())

    def _show_crop_menu(self):
        menu = QMenu(self)
        cur = self.crop_combo.currentIndex()
        for idx, (label, _) in enumerate(VLC_CROP_RATIOS):
            act = QAction(label, self, checkable=True)
            act.setChecked(idx == cur)
            act.triggered.connect(lambda checked=False, i=idx: self.crop_combo.setCurrentIndex(i))
            menu.addAction(act)
        menu.exec(QCursor.pos())

    # --- Working GPU-Layer HDR Stats ---
    def _cycle_stats_mode(self):
        self.stats_mode = (self.stats_mode + 1) % 3
        if self.stats_mode == 0:
            self.btn_stats.setText("HDR Stats: Off")
            self.player["osd-msg1"] = ""
            try:
                self.player.command("script-binding", "stats/display-stats-toggle")
            except Exception:
                pass
        elif self.stats_mode == 1:
            self.btn_stats.setText("HDR Stats: HUD")
            self._render_gpu_osd_stats()
        else:
            self.btn_stats.setText("HDR Stats: Full")
            self.player["osd-msg1"] = ""
            try:
                self.player.command("script-binding", "stats/display-stats-toggle")
            except Exception:
                pass

    def _render_gpu_osd_stats(self):
        if self.stats_mode != 1:
            return
        try:
            v_codec = self.player.video_codec or "Idle"
            w = self.player.width or 0
            h = self.player.height or 0
            fps = self.player.estimated_vf_fps or 0.0
            dropped = self.player.frame_drop_count or 0
            vp = self.player.video_params or {}
            cm = vp.get("colormatrix", "N/A")
            prim = vp.get("primaries", "N/A")
            gamma = vp.get("gamma", "N/A")
            max_luma = vp.get("max-luma", "N/A")
            a_codec = self.player.audio_codec_name or "N/A"
            hw = self.player.hwdec_current or "none"
            up_mode = self.settings["upscaler"].upper()
            out_state = "HDR" if self.player["target-colorspace-hint"] == "yes" else "SDR"
            buf_state = str(self.settings.get("smart_buffer", "2.5m")).upper()

            self.player["osd-msg1"] = (
                f"CinemaOLED Player Engine | {w}x{h} @ {fps:.2f} fps | Dropped: {dropped}\n"
                f"Color: {cm} / {prim} / {gamma} | Mastering Peak: {max_luma} nits | Output: {out_state}\n"
                f"Tone Map: {self.settings['tone_mapping']} -> {self.settings['target_peak']} nits | Upscaler: {up_mode} | Buf: {buf_state}\n"
                f"Video: {v_codec} [HW: {hw}] | Audio: {a_codec} ({self.settings['audio_mode'].upper()})"
            )
        except Exception:
            pass

    # --- Full Right-Click Context Menu ---
    def _show_context_menu(self, pos):
        menu = QMenu(self)

        act_play = QAction("Play / Pause (Space)", self)
        act_play.triggered.connect(self._toggle_pause)
        menu.addAction(act_play)

        act_stop = QAction("Stop", self)
        act_stop.triggered.connect(lambda: self.player.command("stop"))
        menu.addAction(act_stop)
        menu.addSeparator()

        open_menu = menu.addMenu("Open")
        a_file = QAction("Open File...", self)
        a_file.triggered.connect(self._browse_file)
        open_menu.addAction(a_file)
        a_clip = QAction("Open URL from Clipboard", self)
        a_clip.triggered.connect(lambda: self.open_media(QApplication.clipboard().text()))
        open_menu.addAction(a_clip)

        v_menu = menu.addMenu("Video")

        hdr_sub = v_menu.addMenu("HDR / SDR Output Mode")
        cur_hm = self.hdr_mode_combo.currentIndex()
        for idx, (label, _) in enumerate(HDR_OUTPUT_MODES):
            a = QAction(label, self, checkable=True)
            a.setChecked(idx == cur_hm)
            a.triggered.connect(lambda checked=False, i=idx: self.hdr_mode_combo.setCurrentIndex(i))
            hdr_sub.addAction(a)

        up_sub = v_menu.addMenu("AI & Shader Upscaler")
        cur_up = self.upscaler_combo.currentIndex()
        for idx, (label, _) in enumerate(UPSCALER_MODES):
            a = QAction(label, self, checkable=True)
            a.setChecked(idx == cur_up)
            a.triggered.connect(lambda checked=False, i=idx: self.upscaler_combo.setCurrentIndex(i))
            up_sub.addAction(a)

        asp_sub = v_menu.addMenu("Aspect Ratio (A)")
        cur_asp = self.aspect_combo.currentIndex()
        for idx, (label, _) in enumerate(VLC_ASPECT_RATIOS):
            a = QAction(label, self, checkable=True)
            a.setChecked(idx == cur_asp)
            a.triggered.connect(lambda checked=False, i=idx: self.aspect_combo.setCurrentIndex(i))
            asp_sub.addAction(a)

        crop_sub = v_menu.addMenu("Crop (C)")
        cur_crop = self.crop_combo.currentIndex()
        for idx, (label, _) in enumerate(VLC_CROP_RATIOS):
            a = QAction(label, self, checkable=True)
            a.setChecked(idx == cur_crop)
            a.triggered.connect(lambda checked=False, i=idx: self.crop_combo.setCurrentIndex(i))
            crop_sub.addAction(a)

        fit_sub = v_menu.addMenu("Window Fit")
        for lbl, idx in [("Best Fit (Default)", 0), ("Fill Screen (Pan-Scan)", 1),
                         ("Stretch to Window", 2), ("Unscaled (1:1)", 3)]:
            a = QAction(lbl, self)
            a.triggered.connect(lambda checked=False, i=idx: self.framing_combo.setCurrentIndex(i))
            fit_sub.addAction(a)

        zoom_sub = v_menu.addMenu("Zoom")
        for lbl, d in [("Zoom In (+)", 0.05), ("Zoom Out (-)", -0.05), ("Reset Zoom", None)]:
            a = QAction(lbl, self)
            a.triggered.connect(lambda checked=False, delta=d: self._set_zoom(0.0) if delta is None else self._adjust_zoom(delta))
            zoom_sub.addAction(a)

        v_menu.addSeparator()
        a_rot1 = QAction("Rotate Clockwise 90°", self)
        a_rot1.triggered.connect(self._rotate_cw)
        v_menu.addAction(a_rot1)
        a_rot2 = QAction("Rotate Counterclockwise 90°", self)
        a_rot2.triggered.connect(self._rotate_ccw)
        v_menu.addAction(a_rot2)
        v_menu.addSeparator()

        a_deb = QAction("Deband (B)", self, checkable=True)
        a_deb.setChecked(self.deband_check.isChecked())
        a_deb.triggered.connect(self.deband_check.setChecked)
        v_menu.addAction(a_deb)

        a_dei = QAction("Deinterlace (D)", self, checkable=True)
        a_dei.setChecked(self.deint_check.isChecked())
        a_dei.triggered.connect(self.deint_check.setChecked)
        v_menu.addAction(a_dei)
        v_menu.addSeparator()

        a_shot1 = QAction("Screenshot (S)", self)
        a_shot1.triggered.connect(lambda: self._take_screenshot("video"))
        v_menu.addAction(a_shot1)
        a_shot2 = QAction("Screenshot with Subtitles (Shift+S)", self)
        a_shot2.triggered.connect(lambda: self._take_screenshot("subtitles"))
        v_menu.addAction(a_shot2)

        a_menu = menu.addMenu("Audio")
        a_sb = QAction("Soundbar Bitstream (AC3/EAC3/DTS/TrueHD)", self, checkable=True)
        a_sb.setChecked(self.settings["audio_mode"] == "soundbar")
        a_sb.triggered.connect(lambda: self._set_audio_mode("soundbar"))
        a_menu.addAction(a_sb)

        a_hp = QAction("Earbuds / Stereo Downmix", self, checkable=True)
        a_hp.setChecked(self.settings["audio_mode"] == "headphones")
        a_hp.triggered.connect(lambda: self._set_audio_mode("headphones"))
        a_menu.addAction(a_hp)
        a_menu.addSeparator()

        dev_sub = a_menu.addMenu("Audio Output Devices")
        for dev in (self.player.audio_device_list or []):
            d_name = dev.get("name", "")
            d_desc = dev.get("description", d_name)
            act = QAction(d_desc, self, checkable=True)
            act.setChecked(self.player.audio_device == d_name)
            act.triggered.connect(lambda checked=False, n=d_name: setattr(self.player, "audio-device", n))
            dev_sub.addAction(act)

        a_mute = QAction("Mute / Unmute (M)", self)
        a_mute.triggered.connect(self._toggle_mute)
        a_menu.addAction(a_mute)

        s_menu = menu.addMenu("Subtitle")
        a_svis = QAction("Visible (V)", self, checkable=True)
        a_svis.setChecked(bool(self.player.sub_visibility))
        a_svis.triggered.connect(lambda c: setattr(self.player, "sub-visibility", "yes" if c else "no"))
        s_menu.addAction(a_svis)

        a_sload = QAction("Load External Subtitle...", self)
        a_sload.triggered.connect(self._load_external_sub)
        s_menu.addAction(a_sload)

        w_menu = menu.addMenu("Window & View")
        a_fs = QAction("Fullscreen (F)", self)
        a_fs.triggered.connect(self.toggle_fullscreen)
        w_menu.addAction(a_fs)

        a_top = QAction("Always on Top", self, checkable=True)
        a_top.setChecked(bool(self.windowFlags() & Qt.WindowStaysOnTopHint))
        a_top.triggered.connect(self._toggle_always_on_top)
        w_menu.addAction(a_top)

        a_stats = QAction("Cycle HDR / Playback Stats (I)", self)
        a_stats.triggered.connect(self._cycle_stats_mode)
        w_menu.addAction(a_stats)

        a_tosd = QAction("Show Time OSD (O)", self)
        a_tosd.triggered.connect(lambda: self.player.command("show-progress"))
        w_menu.addAction(a_tosd)

        menu.exec(self.video_surface.mapToGlobal(pos))

    # --- Media Loading, Stremio CLI & Resume ---
    def open_media(self, source):
        source = str(source).strip().strip('"')
        if not source:
            return
        self.current_media_path = source
        self.current_media_key = hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]
        self.banner_shown_for_current = False
        self.stall_seconds = 0
        self.last_cache_pct = -1
        self.buffer_label.setText(f"Buffering: {Path(source).name or source}")
        self.buffer_bar.setValue(0)
        self.buffer_strip.setVisible(True)
        self._reposition_overlays()
        self.crop_combo.setCurrentIndex(0)
        if self.settings["hdr_output_mode"] == "auto":
            self.player["target-colorspace-hint"] = "no"
        self.player.play(source)

        saved_pos = self.resume_db.get(self.current_media_key, 0)
        if saved_pos > 10:
            QTimer.singleShot(1200, lambda: self._restore_position(saved_pos))

    def _restore_position(self, pos):
        try:
            dur = self.player.duration or 0
            if dur > 0 and pos < (dur - 30):
                self.player.time_pos = pos
        except Exception:
            pass

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Video File", "",
            "Video & Playlist Files (*.mkv *.mp4 *.avi *.mov *.webm *.m2ts *.ts *.m3u *.m3u8);;All Files (*.*)"
        )
        if path:
            self.open_media(path)

    def _load_external_sub(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Subtitle File", "",
            "Subtitle Files (*.srt *.ass *.ssa *.vtt *.sub);;All Files (*.*)"
        )
        if path:
            self.player.sub_add(path)

    def _take_screenshot(self, mode="video"):
        try:
            self.player.command("screenshot", mode)
            self.player.show_text(f"Screenshot ({mode}) saved to {SCREENSHOT_DIR}", 2500)
        except Exception:
            pass

    # --- Live Engine & Video Controls ---
    def _on_gpu_changed(self, gpu_name):
        self.settings["gpu_adapter"] = gpu_name
        save_json(SETTINGS_FILE, self.settings)
        if gpu_name != "Auto":
            self.player["d3d11-adapter"] = gpu_name

    def _on_hwdec_changed(self, idx):
        modes = ["auto-copy", "d3d11va", "no"]
        mode = modes[idx]
        self.settings["hwdec"] = mode
        save_json(SETTINGS_FILE, self.settings)
        self.player["hwdec"] = mode
        self.player.show_text(f"Decoder: {mode}", 1500)

    def _on_buffer_mode_changed(self, idx):
        label, key, secs, max_bytes = BUFFER_MODES[idx]
        self.settings["smart_buffer"] = key
        save_json(SETTINGS_FILE, self.settings)
        self.player["cache-secs"] = secs
        self.player["demuxer-readahead-secs"] = secs
        self.player["demuxer-max-bytes"] = max_bytes

        if self.total_ram_gb <= 6 and key not in ("off", "2.5m"):
            self.player.show_text(
                f"Low RAM ({self.total_ram_gb} GB): 'Off' or '2.5 Min' recommended — Set to {label}", 2800
            )
        elif self.total_ram_gb <= 10 and key in ("10m", "15m"):
            self.player.show_text(
                f"Detected {self.total_ram_gb} GB RAM: '2.5 Min' or '5 Min' recommended — Set to {label}", 2800
            )
        else:
            self.player.show_text(f"Smart Buffer: {label}", 1800)

    def _on_tm_toggled(self, enabled):
        tm = "st2094-40" if enabled else "clip"
        self.settings["tone_mapping"] = tm
        save_json(SETTINGS_FILE, self.settings)
        self.player["tone-mapping"] = tm

    def _on_preset_selected(self, idx):
        presets = [1050, self.win_hdr_nits, 1500, 600, 150]
        self.peak_slider.setValue(presets[idx])

    def _on_peak_changed(self, nits):
        self.settings["target_peak"] = nits
        save_json(SETTINGS_FILE, self.settings)
        self.peak_label.setText(f"Target Peak: {nits} nits")
        self.player["target-peak"] = nits

    def _open_calibration_tool(self):
        dlg = HDRCalibrationDialog(self.settings["target_peak"], self.win_hdr_nits, self)
        dlg.nits_applied.connect(self.peak_slider.setValue)
        dlg.exec()

    def _on_motion_toggled(self, enabled):
        self.settings["interpolation"] = enabled
        save_json(SETTINGS_FILE, self.settings)
        self.player["video-sync"] = "display-resample" if enabled else "audio"
        self.player["interpolation"] = "yes" if enabled else "no"

    def _on_deband_toggled(self, enabled):
        self.settings["deband"] = enabled
        save_json(SETTINGS_FILE, self.settings)
        self.player["deband"] = "yes" if enabled else "no"

    def _on_framing_changed(self, idx):
        self.player["panscan"] = 1.0 if idx == 1 else 0.0
        self.player["keepaspect"] = "no" if idx == 2 else "yes"
        self.player["video-unscaled"] = "yes" if idx == 3 else "no"

    def _rotate_cw(self):
        cur = int(self.player.video_rotate or 0)
        self.player["video-rotate"] = (cur + 90) % 360

    def _rotate_ccw(self):
        cur = int(self.player.video_rotate or 0)
        self.player["video-rotate"] = (cur - 90) % 360

    def _adjust_zoom(self, delta):
        cur = float(self.player.video_zoom or 0.0)
        self._set_zoom(round(cur + delta, 2))

    def _set_zoom(self, val):
        self.player["video-zoom"] = val
        self.lbl_zoom.setText(f"Zoom: {val:+.2f}")

    def _on_speed_changed(self, idx):
        speeds = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0]
        self.player["speed"] = speeds[idx]

    def _adjust_delay(self, prop, delta):
        cur = float(self.player[prop] or 0.0)
        self._set_delay(prop, round(cur + delta, 2))

    def _set_delay(self, prop, val):
        self.player[prop] = val
        if prop == "audio-delay":
            self.lbl_adelay.setText(f"Audio Delay: {val:+.1f}s")
        else:
            self.lbl_sdelay.setText(f"Sub Delay: {val:+.1f}s")
        self.player.show_text(f"{prop}: {val:+.1f}s", 1200)

    def _set_audio_mode(self, mode):
        self.settings["audio_mode"] = mode
        save_json(SETTINGS_FILE, self.settings)
        self.btn_soundbar.setChecked(mode == "soundbar")
        self.btn_headphones.setChecked(mode == "headphones")
        if mode == "soundbar":
            self.player["audio-spdif"] = "ac3,eac3,dts,dts-hd,truehd"
            self.player["audio-exclusive"] = "yes"
        else:
            self.player["audio-spdif"] = ""
            self.player["audio-exclusive"] = "no"
            self.player["audio-normalize-downmix"] = "yes"
        self.player.show_text(f"Audio Mode: {mode.upper()}", 1500)

    def _on_sub_color_changed(self, idx):
        colors = ["#D0D0D0", "#FFFFFF", "#F5D76E"]
        self.settings["sub_color"] = colors[idx]
        save_json(SETTINGS_FILE, self.settings)
        self.player["sub-color"] = colors[idx]

    def _on_sub_size_changed(self, idx):
        sizes = [34, 40, 48, 56]
        self.settings["sub_size"] = sizes[idx]
        save_json(SETTINGS_FILE, self.settings)
        self.player["sub-font-size"] = sizes[idx]

    def _toggle_mute(self):
        muted = not bool(self.player.mute)
        self.player.mute = muted
        icon = QStyle.SP_MediaVolumeMuted if muted else QStyle.SP_MediaVolume
        self.btn_mute.setIcon(self.style().standardIcon(icon))

    def _on_volume_changed(self, val):
        self.settings["volume"] = val
        self.player["volume"] = val

    def _toggle_always_on_top(self, checked):
        self.setWindowFlag(Qt.WindowStaysOnTopHint, checked)
        self.show()
        self._reposition_overlays()

    # --- Track Popover Menus ---
    def _show_audio_menu(self):
        menu = QMenu(self)
        for t in (self.player.track_list or []):
            if t.get("type") == "audio":
                tid = t.get("id")
                lang = t.get("lang", "und").upper()
                codec = t.get("codec", "").upper()
                title = t.get("title", "")
                act = QAction(f"[{lang}] {codec} {title}".strip(), self, checkable=True)
                act.setChecked(bool(t.get("selected")))
                act.triggered.connect(lambda checked=False, i=tid: setattr(self.player, "aid", i))
                menu.addAction(act)
        menu.exec(QCursor.pos())

    def _show_sub_menu(self):
        menu = QMenu(self)
        off_act = QAction("Off (Disable Subtitles)", self, checkable=True)
        off_act.setChecked(self.player.sid in (False, "no", None))
        off_act.triggered.connect(lambda: setattr(self.player, "sid", "no"))
        menu.addAction(off_act)

        load_act = QAction("Load External Subtitle File...", self)
        load_act.triggered.connect(self._load_external_sub)
        menu.addAction(load_act)
        menu.addSeparator()

        for t in (self.player.track_list or []):
            if t.get("type") == "sub":
                tid = t.get("id")
                lang = t.get("lang", "und").upper()
                title = t.get("title", "")
                act = QAction(f"[{lang}] {title}".strip(), self, checkable=True)
                act.setChecked(bool(t.get("selected")))
                act.triggered.connect(lambda checked=False, i=tid: setattr(self.player, "sid", i))
                menu.addAction(act)
        menu.exec(QCursor.pos())

    def _show_chapter_menu(self):
        menu = QMenu(self)
        chapters = self.player.chapter_list or []
        if not chapters:
            menu.addAction(QAction("No Chapters Available", self, enabled=False))
        else:
            for idx, ch in enumerate(chapters):
                title = ch.get("title") or f"Chapter {idx + 1}"
                time_s = self._fmt_time(ch.get("time", 0))
                act = QAction(f"{time_s} — {title}", self)
                act.triggered.connect(lambda checked=False, c=idx: setattr(self.player, "chapter", c))
                menu.addAction(act)
        menu.exec(QCursor.pos())

    # --- UI Helpers ---
    def _toggle_pause(self):
        self.player.pause = not self.player.pause

    def _toggle_drawer(self):
        self._reposition_overlays()
        self.drawer.setVisible(self.btn_drawer.isChecked())

    @staticmethod
    def _fmt_time(sec):
        s = int(max(sec, 0))
        return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"

    def _update_time_ui(self, pos):
        self.lbl_time.setText(self._fmt_time(pos))
        dur = self.player.duration or 0
        if dur > 0 and not self.is_seeking:
            self.seek_slider.setValue(int((pos / dur) * 1000))
        if self.current_media_key and int(pos) % 5 == 0:
            self.resume_db[self.current_media_key] = pos

    def _update_duration_ui(self, dur):
        self.lbl_duration.setText(self._fmt_time(dur))

    def _update_buffering_ui(self, is_buffering, pct):
        was_visible = self.buffer_strip.isVisible()
        if is_buffering and pct < 100:
            self.buffer_bar.setValue(pct)
            self.buffer_strip.setVisible(True)
        else:
            self.buffer_strip.setVisible(False)
        if was_visible != self.buffer_strip.isVisible():
            self._reposition_overlays()

    def _check_stream_stall(self):
        try:
            is_paused_for_cache = bool(self.player.paused_for_cache)
            user_paused = bool(self.player.pause)
            if not is_paused_for_cache or user_paused:
                self.stall_seconds = 0
                self.last_cache_pct = -1
                return

            pct = int(self.player.cache_buffering_state or 0)
            if pct == self.last_cache_pct:
                self.stall_seconds += 1
            else:
                self.last_cache_pct = pct
                self.stall_seconds = 0

            if self.stall_seconds >= 8:
                self.stall_seconds = 0
                pos = float(self.player.time_pos or 0.0)
                self.player.show_text("Stream stalled — reconnecting automatically...", 2500)
                if self.current_media_path and pos > 1.0:
                    self.player.command("seek", pos, "absolute+exact")
                elif self.current_media_path:
                    self.player.command("loadfile", self.current_media_path, "replace")
        except Exception:
            pass

    def _on_seek_released(self):
        self.is_seeking = False
        dur = self.player.duration or 0
        if dur > 0:
            self.player.time_pos = (self.seek_slider.value() / 1000.0) * dur

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()
        self._wake_hud()

    def _wake_hud(self):
        self._reposition_overlays()
        if not self.hud_window.isVisible():
            self.hud_window.show()
        self.video_surface.unsetCursor()
        self.idle_timer.start()

    def _on_idle_timeout(self):
        if not self.isActiveWindow() and not self.hud_window.isActiveWindow() and not self.drawer.isActiveWindow():
            return
        if self.drawer.isVisible() or self.is_seeking:
            return
        if self.hud_window.geometry().contains(QCursor.pos()):
            return
        self.hud_window.hide()
        if self.isFullScreen():
            self.video_surface.setCursor(Qt.BlankCursor)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            self.open_media(urls[0].toLocalFile())

    def keyPressEvent(self, event):
        k = event.key()
        if k == Qt.Key_Space:
            self._toggle_pause()
        elif k == Qt.Key_F:
            self.toggle_fullscreen()
        elif k == Qt.Key_A:
            self._cycle_aspect_ratio()
        elif k == Qt.Key_C:
            self._cycle_crop_ratio()
        elif k == Qt.Key_I:
            self._cycle_stats_mode()
        elif k == Qt.Key_O:
            self.player.command("show-progress")
        elif k == Qt.Key_B:
            self.deband_check.toggle()
        elif k == Qt.Key_M:
            self._toggle_mute()
        elif k == Qt.Key_S:
            self._take_screenshot("video")
        elif k == Qt.Key_Left:
            self.player.command("seek", -10)
        elif k == Qt.Key_Right:
            self.player.command("seek", 10)
        elif k == Qt.Key_Escape and self.isFullScreen():
            self.toggle_fullscreen()

    def closeEvent(self, event):
        save_json(SETTINGS_FILE, self.settings)
        save_json(RESUME_FILE, self.resume_db)
        self.hud_window.close()
        self.drawer.close()
        self.format_banner.close()
        try:
            self.player.terminate()
        except Exception:
            pass
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    media_arg = sys.argv[1] if len(sys.argv) > 1 else None
    win = CinemaOLEDPlayer(initial_media=media_arg)
    win.show()
    sys.exit(app.exec())