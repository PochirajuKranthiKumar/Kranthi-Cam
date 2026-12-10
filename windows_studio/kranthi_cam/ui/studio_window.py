"""PyQt6 Modern Dark-Navy Studio Window for Kranthi Cam v3.2 (Native Windows 11 Camera)."""

import io
from pathlib import Path
import sys
from typing import List, Optional, Tuple

import cv2
import numpy as np
import qrcode
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QIcon, QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame,
    QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget,
)

from kranthi_cam.network_server import KranthiNetworkServer
from kranthi_cam.video_pipeline import StudioConfig, VideoPipeline
from kranthi_cam.virtual_camera import VirtualCameraAndRecorder


def get_bundled_resource_dir(subdir: str) -> str:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    target = base / subdir
    return str(target) if target.exists() else ""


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
        self.setWindowTitle("Kranthi Cam Studio v3.2 — Native Windows 11 Camera")
        self.resize(1380, 840)
        self.setStyleSheet(STUDIO_QSS)

        ico_file = Path(get_bundled_resource_dir("assets")) / "kranthi_cam.ico"
        if ico_file.is_file():
            self.setWindowIcon(QIcon(str(ico_file)))

        self.cfg = StudioConfig()
        self.server = KranthiNetworkServer()
        self.pipeline = VideoPipeline()
        self.output = VirtualCameraAndRecorder()
        self._webcam: Optional[cv2.VideoCapture] = None
        self._last_frame: Optional[np.ndarray] = None
        self._torch_on = False
        self._blackout_on = False
        self._last_res_signature: List[Tuple[int, int]] = []

        self._build_ui()
        self.server.start()
        self._render_qr()

        self._frame_timer = QTimer(self)
        self._frame_timer.timeout.connect(self._on_tick)
        self._frame_timer.start(33)

        self._hud_timer = QTimer(self)
        self._hud_timer.timeout.connect(self._update_hud)
        self._hud_timer.start(500)

        QTimer.singleShot(600, self._try_auto_start_vcam)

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

        brand = QLabel()
        logo_file = Path(get_bundled_resource_dir("assets")) / "header_logo.png"
        if logo_file.is_file():
            brand.setPixmap(QPixmap(str(logo_file)).scaledToHeight(44, Qt.TransformationMode.SmoothTransformation))
        else:
            brand.setText("<span style='color:#FFFFFF;font-size:20px;font-weight:800;'>Kranthi-</span>"
                          "<span style='color:#FACC15;font-size:20px;font-weight:800;'>Cam</span>")
        header.addWidget(brand)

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

        self.vcam_btn = QPushButton("Start 'Kranthi Cam' Camera")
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

        self.statusBar().showMessage("Kranthi Cam Studio v3.2 • Ready")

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
        self.src_combo.addItem("Source: Local USB Webcam #0", "webcam:0")
        self.src_combo.addItem("Source: Standby Slate", "standby")
        self.src_combo.currentIndexChanged.connect(self._on_source_change)
        l.addWidget(self.src_combo)

        self.phone_res_combo = QComboBox()
        self.phone_res_combo.addItem("Phone Quality: Waiting for phone...", None)
        self.phone_res_combo.activated.connect(self._on_phone_res_selected)
        l.addWidget(self.phone_res_combo)

        self.res_combo = QComboBox()
        self.res_combo.addItem("PC Output: 720p (1280×720)", (1280, 720))
        self.res_combo.addItem("PC Output: 1080p (1920×1080)", (1920, 1080))
        self.res_combo.currentIndexChanged.connect(self._on_output_res_change)
        l.addWidget(self.res_combo)
        return card

    def _card_camera_controls(self) -> QFrame:
        card, l = self._make_card("Smartphone Camera Controls", collapsible=True, expanded=False)
        row = QHBoxLayout()
        b_rear = QPushButton("Rear Lens (0)")
        b_rear.clicked.connect(lambda: self._send_cam_cfg({"lens_id": "0"}))
        b_front = QPushButton("Front Lens (1)")
        b_front.clicked.connect(lambda: self._send_cam_cfg({"lens_id": "1"}))
        row.addWidget(b_rear)
        row.addWidget(b_front)
        l.addLayout(row)

        row2 = QHBoxLayout()
        torch_btn = QPushButton("Flash / Torch")
        torch_btn.clicked.connect(self._toggle_torch)
        blk_btn = QPushButton("OLED Blackout")
        blk_btn.clicked.connect(self._toggle_blackout)
        row2.addWidget(torch_btn)
        row2.addWidget(blk_btn)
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
        self._slider(l, "Brightness", -80, 80, 0, lambda v: setattr(self.cfg, "brightness", float(v)))
        self._slider(l, "Contrast (%)", 50, 200, 100, lambda v: setattr(self.cfg, "contrast", v / 100.0))
        self._slider(l, "Saturation (%)", 0, 200, 100, lambda v: setattr(self.cfg, "saturation", v / 100.0))
        self._slider(l, "Temperature", -50, 50, 0, lambda v: setattr(self.cfg, "temperature", float(v)))
        self._slider(l, "Sharpen (%)", 0, 100, 0, lambda v: setattr(self.cfg, "sharpen", v / 100.0))

        row = QHBoxLayout()
        lut_btn = QPushButton("Load 3D LUT (.cube)")
        lut_btn.clicked.connect(self._pick_lut)
        clr_btn = QPushButton("Clear LUT")
        clr_btn.clicked.connect(lambda: setattr(self.cfg, "lut_path", ""))
        row.addWidget(lut_btn)
        row.addWidget(clr_btn)
        l.addLayout(row)
        self._slider(l, "LUT Intensity (%)", 0, 100, 80, lambda v: setattr(self.cfg, "lut_intensity", v / 100.0))
        return card

    def _card_pairing_qr(self) -> QFrame:
        card, l = self._make_card("Pair Smartphone (Wi-Fi / LAN)", collapsible=True, expanded=True)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.qr_lbl = QLabel()
        self.qr_lbl.setFixedSize(140, 140)
        self.qr_lbl.setStyleSheet("background:#FFFFFF; border-radius:8px; padding:4px;")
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

        self.pair_hint_lbl = QLabel("Scan QR in Kranthi Cam Android app or enter the PC LAN IP above to connect over Wi-Fi.")
        self.pair_hint_lbl.setObjectName("MutedLabel")
        self.pair_hint_lbl.setWordWrap(True)
        l.addWidget(self.pair_hint_lbl)
        return card

    def _slider(self, layout: QVBoxLayout, label: str, mn: int, mx: int, init: int, cb) -> None:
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
        self.qr_lbl.setPixmap(QPixmap.fromImage(qimg).scaled(130, 130, Qt.AspectRatioMode.KeepAspectRatio))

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

    def _on_phone_res_selected(self, idx: int) -> None:
        data = self.phone_res_combo.itemData(idx)
        if data and isinstance(data, tuple):
            w, h = data
            self._send_cam_cfg({"width": w, "height": h})
            self.statusBar().showMessage(f"Requested smartphone video quality: {w}×{h}", 3000)

    def _toggle_torch(self) -> None:
        self._torch_on = not self._torch_on
        self._send_cam_cfg({"torch": self._torch_on})

    def _toggle_blackout(self) -> None:
        self._blackout_on = not self._blackout_on
        self._send_cam_cfg({"blackout": self._blackout_on})

    def _pick_lut(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Select 3D LUT", get_bundled_resource_dir("luts"), "Cube LUT (*.cube)")
        if p:
            self.cfg.lut_path = p

    def _on_source_change(self) -> None:
        src = self.src_combo.currentData()
        self.cfg.source_type = src
        if self._webcam:
            self._webcam.release()
            self._webcam = None
        if src.startswith("webcam:"):
            self._webcam = cv2.VideoCapture(int(src.split(":")[1]), cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)

    def _on_output_res_change(self) -> None:
        w, h = self.res_combo.currentData()
        self.cfg.out_width = w
        self.cfg.out_height = h

    def _try_auto_start_vcam(self) -> None:
        ok, msg = self.output.start_vcam(self.cfg.out_width, self.cfg.out_height, self.cfg.out_fps)
        self._sync_vcam_ui(ok, msg)

    def _sync_vcam_ui(self, active: bool, msg: str) -> None:
        if active:
            self.vcam_btn.setText("Stop 'Kranthi Cam' Camera")
            self.vcam_btn.setObjectName("DangerBtn")
            self.vcam_pill.setText(f"● {self.output.active_device_name} (LIVE)")
            self.vcam_pill.setStyleSheet(
                "background:#0F2E22; border:1px solid #22C55E; border-radius:16px;"
                "padding:6px 14px; color:#86EFAC; font-weight:700;"
            )
            self.drv_val.setText(self.output.active_backend_label or "Active")
        else:
            self.vcam_btn.setText("Start 'Kranthi Cam' Camera")
            self.vcam_btn.setObjectName("PrimaryBtn")
            self.vcam_pill.setText("● Camera: Off")
            self.vcam_pill.setStyleSheet(
                "background:#131D36; border:1px solid #283A63; border-radius:16px;"
                "padding:6px 14px; color:#94A3B8; font-weight:600;"
            )
            self.drv_val.setText("Stopped")
            if msg:
                self.pair_hint_lbl.setText(msg)
        self.vcam_btn.style().unpolish(self.vcam_btn)
        self.vcam_btn.style().polish(self.vcam_btn)

    def _toggle_vcam(self) -> None:
        if self.output.vcam_active:
            self.output.stop_vcam()
            self._sync_vcam_ui(False, "")
        else:
            ok, msg = self.output.start_vcam(self.cfg.out_width, self.cfg.out_height, self.cfg.out_fps)
            self._sync_vcam_ui(ok, msg)
            if not ok:
                QMessageBox.warning(self, "Kranthi Cam Native Camera", msg)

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
        raw = None
        if self.cfg.source_type == "mobile":
            raw = self.server.get_latest_frame()
        elif self.cfg.source_type.startswith("webcam:") and self._webcam and self._webcam.isOpened():
            ok, f = self._webcam.read()
            raw = f if ok else None

        processed = self.pipeline.process(raw, self.cfg)
        self._last_frame = processed
        self.output.dispatch_frame(processed)

        rgb = cv2.cvtColor(processed, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
        self.preview.setPixmap(QPixmap.fromImage(qimg).scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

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
            self.stat_val.setText(f"{t.width}×{t.height} @ {t.fps:.1f} FPS")
            self.statusBar().showMessage(
                f"Kranthi Cam Studio v3.2 • {t.device_name} (Wi-Fi / LAN) • {t.width}×{t.height} @ {t.fps:.1f}fps • Output {self.cfg.out_width}×{self.cfg.out_height}"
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
        if self._webcam:
            self._webcam.release()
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
