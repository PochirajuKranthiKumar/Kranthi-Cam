"""Simplified Kranthi Cam Studio window (Tkinter)."""

import io
import json
import tkinter as tk
from tkinter import messagebox
from typing import Optional

import cv2
from PIL import Image, ImageTk
import qrcode

from kranthi_cam.network_server import KranthiNetworkServer
from kranthi_cam.video_pipeline import StudioConfig, VideoPipeline
from kranthi_cam.virtual_camera import VirtualCameraAndRecorder


class StudioWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Kranthi Cam Studio — Native Windows 11 Camera")
        self.root.geometry("1220x740")
        self.root.configure(bg="#0d1117")

        self.server = KranthiNetworkServer()
        self.pipeline = VideoPipeline()
        self.cfg = StudioConfig()
        self.vcam = VirtualCameraAndRecorder()

        self._paused = False
        self._was_connected = False
        self._vcam_started = False
        self._latest_display_frame = None
        self._preview_photo: Optional[ImageTk.PhotoImage] = None
        self._qr_photo: Optional[ImageTk.PhotoImage] = None

        self._build_ui()
        self._render_qr()

        self.server.start()
        self.root.protocol("WM_DELETE_WINDOW", self.on_exit)
        self._poll_loop()

    def _build_ui(self) -> None:
        # Top bar
        top_bar = tk.Frame(self.root, bg="#161b22", padx=12, pady=8)
        top_bar.pack(fill=tk.X)

        self.title_lbl = tk.Label(
            top_bar,
            text="Kranthi-Cam  |  Smartphone Webcam (Wi-Fi)",
            bg="#161b22",
            fg="#f0f6fc",
            font=("Segoe UI", 12, "bold"),
        )
        self.title_lbl.pack(side=tk.LEFT)

        self.status_badge = tk.Label(
            top_bar,
            text="Waiting for Smartphone (Wi-Fi / LAN)",
            bg="#1f2937",
            fg="#93c5fd",
            padx=10,
            pady=4,
            font=("Segoe UI", 9, "bold"),
        )
        self.status_badge.pack(side=tk.RIGHT, padx=(6, 0))

        self.mode_badge = tk.Label(
            top_bar,
            text="Max Wi-Fi Quality (Highest Res)",
            bg="#14532d",
            fg="#86efac",
            padx=10,
            pady=4,
            font=("Segoe UI", 9, "bold"),
        )
        self.mode_badge.pack(side=tk.RIGHT)

        # Main body: preview on left, simple controls on right
        body = tk.Frame(self.root, bg="#0d1117", padx=10, pady=10)
        body.pack(fill=tk.BOTH, expand=True)

        self.preview_lbl = tk.Label(body, bg="#090c10")
        self.preview_lbl.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        sidebar = tk.Frame(body, bg="#161b22", width=310, padx=12, pady=12)
        sidebar.pack(side=tk.RIGHT, fill=tk.Y, padx=(10, 0))
        sidebar.pack_propagate(False)

        # Connection info
        tk.Label(sidebar, text="Connection Device", bg="#161b22", fg="#f0f6fc", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.device_lbl = tk.Label(sidebar, text="Device: No Device Connected", bg="#161b22", fg="#c9d1d9", font=("Segoe UI", 9))
        self.device_lbl.pack(anchor="w", pady=(4, 2))
        self.res_lbl = tk.Label(sidebar, text="Stream: Standby", bg="#161b22", fg="#8b949e", font=("Segoe UI", 9))
        self.res_lbl.pack(anchor="w", pady=(0, 10))

        # Camera switch
        tk.Label(sidebar, text="Camera Switch", bg="#161b22", fg="#f0f6fc", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        cam_row = tk.Frame(sidebar, bg="#161b22")
        cam_row.pack(fill=tk.X, pady=(6, 12))
        tk.Button(cam_row, text="Front Camera", command=lambda: self._switch_camera("front"), bg="#21262d", fg="#f0f6fc", relief=tk.FLAT, pady=6).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        tk.Button(cam_row, text="Rear Camera", command=lambda: self._switch_camera("back"), bg="#21262d", fg="#f0f6fc", relief=tk.FLAT, pady=6).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))

        # Battery / quality optimization toggle
        tk.Label(sidebar, text="Mobile Battery & Quality", bg="#161b22", fg="#f0f6fc", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.opt_btn = tk.Button(
            sidebar,
            text="Optimize Battery (Basic Quality)",
            command=self._toggle_optimization,
            bg="#2563eb",
            fg="#ffffff",
            relief=tk.FLAT,
            pady=8,
            font=("Segoe UI", 9, "bold"),
        )
        self.opt_btn.pack(fill=tk.X, pady=(6, 4))
        self.opt_hint = tk.Label(
            sidebar,
            text="Default: Highest resolution & max Wi-Fi.",
            bg="#161b22",
            fg="#8b949e",
            font=("Segoe UI", 8),
            wraplength=280,
            justify=tk.LEFT,
        )
        self.opt_hint.pack(anchor="w", pady=(0, 12))

        # Wi-Fi QR pairing
        tk.Label(sidebar, text="Pair Smartphone (Wi-Fi / LAN)", bg="#161b22", fg="#f0f6fc", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.qr_lbl = tk.Label(sidebar, bg="#161b22")
        self.qr_lbl.pack(pady=(6, 4))
        tk.Label(
            sidebar,
            text=f"IP: {self.server.lan_ip}\nControl: {self.server.control_port} | Media: {self.server.media_port}",
            bg="#161b22",
            fg="#8b949e",
            font=("Segoe UI", 8),
            justify=tk.CENTER,
        ).pack()

        # Bottom action bar
        bottom = tk.Frame(self.root, bg="#161b22", padx=12, pady=8)
        bottom.pack(fill=tk.X)

        tk.Button(bottom, text="Exit App", command=self.on_exit, bg="#dc2626", fg="#ffffff", relief=tk.FLAT, padx=12, pady=6).pack(side=tk.LEFT, padx=(0, 6))
        self.rec_btn = tk.Button(bottom, text="Record MP4", command=self._toggle_record, bg="#21262d", fg="#f0f6fc", relief=tk.FLAT, padx=12, pady=6)
        self.rec_btn.pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(bottom, text="Snapshot", command=self._take_snapshot, bg="#21262d", fg="#f0f6fc", relief=tk.FLAT, padx=12, pady=6).pack(side=tk.LEFT, padx=(0, 6))
        self.pause_btn = tk.Button(bottom, text="Pause Stream", command=self._toggle_pause, bg="#21262d", fg="#f0f6fc", relief=tk.FLAT, padx=12, pady=6)
        self.pause_btn.pack(side=tk.LEFT)
        tk.Button(bottom, text="Full Screen", command=self._toggle_fullscreen, bg="#21262d", fg="#f0f6fc", relief=tk.FLAT, padx=12, pady=6).pack(side=tk.RIGHT)

    def _render_qr(self) -> None:
        try:
            payload = json.loads(self.server.qr_payload_json())
            img = qrcode.make(json.dumps(payload, separators=(",", ":")))
            img = img.resize((130, 130))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            buf.seek(0)
            pil_img = Image.open(buf)
            self._qr_photo = ImageTk.PhotoImage(pil_img)
            self.qr_lbl.configure(image=self._qr_photo)
        except Exception:
            pass

    def _switch_camera(self, facing: str) -> None:
        self.server.set_camera_facing(facing)

    def _toggle_optimization(self) -> None:
        next_low_battery = not self.server.low_battery_mode
        self.server.set_low_battery_mode(next_low_battery)
        self.vcam.set_optimization_mode(next_low_battery)
        self.cfg.apply_quality_mode(next_low_battery, highest_res=self.server.highest_resolution)
        self._sync_mode_ui()

    def _sync_mode_ui(self) -> None:
        if self.server.low_battery_mode:
            self.mode_badge.configure(text="Battery Saver (Basic Quality)", bg="#78350f", fg="#fde68a")
            self.opt_btn.configure(text="Restore Max Wi-Fi Quality", bg="#15803d")
            self.opt_hint.configure(text="Basic quality (640x480 @ 24fps) active to save mobile battery.")
        else:
            self.mode_badge.configure(text="Max Wi-Fi Quality (Highest Res)", bg="#14532d", fg="#86efac")
            self.opt_btn.configure(text="Optimize Battery (Basic Quality)", bg="#2563eb")
            self.opt_hint.configure(text="Default: Highest resolution & max Wi-Fi.")

    def _toggle_record(self) -> None:
        if self.vcam.recording:
            self.vcam.stop_recording()
            self.rec_btn.configure(text="Record MP4", bg="#21262d")
        else:
            path = self.vcam.start_recording(self.cfg.out_width, self.cfg.out_height, self.cfg.out_fps)
            self.rec_btn.configure(text="Stop Recording", bg="#b91c1c")
            messagebox.showinfo("Recording Started", f"Saving to:\n{path}")

    def _take_snapshot(self) -> None:
        if self._latest_display_frame is not None:
            path = self.vcam.save_snapshot(self._latest_display_frame)
            messagebox.showinfo("Snapshot Saved", f"Saved to:\n{path}")

    def _toggle_pause(self) -> None:
        self._paused = not self._paused
        self.pause_btn.configure(text="Resume Stream" if self._paused else "Pause Stream")

    def _toggle_fullscreen(self) -> None:
        is_fs = bool(self.root.attributes("-fullscreen"))
        self.root.attributes("-fullscreen", not is_fs)

    def _poll_loop(self) -> None:
        tel = self.server.telemetry

        if tel.connected and not self._was_connected:
            self._was_connected = True
            # Always default to highest available resolution + max Wi-Fi on connect
            self.server.set_low_battery_mode(False)
            self.vcam.set_optimization_mode(False)
            self.cfg.apply_quality_mode(False, highest_res=self.server.highest_resolution)
            self._sync_mode_ui()
            if not self._vcam_started:
                self.vcam.start_vcam(self.cfg.out_width, self.cfg.out_height, self.cfg.out_fps)
                self._vcam_started = True
        elif not tel.connected and self._was_connected:
            self._was_connected = False

        if tel.connected:
            self.status_badge.configure(text="Stream: Live", bg="#14532d", fg="#86efac")
            self.device_lbl.configure(text=f"Device: {tel.device_name} ({tel.transport})")
            res_txt = f"{tel.width}x{tel.height} @ {tel.fps:.1f} fps" if tel.width and tel.height else "Connected"
            self.res_lbl.configure(text=f"Stream: {res_txt}")
        else:
            self.status_badge.configure(text="Waiting for Smartphone (Wi-Fi / LAN)", bg="#1f2937", fg="#93c5fd")
            self.device_lbl.configure(text="Device: No Device Connected")
            self.res_lbl.configure(text="Stream: Standby")

        raw_frame = None if self._paused else self.server.get_latest_frame()
        processed = self.pipeline.process(raw_frame, self.cfg)
        self._latest_display_frame = processed

        if raw_frame is not None and not self._paused and self._vcam_started:
            self.vcam.dispatch_frame(processed)

        self._update_preview_label(processed)
        self.root.after(16, self._poll_loop)

    def _update_preview_label(self, frame_bgr) -> None:
        w = max(self.preview_lbl.winfo_width(), 320)
        h = max(self.preview_lbl.winfo_height(), 240)
        resized = cv2.resize(frame_bgr, (w, h), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        self._preview_photo = ImageTk.PhotoImage(pil_img)
        self.preview_lbl.configure(image=self._preview_photo)

    def on_exit(self) -> None:
        try:
            self.vcam.shutdown()
        finally:
            self.server.stop()
            self.root.destroy()


def launch() -> None:
    root = tk.Tk()
    StudioWindow(root)
    root.mainloop()
