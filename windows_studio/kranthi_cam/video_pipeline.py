"""Real-time video processing: transforms, color grading, 3D LUTs, AI blur, Auto-Framing & overlays."""

from dataclasses import dataclass
import os
from typing import Optional

import cv2
import numpy as np


@dataclass
class StudioConfig:
    preset_name: str = "Default Studio"
    source_type: str = "mobile"
    out_width: int = 1280
    out_height: int = 720
    out_fps: int = 30
    brightness: float = 0.0
    contrast: float = 1.0
    saturation: float = 1.0
    temperature: float = 0.0
    tint: float = 0.0
    gamma: float = 1.0
    sharpen: float = 0.0
    lut_path: str = ""
    lut_intensity: float = 0.8
    mirror_h: bool = False
    flip_v: bool = False
    rotation: int = 0
    zoom: float = 1.0
    pan_x: float = 0.0
    pan_y: float = 0.0
    bg_blur_enabled: bool = False
    low_light_enhance: bool = False
    bg_blur_strength: int = 25
    auto_frame_enabled: bool = False
    auto_frame_smoothing: float = 0.08
    lower_third_enabled: bool = False
    lower_third_title: str = "Kranthi"
    lower_third_subtitle: str = "Kranthi Cam Studio"
    show_grid: bool = False


class CubeLUT3D:
    def __init__(self, path: str):
        self.size = 0
        self.table: Optional[np.ndarray] = None
        vals = []
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                if s.upper().startswith("LUT_3D_SIZE"):
                    self.size = int(s.split()[-1])
                    continue
                parts = s.split()
                if len(parts) == 3:
                    try:
                        vals.append([float(parts[0]), float(parts[1]), float(parts[2])])
                    except ValueError:
                        pass
        if self.size > 1 and len(vals) == self.size ** 3:
            self.table = np.clip(np.array(vals, dtype=np.float32).reshape(self.size, self.size, self.size, 3), 0.0, 1.0)
        else:
            raise ValueError(f"Malformed 3D LUT: {path}")

    def apply(self, bgr: np.ndarray, intensity: float) -> np.ndarray:
        if self.table is None or intensity <= 0.001:
            return bgr
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        sc = self.size - 1
        r, g, b = rgb[:, :, 0] * sc, rgb[:, :, 1] * sc, rgb[:, :, 2] * sc
        r0, g0, b0 = np.floor(r).astype(np.int32), np.floor(g).astype(np.int32), np.floor(b).astype(np.int32)
        r1, g1, b1 = np.minimum(r0 + 1, sc), np.minimum(g0 + 1, sc), np.minimum(b0 + 1, sc)
        dr, dg, db = (r - r0)[..., None], (g - g0)[..., None], (b - b0)[..., None]
        t = self.table
        c00 = t[b0, g0, r0] * (1 - dr) + t[b0, g0, r1] * dr
        c01 = t[b0, g1, r0] * (1 - dr) + t[b0, g1, r1] * dr
        c10 = t[b1, g0, r0] * (1 - dr) + t[b1, g0, r1] * dr
        c11 = t[b1, g1, r0] * (1 - dr) + t[b1, g1, r1] * dr
        mapped = (c00 * (1 - dg) + c01 * dg) * (1 - db) + (c10 * (1 - dg) + c11 * dg) * db
        out = np.clip((rgb * (1 - intensity) + mapped * intensity) * 255.0, 0, 255).astype(np.uint8)
        return cv2.cvtColor(out, cv2.COLOR_RGB2BGR)


