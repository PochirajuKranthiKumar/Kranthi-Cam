"""PyQt6 Modern Dark-Navy Studio Window for Kranthi Cam v3.3 (Native Windows 11 Camera)."""

import io
from pathlib import Path
import sys
from typing import List, Tuple

import cv2
import numpy as np
import qrcode
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QIcon, QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame,
    QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget,
)

from kranthi_cam.network_server import KranthiNetworkServer, enumerate_audio_outputs
from kranthi_cam.usb_bridge import USBTransportBridge
from kranthi_cam.virtual_camera import check_driver_health, repair_virtual_camera_driver
from kranthi_cam.video_pipeline import StudioConfig, VideoPipeline
from kranthi_cam.virtual_camera import VirtualCameraAndRecorder


def get_bundled_resource_dir(subdir: str) -> str:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    target = base / subdir
    return str(target) if target.exists() else ""


def enumerate_display_resolutions() -> List[Tuple[str, int, int]]:
    """Collect display resolutions supported by connected display(s), sorted highest to lowest."""
    res_set = set()

    app = QApplication.instance()
    if app is not None:
        try:
            for scr in app.screens():
                geo = scr.geometry()
                if geo.width() >= 320 and geo.height() >= 240:
                    res_set.add((int(geo.width()), int(geo.height())))
                phys = scr.physicalSize()
                if phys.width() >= 320 and phys.height() >= 240:
                    res_set.add((int(phys.width()), int(phys.height())))
        except Exception:
            pass

    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class DEVMODEW(ctypes.Structure):
                _fields_ = [
                    ("dmDeviceName", wintypes.WCHAR * 32),
                    ("dmSpecVersion", wintypes.WORD),
                    ("dmDriverVersion", wintypes.WORD),
                    ("dmSize", wintypes.WORD),
                    ("dmDriverExtra", wintypes.WORD),
                    ("dmFields", wintypes.DWORD),
                    ("dmPositionX", wintypes.LONG),
                    ("dmPositionY", wintypes.LONG),
                    ("dmDisplayOrientation", wintypes.DWORD),
                    ("dmDisplayFixedOutput", wintypes.DWORD),
                    ("dmColor", wintypes.SHORT),
                    ("dmDuplex", wintypes.SHORT),
                    ("dmYResolution", wintypes.SHORT),
                    ("dmTTOption", wintypes.SHORT),
                    ("dmCollate", wintypes.SHORT),
                    ("dmFormName", wintypes.WCHAR * 32),
                    ("dmLogPixels", wintypes.WORD),
                    ("dmBitsPerPel", wintypes.DWORD),
                    ("dmPelsWidth", wintypes.DWORD),
                    ("dmPelsHeight", wintypes.DWORD),
                    ("dmDisplayFlags", wintypes.DWORD),
                    ("dmDisplayFrequency", wintypes.DWORD),
                ]

            enum_display_settings = ctypes.windll.user32.EnumDisplaySettingsW
            enum_display_settings.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DEVMODEW)]
            enum_display_settings.restype = wintypes.BOOL

            mode = DEVMODEW()
            mode.dmSize = ctypes.sizeof(DEVMODEW)
            idx = 0
            while enum_display_settings(None, idx, ctypes.byref(mode)):
                mw, mh = int(mode.dmPelsWidth), int(mode.dmPelsHeight)
                if 640 <= mw <= 7680 and 360 <= mh <= 4320:
                    res_set.add((mw, mh))
                idx += 1
                if idx > 2048:
                    break
        except Exception:
            pass

    if not res_set:
        res_set = {(1280, 720), (1920, 1080), (2560, 1440), (3840, 2160)}

    sorted_res = sorted(res_set, key=lambda pair: (pair[0] * pair[1], pair[0]), reverse=True)
    result: List[Tuple[str, int, int]] = []
    for w, h in sorted_res:
        tag = f"{w}×{h}"
        if w == 3840 and h == 2160:
            label = f"4K UHD ({tag})"
        elif w == 3440 and h == 1440:
            label = f"UWQHD ({tag})"
        elif w == 2560 and h == 1440:
            label = f"1440p QHD ({tag})"
        elif w == 1920 and h == 1080:
            label = f"1080p Full HD ({tag})"
        elif w == 1280 and h == 720:
            label = f"720p HD ({tag})"
        else:
            label = f"{h}p ({tag})"
        result.append((label, w, h))
    return result


