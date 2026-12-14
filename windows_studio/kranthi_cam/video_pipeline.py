"""Real-time video processing: simplified pass-through pipeline with Max Wi-Fi and Basic Battery modes."""

from dataclasses import dataclass
from typing import Optional, Tuple

import cv2
import numpy as np

MAX_WIFI_SIZE: Tuple[int, int] = (1920, 1080)
MAX_WIFI_FPS: int = 60

BASIC_BATTERY_SIZE: Tuple[int, int] = (640, 480)
BASIC_BATTERY_FPS: int = 24


@dataclass
class StudioConfig:
    preset_name: str = "Simple Max Wi-Fi"
    source_type: str = "mobile"
    out_width: int = MAX_WIFI_SIZE[0]
    out_height: int = MAX_WIFI_SIZE[1]
    out_fps: int = MAX_WIFI_FPS
    low_battery_mode: bool = False
    mirror_h: bool = False
    flip_v: bool = False
    rotation: int = 0
    zoom: float = 1.0
    pan_x: float = 0.0
    pan_y: float = 0.0

    def apply_quality_mode(self, low_battery: bool, highest_res: Optional[Tuple[int, int]] = None) -> None:
        """Apply highest available resolution on connect (False) or basic quality for battery saver (True)."""
        self.low_battery_mode = bool(low_battery)
        if self.low_battery_mode:
            self.preset_name = "Basic Battery Saver"
            self.out_width, self.out_height = BASIC_BATTERY_SIZE
            self.out_fps = BASIC_BATTERY_FPS
            self.zoom = 1.0
            self.pan_x = 0.0
            self.pan_y = 0.0
        else:
            self.preset_name = "Simple Max Wi-Fi"
            w, h = highest_res if highest_res else MAX_WIFI_SIZE
            self.out_width = max(640, int(w))
            self.out_height = max(480, int(h))
            self.out_fps = MAX_WIFI_FPS


class VideoPipeline:
    def __init__(self):
        self._frame_idx = 0

    def render_standby(self, w: int, h: int) -> np.ndarray:
        canvas = np.full((h, w, 3), (22, 18, 16), dtype=np.uint8)
        cx, cy = w // 2, h // 2
        cv2.circle(canvas, (cx, cy - 36), 52, (235, 99, 37), 3, cv2.LINE_AA)
        cv2.circle(canvas, (cx, cy - 36), 20, (235, 99, 37), -1, cv2.LINE_AA)
        cv2.putText(
            canvas,
            "KRANTHI CAM",
            (cx - 145, cy + 62),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.25,
            (245, 245, 250),
            3,
            cv2.LINE_AA,
        )
        cv2.putText(
            canvas,
            "Open Kranthi Cam App on Android / iOS to Connect",
            (cx - 245, cy + 102),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.60,
            (165, 175, 195),
            1,
            cv2.LINE_AA,
        )
        return canvas

    def process(self, frame: Optional[np.ndarray], cfg: StudioConfig) -> np.ndarray:
        self._frame_idx += 1
        if frame is None:
            return self.render_standby(cfg.out_width, cfg.out_height)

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

        if not cfg.low_battery_mode and cfg.zoom > 1.001:
            frame = self._zoom_pan(frame, cfg.zoom, cfg.pan_x, cfg.pan_y)

        target_w, target_h = (BASIC_BATTERY_SIZE if cfg.low_battery_mode else (cfg.out_width, cfg.out_height))
        return self._resize_cover(frame, target_w, target_h, low_battery=cfg.low_battery_mode)

    def _zoom_pan(self, frame: np.ndarray, zoom: float, pan_x: float, pan_y: float) -> np.ndarray:
        h, w = frame.shape[:2]
        zoom = float(np.clip(zoom, 1.0, 4.0))
        cw, ch = max(1, int(w / zoom)), max(1, int(h / zoom))
        cx = w // 2 + int(pan_x * ((w - cw) // 2))
        cy = h // 2 + int(pan_y * ((h - ch) // 2))
        x1 = max(0, min(w - cw, cx - cw // 2))
        y1 = max(0, min(h - ch, cy - ch // 2))
        return cv2.resize(frame[y1 : y1 + ch, x1 : x1 + cw], (w, h), interpolation=cv2.INTER_LINEAR)

    def _resize_cover(self, frame: np.ndarray, tw: int, th: int, low_battery: bool = False) -> np.ndarray:
        h, w = frame.shape[:2]
        if w == tw and h == th:
            return frame
        sc = max(tw / max(w, 1), th / max(h, 1))
        nw, nh = max(1, int(round(w * sc))), max(1, int(round(h * sc)))
        interp = cv2.INTER_AREA if (low_battery or nw < w or nh < h) else cv2.INTER_LINEAR
        res = cv2.resize(frame, (nw, nh), interpolation=interp)
        x1, y1 = max(0, (nw - tw) // 2), max(0, (nh - th) // 2)
        return res[y1 : y1 + th, x1 : x1 + tw]