class VideoPipeline:
    def __init__(self):
        self._lut_path = ""
        self._lut: Optional[CubeLUT3D] = None
        self._face = self._init_face_detector()
        self._af_cx, self._af_cy, self._af_zoom = 0.5, 0.5, 1.0
        self._af_target = (0.5, 0.5, 1.0)
        self._frame_idx = 0

    @staticmethod
    def _init_face_detector():
        try:
            cascade_cls = getattr(cv2, "CascadeClassifier", None)
            data_mod = getattr(cv2, "data", None)
            haar_dir = getattr(data_mod, "haarcascades", "") if data_mod is not None else ""
            if cascade_cls is not None and haar_dir:
                xml_path = os.path.join(haar_dir, "haarcascade_frontalface_default.xml")
                if os.path.isfile(xml_path):
                    clf = cascade_cls(xml_path)
                    if not clf.empty():
                        return clf
        except Exception:
            pass
        return None

    def render_standby(self, w: int, h: int) -> np.ndarray:
        canvas = np.full((h, w, 3), (22, 18, 16), dtype=np.uint8)
        cx, cy = w // 2, h // 2
        cv2.circle(canvas, (cx, cy - 36), 52, (235, 99, 37), 3, cv2.LINE_AA)
        cv2.circle(canvas, (cx, cy - 36), 20, (235, 99, 37), -1, cv2.LINE_AA)
        cv2.putText(canvas, "KRANTHI CAM", (cx - 145, cy + 62), cv2.FONT_HERSHEY_SIMPLEX, 1.25, (245, 245, 250), 3, cv2.LINE_AA)
        cv2.putText(canvas, "Open Kranthi Cam App on Android / iOS to Connect", (cx - 245, cy + 102), cv2.FONT_HERSHEY_SIMPLEX, 0.60, (165, 175, 195), 1, cv2.LINE_AA)
        return canvas

    def process(self, frame: Optional[np.ndarray], cfg: StudioConfig) -> np.ndarray:
        self._frame_idx += 1
        if frame is None:
            out = self.render_standby(cfg.out_width, cfg.out_height)
            return self._draw_grid(out) if cfg.show_grid else out

        rot = cfg.rotation % 360
        if rot == 90:
            frame = cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
        elif rot == 180:
            frame = cv2.rotate(frame, cv2.ROTATE_180)
        elif rot == 270:
            frame = cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
        if cfg.mirror_h:
            frame = cv2.flip(frame, 1)
        if cfg.flip_v:
            frame = cv2.flip(frame, 0)

        if cfg.auto_frame_enabled:
            frame = self._auto_frame(frame, cfg.auto_frame_smoothing)
        elif cfg.zoom > 1.001:
            frame = self._zoom_pan(frame, cfg.zoom, cfg.pan_x, cfg.pan_y)

        frame = self._resize_cover(frame, cfg.out_width, cfg.out_height)
        if cfg.low_light_enhance:
            frame = self._enhance_low_light(frame)
        frame = self._grade_color(frame, cfg)

        if cfg.bg_blur_enabled:
            frame = self._apply_portrait_blur(frame, cfg.bg_blur_strength)
        if cfg.lower_third_enabled:
            frame = self._draw_lower_third(frame, cfg)
        if cfg.show_grid:
            frame = self._draw_grid(frame)
        return frame

    def _zoom_pan(self, frame: np.ndarray, zoom: float, pan_x: float, pan_y: float) -> np.ndarray:
        rot_deg = int(getattr(cfg, "rotation", 0)) % 360
        if rot_deg == 90:
            frame = np.ascontiguousarray(cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE))
        elif rot_deg == 180:
            frame = np.ascontiguousarray(cv2.rotate(frame, cv2.ROTATE_180))
        elif rot_deg == 270:
            frame = np.ascontiguousarray(cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE))
        h, w = frame.shape[:2]
        zoom = float(np.clip(zoom, 1.0, 4.0))
        cw, ch = int(w / zoom), int(h / zoom)
        cx = w // 2 + int(pan_x * ((w - cw) // 2))
        cy = h // 2 + int(pan_y * ((h - ch) // 2))
        x1 = max(0, min(w - cw, cx - cw // 2))
        y1 = max(0, min(h - ch, cy - ch // 2))
        return cv2.resize(frame[y1:y1 + ch, x1:x1 + cw], (w, h), interpolation=cv2.INTER_LINEAR)

    def _auto_frame(self, frame: np.ndarray, smoothing: float) -> np.ndarray:
        if self._face is None:
            return frame
        h, w = frame.shape[:2]
        if self._frame_idx % 3 == 0:
            small = cv2.resize(frame, (320, max(1, int(320 * h / max(w, 1)))))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            faces = self._face.detectMultiScale(gray, 1.15, 5, minSize=(36, 36))
            if len(faces) > 0:
                fx, fy, fw, fh = max(faces, key=lambda r: r[2] * r[3])
                sh, sw = small.shape[:2]
                tzoom = float(np.clip(0.36 / max(fh / sh, 0.12), 1.0, 2.2))
                self._af_target = ((fx + fw * 0.5) / sw, (fy + fh * 0.45) / sh, tzoom)
        a = float(np.clip(smoothing, 0.02, 0.30))
        self._af_cx += (self._af_target[0] - self._af_cx) * a
        self._af_cy += (self._af_target[1] - self._af_cy) * a
        self._af_zoom += (self._af_target[2] - self._af_zoom) * a
        return self._zoom_pan(frame, self._af_zoom, (self._af_cx - 0.5) * 2.0, (self._af_cy - 0.5) * 2.0)

    def _resize_cover(self, frame: np.ndarray, tw: int, th: int) -> np.ndarray:
        h, w = frame.shape[:2]
        if w == tw and h == th:
            return frame
        sc = max(tw / max(w, 1), th / max(h, 1))
        nw, nh = int(round(w * sc)), int(round(h * sc))
        res = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        x1, y1 = (nw - tw) // 2, (nh - th) // 2
        return res[y1:y1 + th, x1:x1 + tw]

    def _enhance_low_light(self, frame: np.ndarray) -> np.ndarray:
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
        l = clahe.apply(l)
        return cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)

    def _grade_color(self, frame: np.ndarray, cfg: StudioConfig) -> np.ndarray:
        if abs(cfg.brightness) > 0.5 or abs(cfg.contrast - 1.0) > 0.01 or abs(cfg.temperature) > 0.5 or abs(cfg.tint) > 0.5:
            img = frame.astype(np.float32)
            img = (img - 127.5) * cfg.contrast + 127.5 + cfg.brightness
            img[:, :, 2] += cfg.temperature * 0.9
            img[:, :, 0] -= cfg.temperature * 0.9
            img[:, :, 1] -= cfg.tint * 0.8
            frame = np.clip(img, 0, 255).astype(np.uint8)
        if abs(cfg.saturation - 1.0) > 0.01:
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV).astype(np.float32)
            hsv[:, :, 1] = np.clip(hsv[:, :, 1] * cfg.saturation, 0, 255)
            frame = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
        if cfg.sharpen > 0.02:
            blur = cv2.GaussianBlur(frame, (0, 0), 1.5)
            frame = cv2.addWeighted(frame, 1.0 + cfg.sharpen * 1.2, blur, -cfg.sharpen * 1.2, 0)
        if cfg.lut_path:
            if cfg.lut_path != self._lut_path:
                try:
                    self._lut = CubeLUT3D(cfg.lut_path)
                    self._lut_path = cfg.lut_path
                except Exception:
                    self._lut, self._lut_path = None, ""
            if self._lut is not None:
                frame = self._lut.apply(frame, cfg.lut_intensity)
        return frame

    def _apply_portrait_blur(self, frame: np.ndarray, strength: int) -> np.ndarray:
        h, w = frame.shape[:2]
        mask = np.zeros((h, w), dtype=np.float32)
        cx, cy = int(self._af_cx * w), int(self._af_cy * h)
        cv2.ellipse(mask, (cx, int(cy * 0.9)), (int(w * 0.16), int(h * 0.28)), 0, 0, 360, 1.0, -1)
        cv2.ellipse(mask, (cx, int(h * 0.95)), (int(w * 0.34), int(h * 0.45)), 0, 0, 360, 1.0, -1)
        mask = np.clip(cv2.GaussianBlur(mask, (61, 61), 0), 0.0, 1.0)[..., None]
        k = max(5, min(65, int(strength) | 1))
        bg = cv2.GaussianBlur(frame, (k, k), 0)
        return np.clip(frame.astype(np.float32) * mask + bg.astype(np.float32) * (1.0 - mask), 0, 255).astype(np.uint8)

    def _draw_lower_third(self, frame: np.ndarray, cfg: StudioConfig) -> np.ndarray:
        h, w = frame.shape[:2]
        bh, bw = int(h * 0.115), int(w * 0.38)
        x1, y2 = int(w * 0.04), int(h * 0.93)
        y1, x2 = y2 - bh, x1 + bw
        ov = frame.copy()
        cv2.rectangle(ov, (x1, y1), (x2, y2), (18, 20, 26), -1)
        cv2.rectangle(ov, (x1, y1), (x1 + 8, y2), (246, 130, 59), -1)
        frame = cv2.addWeighted(ov, 0.82, frame, 0.18, 0)
        cv2.putText(frame, cfg.lower_third_title or "Kranthi", (x1 + 22, y1 + int(bh * 0.48)), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (250, 250, 252), 2, cv2.LINE_AA)
        cv2.putText(frame, cfg.lower_third_subtitle, (x1 + 22, y1 + int(bh * 0.82)), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (190, 200, 215), 1, cv2.LINE_AA)
        return frame

    def _draw_grid(self, frame: np.ndarray) -> np.ndarray:
        h, w = frame.shape[:2]
        for f in (1 / 3, 2 / 3):
            cv2.line(frame, (int(w * f), 0), (int(w * f), h), (180, 180, 180), 1)
            cv2.line(frame, (0, int(h * f)), (w, int(h * f)), (180, 180, 180), 1)

        return frame