STUDIO_QSS = """
QMainWindow, QWidget {
    background-color: #0A1124;
    color: #E2E8F0;
    font-family: 'Segoe UI';
    font-size: 13px;
}
QFrame#Card {
    background-color: #131D36;
    border: 1px solid #24355C;
    border-radius: 12px;
}
QFrame#DockBar {
    background-color: #131D36;
    border: 1px solid #24355C;
    border-radius: 12px;
}
QPushButton#CollapseHeader {
    background-color: transparent;
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    padding: 2px 4px;
    font-size: 14px;
    font-weight: 700;
    text-align: left;
}
QPushButton#CollapseHeader:hover {
    color: #FACC15;
    background-color: #1A2746;
}
QLabel#SectionTitle {
    color: #FFFFFF;
    font-size: 14px;
    font-weight: 700;
    background: transparent;
}
QLabel#MutedLabel {
    color: #94A3B8;
    font-size: 12px;
    background: transparent;
}
QLabel#ValueLabel {
    color: #F8FAFC;
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}
QPushButton {
    background-color: #1A2746;
    color: #F8FAFC;
    border: 1px solid #2D416E;
    border-radius: 8px;
    padding: 7px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #23345C;
    border-color: #3B82F6;
}
QPushButton:checked {
    background-color: #2563EB;
    border-color: #60A5FA;
    color: #FFFFFF;
}
QPushButton#PrimaryBtn {
    background-color: #2563EB;
    border: 1px solid #3B82F6;
    color: #FFFFFF;
}
QPushButton#PrimaryBtn:hover {
    background-color: #1D4ED8;
}
QPushButton#DangerBtn {
    background-color: #DC2626;
    border: 1px solid #EF4444;
    color: #FFFFFF;
}
QPushButton#DangerBtn:hover {
    background-color: #B91C1C;
}
QComboBox, QLineEdit {
    background-color: #0D162C;
    color: #F8FAFC;
    border: 1px solid #283A63;
    border-radius: 8px;
    padding: 6px 10px;
}
QComboBox:hover, QLineEdit:focus {
    border-color: #3B82F6;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QCheckBox {
    spacing: 8px;
    background: transparent;
    color: #E2E8F0;
    font-weight: 500;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #3B5284;
    background: #0D162C;
}
QCheckBox::indicator:checked {
    background: #2563EB;
    border-color: #60A5FA;
}
QSlider::groove:horizontal {
    height: 5px;
    background: #1E2D52;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #3B82F6;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #FACC15;
    border: 2px solid #0A1124;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    background: #0A1124;
    width: 8px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #24355C;
    border-radius: 4px;
    min-height: 24px;
}
QStatusBar {
    background-color: #080E1E;
    color: #94A3B8;
    border-top: 1px solid #1E2D52;
    font-size: 12px;
}
"""


class KranthiCamStudioWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Kranthi Cam Studio v5.0 — Native Windows 11 Camera")
        self.resize(1380, 840)
        self.setStyleSheet(STUDIO_QSS)

        ico_file = Path(get_bundled_resource_dir("assets")) / "kranthi_cam.ico"
        if ico_file.is_file():
            self.setWindowIcon(QIcon(str(ico_file)))

        self.cfg = StudioConfig()
        self.cfg.source_type = "mobile"
        self.server = KranthiNetworkServer()
        self.pipeline = VideoPipeline()
        self.output = VirtualCameraAndRecorder()
        self._last_frame = None
        self._torch_on = False
        self._blackout_on = False
        self._last_res_signature: List[Tuple[int, int]] = []
        self._stream_busy = False
        self._last_remote_stream_state = None
        self._last_rot_click_ts = 0.0
        self._rot_cooldown_remaining = 0
        self._rot_cooldown_timer = QTimer(self)
        self._rot_cooldown_timer.setInterval(1000)
        self._rot_cooldown_timer.timeout.connect(self._on_rot_cooldown_tick)
        self._last_lenses_sig: List[str] = []
        self._last_mics_sig: List[str] = []
        self._grade_sliders: List[Tuple[QSlider, QLabel, int]] = []

        self._build_ui()
        self.server.start()
        self._render_qr()

        self._frame_timer = QTimer(self)
        self._frame_timer.timeout.connect(self._on_tick)
        self._frame_timer.start(33)

        self._hud_timer = QTimer(self)
        self._hud_timer.timeout.connect(self._update_hud)
        self._hud_timer.start(500)

        QTimer.singleShot(300, self._try_auto_start_vcam)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(16, 12, 16, 10)
        outer.setSpacing(12)

        # 1. TOP HEADER BAR
        header = QHBoxLayout()
        header.setSpacing(12)

        brand_wrap = QWidget()
        brand_wrap.setStyleSheet("background:transparent;")
        brand_row = QHBoxLayout(brand_wrap)
        brand_row.setContentsMargins(0, 0, 0, 0)
        brand_row.setSpacing(10)

        logo_file = Path(get_bundled_resource_dir("assets")) / "kranthi_cam_icon.png"
        if logo_file.is_file():
            logo_badge = QLabel()
            logo_badge.setPixmap(
                QPixmap(str(logo_file)).scaled(42, 42, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            logo_badge.setFixedSize(44, 44)
            logo_badge.setStyleSheet("background:#131D36; border:1px solid #283A63; border-radius:22px; padding:2px;")
            brand_row.addWidget(logo_badge)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        brand_title = QLabel(
            "<span style='color:#FFFFFF;font-size:20px;font-weight:800;'>Kranthi-</span>"
            "<span style='color:#FACC15;font-size:20px;font-weight:800;'>Cam</span>"
        )
        brand_title.setStyleSheet("background:transparent;")
        brand_sub = QLabel("Smartphone Webcam")
        brand_sub.setStyleSheet("color:#94A3B8;font-size:11px;background:transparent;")
        brand_col.addWidget(brand_title)
        brand_col.addWidget(brand_sub)
        brand_row.addLayout(brand_col)

        header.addWidget(brand_wrap)
        header.addStretch(1)

        self.conn_pill = QLabel("● Waiting for Smartphone (Wi-Fi / LAN)")
        self.conn_pill.setStyleSheet(
            "background:#131D36; border:1px solid #283A63; border-radius:16px;"
            "padding:6px 14px; color:#93C5FD; font-weight:600;"
        )
        header.addWidget(self.conn_pill)

        self.vcam_pill = QLabel("● Camera: Off")
        self.vcam_pill.setStyleSheet(
            "background:#131D36; border:1px solid #283A63; border-radius:16px;"
            "padding:6px 14px; color:#94A3B8; font-weight:600;"
        )
        header.addWidget(self.vcam_pill)

        outer.addLayout(header)

        # 2. MAIN WORKSPACE (LEFT: PREVIEW + DOCK | RIGHT: STUDIO INSPECTOR)
        workspace = QHBoxLayout()
        workspace.setSpacing(14)

        left_col = QVBoxLayout()
        left_col.setSpacing(10)

        self.preview = QLabel("Starting Kranthi Cam Studio...")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(780, 460)
        self.preview.setStyleSheet(
            "background:#050914; border:1px solid #24355C; border-radius:14px;"
        )
        left_col.addWidget(self.preview, stretch=1)

        dock = QFrame()
        dock.setObjectName("DockBar")
        dock_l = QHBoxLayout(dock)
        dock_l.setContentsMargins(12, 10, 12, 10)
        dock_l.setSpacing(10)

        self.vcam_btn = QPushButton("Start Stream")
        self.vcam_btn.setObjectName("PrimaryBtn")
        self.vcam_btn.clicked.connect(self._toggle_vcam)
        dock_l.addWidget(self.vcam_btn)

        self.rec_btn = QPushButton("● Record MP4")
        self.rec_btn.clicked.connect(self._toggle_record)
        dock_l.addWidget(self.rec_btn)

        snap_btn = QPushButton("Snapshot")
        snap_btn.clicked.connect(self._take_snap)
        dock_l.addWidget(snap_btn)

        self.af_dock_btn = QPushButton("Auto-Framing")
        self.af_dock_btn.setCheckable(True)
        self.af_dock_btn.toggled.connect(self._sync_auto_frame)
        dock_l.addWidget(self.af_dock_btn)

        grid_btn = QPushButton("Grid")
        grid_btn.setCheckable(True)
        grid_btn.toggled.connect(lambda v: setattr(self.cfg, "show_grid", v))
        dock_l.addWidget(grid_btn)

        self.mute_dock_btn = QPushButton("Mic: On")
        self.mute_dock_btn.setCheckable(True)
        self.mute_dock_btn.toggled.connect(self._toggle_mic_mute)
        dock_l.addWidget(self.mute_dock_btn)

        self.mic_meter_lbl = QLabel("Audio: 0%")
        self.mic_meter_lbl.setStyleSheet("color:#93C5FD; font-family:Consolas; font-size:11px; padding:0 4px;")
        dock_l.addWidget(self.mic_meter_lbl)

        self.rot_dock_btn = QPushButton("Rotate: 0°")
        self.rot_dock_btn.clicked.connect(self._cycle_rotation)
        dock_l.addWidget(self.rot_dock_btn)

        dock_l.addStretch(1)

        fs_btn = QPushButton("Full Screen")
        fs_btn.clicked.connect(self._toggle_fullscreen)
        dock_l.addWidget(fs_btn)

        left_col.addWidget(dock)
        workspace.addLayout(left_col, stretch=3)

        # Right column: Scrollable Studio Inspector
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(410)
        inspector = QWidget()
        inspector.setStyleSheet("background: transparent;")
        insp_l = QVBoxLayout(inspector)
        insp_l.setContentsMargins(0, 0, 6, 0)
        insp_l.setSpacing(10)

        insp_l.addWidget(self._card_connection())
        insp_l.addWidget(self._card_camera_controls())
        insp_l.addWidget(self._card_color_grading())
        insp_l.addWidget(self._card_pairing_qr())
        insp_l.addStretch(1)

        scroll.setWidget(inspector)
        workspace.addWidget(scroll)
        outer.addLayout(workspace, stretch=1)

        self.statusBar().showMessage("Kranthi Cam Studio v5.0 • Ready")

    def _make_card(self, title: str, collapsible: bool = False, expanded: bool = True) -> Tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("Card")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(6)

        body = QWidget()
        body.setStyleSheet("background: transparent;")
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 4, 0, 2)
        body_lay.setSpacing(8)

        if collapsible:
            arrow = "▾ " if expanded else "▸ "
            btn = QPushButton(f"{arrow}{title}")
            btn.setObjectName("CollapseHeader")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            body.setVisible(expanded)

            def _toggle(_checked: bool = False, b: QWidget = body, hdr_btn: QPushButton = btn, lbl: str = title) -> None:
                now_vis = not b.isVisible()
                b.setVisible(now_vis)
                hdr_btn.setText(f"{'▾ ' if now_vis else '▸ '}{lbl}")

            btn.clicked.connect(_toggle)
            outer.addWidget(btn)
        else:
            hdr = QLabel(title)
            hdr.setObjectName("SectionTitle")
            outer.addWidget(hdr)

        outer.addWidget(body)
        return card, body_lay

    def _kv_row(self, parent_layout: QVBoxLayout, key: str, default_val: str) -> QLabel:
        row = QHBoxLayout()
        k_lbl = QLabel(key)
        k_lbl.setObjectName("MutedLabel")
        v_lbl = QLabel(default_val)
        v_lbl.setObjectName("ValueLabel")
        v_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        row.addWidget(k_lbl)
        row.addStretch(1)
        row.addWidget(v_lbl)
        parent_layout.addLayout(row)
        return v_lbl

    def _card_connection(self) -> QFrame:
        card, l = self._make_card("Connection & Device", collapsible=True, expanded=True)
        self.dev_val = self._kv_row(l, "Device:", "No Device Connected")
        self.stat_val = self._kv_row(l, "Stream:", "Standby")
        self.drv_val = self._kv_row(l, "Driver:", "Win11 Media Foundation")

        self.src_combo = QComboBox()
        self.src_combo.addItem("Source: Mobile App (Android / iOS)", "mobile")
        self.src_combo.setEnabled(False)
        l.addWidget(self.src_combo)

        self.phone_res_combo = QComboBox()
        self.phone_res_combo.addItem("Phone Quality: Waiting for phone...", None)
        self.phone_res_combo.activated.connect(self._on_phone_res_selected)
        l.addWidget(self.phone_res_combo)

        self.res_combo = QComboBox()
        display_modes = enumerate_display_resolutions()
        default_idx = 0
        for idx, (label, w, h) in enumerate(display_modes):
            self.res_combo.addItem(f"PC Output: {label}", (w, h))
            if (w, h) == (1280, 720):
                default_idx = idx
        self.res_combo.setCurrentIndex(default_idx)
        init_w, init_h = self.res_combo.currentData()
        self.cfg.out_width = init_w
        self.cfg.out_height = init_h
        self.res_combo.currentIndexChanged.connect(self._on_output_res_change)
        l.addWidget(self.res_combo)
        return card

    def _card_camera_controls(self) -> QFrame:
        card, l = self._make_card("Smartphone Camera Controls", collapsible=True, expanded=False)
        cam_lbl = QLabel("Mobile Camera:")
        cam_lbl.setObjectName("MutedLabel")
        l.addWidget(cam_lbl)
        self.phone_cam_combo = QComboBox()
        self.phone_cam_combo.addItem("Main Rear Cam (0)", "0")
        self.phone_cam_combo.addItem("Front Camera (1)", "1")
        self.phone_cam_combo.activated.connect(self._on_phone_cam_selected)
        l.addWidget(self.phone_cam_combo)

        mic_lbl = QLabel("Smartphone Microphone (for Calls):")
        mic_lbl.setObjectName("MutedLabel")
        l.addWidget(mic_lbl)
        self.phone_mic_combo = QComboBox()
        self.phone_mic_combo.addItem("Default Phone Microphone", 0)
        self.phone_mic_combo.activated.connect(self._on_phone_mic_selected)
        l.addWidget(self.phone_mic_combo)

        self.pc_mic_audio_cb = QCheckBox("Play Phone Mic Audio on PC")
        self.pc_mic_audio_cb.setChecked(True)
        self.pc_mic_audio_cb.toggled.connect(lambda v: (self.server.set_audio_output_enabled(v), self._send_cam_cfg({"mic_enabled": v})))
        l.addWidget(self.pc_mic_audio_cb)

        route_lbl = QLabel("Route Phone Mic To (Virtual Mic / Output):")
        route_lbl.setObjectName("MutedLabel")
        l.addWidget(route_lbl)
        self.audio_route_combo = QComboBox()
        for out_label, out_dev_idx, _is_vc in enumerate_audio_outputs():
            self.audio_route_combo.addItem(out_label, out_dev_idx)
        self.audio_route_combo.currentIndexChanged.connect(self._on_audio_route_changed)
        l.addWidget(self.audio_route_combo)

        drv_row = QHBoxLayout()
        _, drv_status_txt = check_driver_health()
        self.drv_health_lbl = QLabel(drv_status_txt)
        self.drv_health_lbl.setObjectName("MutedLabel")
        repair_drv_btn = QPushButton("Repair Driver")
        repair_drv_btn.clicked.connect(self._repair_driver_clicked)
        drv_row.addWidget(self.drv_health_lbl, stretch=1)
        drv_row.addWidget(repair_drv_btn)
        l.addLayout(drv_row)

        row2 = QHBoxLayout()
        torch_btn = QPushButton("Flash / Torch")
        torch_btn.clicked.connect(self._toggle_torch)
        self.rot_ctrl_btn = QPushButton("Rotate Camera (90°)")
        self.rot_ctrl_btn.clicked.connect(self._cycle_rotation)
        row2.addWidget(torch_btn)
        row2.addWidget(self.rot_ctrl_btn)
        l.addLayout(row2)

        self._slider(l, "Digital Zoom (%)", 100, 300, 100, lambda v: setattr(self.cfg, "zoom", v / 100.0))
        self._slider(l, "Manual ISO", 50, 3200, 200, lambda v: self._send_cam_cfg({"ae_mode": "manual", "iso": v}))
        self._slider(l, "White Balance (K)", 2500, 8500, 5500, lambda v: self._send_cam_cfg({"wb_mode": "manual", "wb_kelvin": v}))

        row3 = QHBoxLayout()
        m_cb = QCheckBox("Mirror")
        m_cb.toggled.connect(lambda v: setattr(self.cfg, "mirror_h", v))
        ae_auto = QPushButton("Reset Auto")
        ae_auto.clicked.connect(lambda: self._send_cam_cfg({"ae_mode": "auto", "focus_mode": "auto", "wb_mode": "auto"}))
        row3.addWidget(m_cb)
        row3.addStretch(1)
        row3.addWidget(ae_auto)
        l.addLayout(row3)
        return card

    def _card_color_grading(self) -> QFrame:
        card, l = self._make_card("Color Grading & 3D LUT", collapsible=True, expanded=False)
        self._grade_sliders.clear()

        s_bright, l_bright = self._slider(l, "Brightness", -80, 80, 0, lambda v: setattr(self.cfg, "brightness", float(v)))
        s_cont, l_cont = self._slider(l, "Contrast (%)", 50, 200, 100, lambda v: setattr(self.cfg, "contrast", v / 100.0))
        s_sat, l_sat = self._slider(l, "Saturation (%)", 0, 200, 100, lambda v: setattr(self.cfg, "saturation", v / 100.0))
        s_temp, l_temp = self._slider(l, "Temperature", -50, 50, 0, lambda v: setattr(self.cfg, "temperature", float(v)))
        s_sharp, l_sharp = self._slider(l, "Sharpen (%)", 0, 100, 0, lambda v: setattr(self.cfg, "sharpen", v / 100.0))
        s_lut, l_lut = self._slider(l, "LUT Intensity (%)", 0, 100, 80, lambda v: setattr(self.cfg, "lut_intensity", v / 100.0))

        self._grade_sliders = [
            (s_bright, l_bright, 0),
            (s_cont, l_cont, 100),
            (s_sat, l_sat, 100),
            (s_temp, l_temp, 0),
            (s_sharp, l_sharp, 0),
            (s_lut, l_lut, 80),
        ]

        reset_btn = QPushButton("Restore Default")
        reset_btn.clicked.connect(self._restore_default_grading)
        l.addWidget(reset_btn)
        return card

    def _restore_default_grading(self) -> None:
        self.cfg.brightness = 0.0
        self.cfg.contrast = 1.0
        self.cfg.saturation = 1.0
        self.cfg.temperature = 0.0
        self.cfg.sharpen = 0.0
        self.cfg.lut_intensity = 0.8
        for sl, val_lbl, default_val in self._grade_sliders:
            sl.blockSignals(True)
            sl.setValue(default_val)
            val_lbl.setText(str(default_val))
            sl.blockSignals(False)
        self.statusBar().showMessage("Color grading & LUT intensity restored to default", 2500)

    def _card_pairing_qr(self) -> QFrame:
        card, l = self._make_card("Pair Smartphone (Wi-Fi / LAN)", collapsible=True, expanded=True)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.qr_lbl = QLabel()
        self.qr_lbl.setFixedSize(184, 184)
        self.qr_lbl.setStyleSheet("background:#FFFFFF; border:2px solid #3B82F6; border-radius:10px; padding:6px;")
        self.qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.qr_lbl)

        info_col = QVBoxLayout()
        info_col.setSpacing(6)
        self.ip_lbl = QLabel(
            f"PC LAN IP:\n{self.server.lan_ip}\n\n"
            "Control Port: 8443\n"
            "Media Port: 8444"
        )
        self.ip_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.ip_lbl.setStyleSheet("color:#93C5FD; font-family:Consolas; font-size:12px; background:transparent;")
        info_col.addWidget(self.ip_lbl)
        info_col.addStretch(1)
        row.addLayout(info_col, stretch=1)
        l.addLayout(row)

        self.pair_hint_lbl = QLabel("Point Kranthi Cam on your phone at the QR code over the same Wi-Fi network for instant pairing.")
        self.pair_hint_lbl.setObjectName("MutedLabel")
        self.pair_hint_lbl.setWordWrap(True)
        l.addWidget(self.pair_hint_lbl)

        link_btn_row = QHBoxLayout()
        usb_btn = QPushButton("Enable USB (ADB)")
        usb_btn.clicked.connect(self._enable_usb_tunnel)
        ip_refresh_btn = QPushButton("Refresh IP")
        ip_refresh_btn.clicked.connect(self._refresh_lan_and_qr)
        link_btn_row.addWidget(usb_btn)
        link_btn_row.addWidget(ip_refresh_btn)
        l.addLayout(link_btn_row)
        return card

    def _slider(self, layout: QVBoxLayout, label: str, mn: int, mx: int, init: int, cb) -> Tuple[QSlider, QLabel]:
        row = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setObjectName("MutedLabel")
        val = QLabel(str(init))
        val.setObjectName("ValueLabel")
        row.addWidget(lbl)
        row.addStretch(1)
        row.addWidget(val)
        layout.addLayout(row)
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(mn, mx)
        sl.setValue(init)
        sl.valueChanged.connect(lambda v: (val.setText(str(v)), cb(v)))
        layout.addWidget(sl)
        return sl, val

    # ------------------------------------------------------------------
    # Actions & Live Telemetry
    # ------------------------------------------------------------------
    def _render_qr(self) -> None:
        qr = qrcode.QRCode(border=1, box_size=4)
        qr.add_data(self.server.qr_payload_json())
        qr.make(fit=True)
        buf = io.BytesIO()
        qr.make_image(fill_color="black", back_color="white").convert("RGB").save(buf, format="PNG")
        qimg = QImage.fromData(buf.getvalue(), "PNG")
        self.qr_lbl.setPixmap(QPixmap.fromImage(qimg).scaled(172, 172, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation))

    def _sync_auto_frame(self, enabled: bool) -> None:
        self.cfg.auto_frame_enabled = enabled
        if self.af_dock_btn.isChecked() != enabled:
            self.af_dock_btn.blockSignals(True)
            self.af_dock_btn.setChecked(enabled)
            self.af_dock_btn.blockSignals(False)

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _send_cam_cfg(self, patch: dict) -> None:
        msg = {"type": "set_camera_config"}
        msg.update(patch)
        self.server.send_control(msg)

    def _on_phone_cam_selected(self, idx: int) -> None:
        lens_id = self.phone_cam_combo.itemData(idx)
        if lens_id is not None:
            self._send_cam_cfg({"lens_id": str(lens_id)})

    def _on_phone_mic_selected(self, idx: int) -> None:
        mic_id = self.phone_mic_combo.itemData(idx)
        if mic_id is not None:
            self._send_cam_cfg({"mic_id": int(mic_id), "mic_enabled": True})

    def _on_phone_res_selected(self, idx: int) -> None:
        data = self.phone_res_combo.itemData(idx)
        if data and isinstance(data, tuple):
            w, h = data
            self._send_cam_cfg({"width": w, "height": h})
            self.statusBar().showMessage(f"Requested smartphone video quality: {w}×{h}", 3000)

    def _set_rotate_buttons_enabled(self, enabled: bool, remaining_sec: int = 0) -> None:
        cur_rot = int(getattr(self.cfg, "rotation", 0)) % 360
        if hasattr(self, "rot_dock_btn"):
            self.rot_dock_btn.setEnabled(enabled)
            if enabled:
                self.rot_dock_btn.setText(f"Rotate: {cur_rot}°")
            else:
                self.rot_dock_btn.setText(f"Rotate: {cur_rot}° ({remaining_sec}s)")
        if hasattr(self, "rot_ctrl_btn"):
            self.rot_ctrl_btn.setEnabled(enabled)
            if enabled:
                self.rot_ctrl_btn.setText("Rotate Camera (90°)")
            else:
                self.rot_ctrl_btn.setText(f"Wait {remaining_sec}s...")

    def _on_rot_cooldown_tick(self) -> None:
        if self._rot_cooldown_remaining > 1:
            self._rot_cooldown_remaining -= 1
            self._set_rotate_buttons_enabled(False, self._rot_cooldown_remaining)
        else:
            self._rot_cooldown_remaining = 0
            self._rot_cooldown_timer.stop()
            self._set_rotate_buttons_enabled(True, 0)
            self.statusBar().showMessage("Rotate button ready", 2000)

    def _cycle_rotation(self) -> None:
        import time
        now = time.monotonic()
        if self._rot_cooldown_remaining > 0 or (now - self._last_rot_click_ts) < 20.0:
            rem = max(1, int(round(20.0 - (now - self._last_rot_click_ts))))
            self.statusBar().showMessage(f"Please wait {rem}s before rotating again", 2000)
            return
        self._last_rot_click_ts = now
        cur_rot = int(getattr(self.cfg, "rotation", 0))
        next_rot = ((cur_rot // 90) * 90 + 90) % 360
        self.cfg.rotation = next_rot
        self._rot_cooldown_remaining = 20
        self._set_rotate_buttons_enabled(False, 20)
        self._rot_cooldown_timer.start()
        try:
            self._send_cam_cfg({"rotation_deg": next_rot, "rotation": next_rot})
        except Exception:
            pass
        self.statusBar().showMessage(f"Camera rotated to {next_rot}° (Rotate locked for 20s)", 3000)

    def _toggle_mic_mute(self, muted: bool) -> None:
        unmuted = not muted
        self.server.set_audio_output_enabled(unmuted)
        self._send_cam_cfg({"mic_enabled": unmuted})
        if hasattr(self, "pc_mic_audio_cb"):
            self.pc_mic_audio_cb.blockSignals(True)
            self.pc_mic_audio_cb.setChecked(unmuted)
            self.pc_mic_audio_cb.blockSignals(False)
        if hasattr(self, "mute_dock_btn"):
            self.mute_dock_btn.setText("Mic: Muted" if muted else "Mic: On")
        self.statusBar().showMessage("Phone microphone muted" if muted else "Phone microphone active", 2000)

    def _on_audio_route_changed(self, idx: int) -> None:
        dev_idx = self.audio_route_combo.itemData(idx)
        self.server.set_audio_output_device(dev_idx)
        self.statusBar().showMessage(f"Audio routed to: {self.audio_route_combo.currentText()}", 3000)

    def _repair_driver_clicked(self) -> None:
        ok, msg = repair_virtual_camera_driver()
        _, status_txt = check_driver_health()
        if hasattr(self, "drv_health_lbl"):
            self.drv_health_lbl.setText(status_txt)
        self.statusBar().showMessage(msg, 4500)

    def _enable_usb_tunnel(self) -> None:
        ok, msg = USBTransportBridge.enable_android_adb_tunnel(self.server.control_port, self.server.media_port)
        self.statusBar().showMessage(msg, 5000)
        if hasattr(self, "pair_hint_lbl"):
            self.pair_hint_lbl.setText(msg)

    def _refresh_lan_and_qr(self) -> None:
        ip = self.server.refresh_lan_ip()
        self._render_qr()
        if hasattr(self, "ip_lbl"):
            self.ip_lbl.setText(
                f"PC LAN IP:\n{ip}\n\n"
                f"Control Port: {self.server.control_port}\n"
                f"Media Port: {self.server.media_port}"
            )
        self.statusBar().showMessage(f"Refreshed LAN IP: {ip}", 2500)

    def _toggle_torch(self) -> None:
        self._torch_on = not self._torch_on
        self._send_cam_cfg({"torch": self._torch_on})

    def _toggle_blackout(self) -> None:
        self._blackout_on = not self._blackout_on
        self._send_cam_cfg({"blackout": self._blackout_on})

    def _on_output_res_change(self) -> None:
        data = self.res_combo.currentData()
        if data and isinstance(data, tuple):
            w, h = data
            self.cfg.out_width = int(w)
            self.cfg.out_height = int(h)

    def _try_auto_start_vcam(self) -> None:
        ok, msg = self.output.start_vcam(self.cfg.out_width, self.cfg.out_height, self.cfg.out_fps)
        self._sync_vcam_ui(ok, msg)

    def _sync_vcam_ui(self, active: bool, msg: str = "") -> None:
        if active:
            self.vcam_btn.setText("Stop Stream")
            self.vcam_btn.setObjectName("DangerBtn")
            self.vcam_pill.setText("● Stream: Live")
            self.vcam_pill.setStyleSheet(
                "background:#0F2E22; border:1px solid #22C55E; border-radius:16px;"
                "padding:6px 14px; color:#86EFAC; font-weight:700;"
            )
            self.drv_val.setText(self.output.active_backend_label or "Live")
        else:
            self.vcam_btn.setText("Start Stream")
            self.vcam_btn.setObjectName("PrimaryBtn")
            self.vcam_pill.setText("● Stream: Stopped")
            self.vcam_pill.setStyleSheet(
                "background:#131D36; border:1px solid #283A63; border-radius:16px;"
                "padding:6px 14px; color:#94A3B8; font-weight:600;"
            )
            self.drv_val.setText("Stopped")
        self.vcam_btn.style().unpolish(self.vcam_btn)
        self.vcam_btn.style().polish(self.vcam_btn)
        self.vcam_btn.update()

    def _toggle_vcam(self) -> None:
        if self._stream_busy:
            return
        self._stream_busy = True
        try:
            if self.output.stream_active:
                self.output.stop_vcam()
                self._sync_vcam_ui(False, "Stopped")
                self.statusBar().showMessage("Stream stopped", 2500)
            else:
                ok, msg = self.output.start_vcam(self.cfg.out_width, self.cfg.out_height, self.cfg.out_fps)
                self._sync_vcam_ui(ok, msg)
                self.statusBar().showMessage("Stream started", 2500)
        finally:
            self._stream_busy = False
        self._last_remote_stream_state = None
        self._last_rot_click_ts = 0.0
        self._rot_cooldown_remaining = 0
        self._rot_cooldown_timer = QTimer(self)
        self._rot_cooldown_timer.setInterval(1000)
        self._rot_cooldown_timer.timeout.connect(self._on_rot_cooldown_tick)

    def _toggle_record(self) -> None:
        if self.output.recording:
            self.output.stop_recording()
            self.rec_btn.setText("● Record MP4")
            self.rec_btn.setObjectName("")
        else:
            self.output.start_recording(self.cfg.out_width, self.cfg.out_height, self.cfg.out_fps)
            self.rec_btn.setText("■ Stop Recording")
            self.rec_btn.setObjectName("DangerBtn")
        self.rec_btn.style().unpolish(self.rec_btn)
        self.rec_btn.style().polish(self.rec_btn)

    def _take_snap(self) -> None:
        if self._last_frame is not None:
            p = self.output.save_snapshot(self._last_frame)
            self.statusBar().showMessage(f"Snapshot saved: {p}", 3500)

    def _on_tick(self) -> None:
        try:
            t = self.server.telemetry
            if t.connected and not self.output.stream_active and self._last_remote_stream_state is None:
                ok, msg = self.output.start_vcam(self.cfg.out_width, self.cfg.out_height, self.cfg.out_fps)
                self._sync_vcam_ui(ok, msg)

            raw = self.server.get_latest_frame() if self.output.stream_active else None
            try:
                processed = self.pipeline.process(raw, self.cfg)
            except Exception:
                processed = self.pipeline.process(None, self.cfg)

            if processed is None or processed.size == 0:
                self.preview.setText("Waiting for camera frames...")
                return

            self._last_frame = processed
            self.output.dispatch_frame(processed)

            rgb = np.ascontiguousarray(cv2.cvtColor(processed, cv2.COLOR_BGR2RGB))
            h, w, ch = rgb.shape
            qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
            self.preview.setPixmap(
                QPixmap.fromImage(qimg).scaled(
                    self.preview.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        except Exception as exc:
            self.preview.setText(f"Stream preview error: {exc}")

    def _update_hud(self) -> None:
        t = self.server.telemetry
        if t.connected:
            bat = f" · 🔋 {t.battery}%" if t.battery is not None else ""
            self.conn_pill.setText(f"● Connected — {t.device_name} (Wi-Fi / LAN){bat}")
            self.conn_pill.setStyleSheet(
                "background:#0F2E22; border:1px solid #22C55E; border-radius:16px;"
                "padding:6px 14px; color:#86EFAC; font-weight:600;"
            )
            self.dev_val.setText(t.device_name)
            if t.remote_streaming is not None and t.remote_streaming != self._last_remote_stream_state:
                self._last_remote_stream_state = t.remote_streaming
                if t.remote_streaming and not self.output.stream_active:
                    ok, msg = self.output.start_vcam(self.cfg.out_width, self.cfg.out_height, self.cfg.out_fps)
                    self._sync_vcam_ui(ok, msg)
                elif (not t.remote_streaming) and self.output.stream_active:
                    self.output.stop_vcam()
                    self._sync_vcam_ui(False, "Stopped")
            lens_sig = [str(x.get("id", "")) for x in t.lenses if isinstance(x, dict)]
            if lens_sig and lens_sig != self._last_lenses_sig:
                self._last_lenses_sig = lens_sig
                self.phone_cam_combo.blockSignals(True)
                self.phone_cam_combo.clear()
                for x in t.lenses:
                    lid = str(x.get("id", "0"))
                    lname = str(x.get("name", f"Camera {lid}"))
                    self.phone_cam_combo.addItem(lname, lid)
                self.phone_cam_combo.blockSignals(False)

            mic_sig = [str(m.get("id", "")) for m in t.microphones if isinstance(m, dict)]
            if mic_sig and mic_sig != self._last_mics_sig:
                self._last_mics_sig = mic_sig
                self.phone_mic_combo.blockSignals(True)
                self.phone_mic_combo.clear()
                for m in t.microphones:
                    mid = int(m.get("id", 0))
                    mname = str(m.get("name", f"Mic {mid}"))
                    self.phone_mic_combo.addItem(mname, mid)
                self.phone_mic_combo.blockSignals(False)
            if hasattr(self, "mic_meter_lbl"):
                self.mic_meter_lbl.setText(f"Audio: {t.audio_level_pct}%")
            self.stat_val.setText(f"{t.width}×{t.height} @ {t.fps:.1f} FPS")
            self.statusBar().showMessage(
                f"Kranthi Cam Studio v5.0 • {t.device_name} (Wi-Fi / LAN) • {t.width}×{t.height} @ {t.fps:.1f}fps • Output {self.cfg.out_width}×{self.cfg.out_height}"
            )
            sig = [(int(r.get("width", 0)), int(r.get("height", 0))) for r in t.supported_resolutions]
            if sig and sig != self._last_res_signature:
                self._last_res_signature = sig
                self.phone_res_combo.blockSignals(True)
                self.phone_res_combo.clear()
                for r in t.supported_resolutions:
                    w, h = int(r.get("width", 0)), int(r.get("height", 0))
                    lbl = r.get("label", f"{w}×{h}")
                    self.phone_res_combo.addItem(f"Phone: {lbl}", (w, h))
                self.phone_res_combo.blockSignals(False)
        else:
            self.conn_pill.setText("● Waiting for Smartphone (Wi-Fi / LAN)")
            self.conn_pill.setStyleSheet(
                "background:#131D36; border:1px solid #283A63; border-radius:16px;"
                "padding:6px 14px; color:#93C5FD; font-weight:600;"
            )
            self.dev_val.setText("No Device Connected")
            self.stat_val.setText("Standby")

    def closeEvent(self, event) -> None:
        self._frame_timer.stop()
        self._hud_timer.stop()
        self.output.shutdown()
        self.server.stop()
        super().closeEvent(event)


def launch() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KranthiCam.Studio.2")
        except Exception:
            pass
    app = QApplication(sys.argv)
    ico_file = Path(get_bundled_resource_dir("assets")) / "kranthi_cam.ico"
    if ico_file.is_file():
        app.setWindowIcon(QIcon(str(ico_file)))
    win = KranthiCamStudioWindow()
    win.show()
    sys.exit(app.exec())
