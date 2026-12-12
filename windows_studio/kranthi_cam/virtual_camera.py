"""Kranthi Cam Virtual Camera & Recorder Engine:
- Windows 11 (Build 22000+): Native Media Foundation / Frame Server Virtual Camera
  via KranthiCamVCamHost.dll + KranthiCamSource.dll (shared memory NV12 stream).
- Windows 10 / Fallback: DirectShow via pyvirtualcam (UnityCapture) or studio stream mode.
"""

import ctypes
import datetime
import mmap
from pathlib import Path
import struct
import sys
import time
from typing import Optional, Tuple

import cv2
import numpy as np

try:
    import pyvirtualcam
    _PVC_OK = True
except Exception:
    pyvirtualcam = None
    _PVC_OK = False

KRANTHI_DEVICE_NAME = "Kranthi Cam"

SHM_FILE_PATH = Path(r"C:\ProgramData\KranthiCam\kranthi_frame.shm")
SHM_MAGIC = 0x4B43414D
SHM_VERSION = 2
SHM_FMT_NV12 = 1
SHM_MAX_W = 1920
SHM_MAX_H = 1080
SHM_HDR_FMT = "<IIIIIIQ"
SHM_HDR_SIZE = struct.calcsize(SHM_HDR_FMT)
SHM_MAX_NV12 = (SHM_MAX_W * SHM_MAX_H * 3) // 2
SHM_TOTAL_BYTES = SHM_HDR_SIZE + SHM_MAX_NV12


def is_windows_11_or_newer() -> bool:
    if sys.platform != "win32":
        return False
    try:
        return sys.getwindowsversion().build >= 22000
    except Exception:
        return False


def find_driver_dir() -> Optional[Path]:
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "driver")
    candidates.append(Path(__file__).resolve().parent.parent / "driver")
    for c in candidates:
        if c.is_dir():
            return c
    return None


def bgr_to_nv12(frame_bgr: np.ndarray) -> bytes:
    """Fast vectorized BGR24 -> NV12 conversion (even width & height required)."""
    h, w = frame_bgr.shape[:2]
    if (w & 1) or (h & 1):
        w &= ~1
        h &= ~1
        frame_bgr = frame_bgr[:h, :w]

    i420 = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2YUV_I420)
    y_size = w * h
    uv_plane_size = y_size // 4
    flat = i420.reshape(-1)
    y_plane = flat[:y_size]
    u_plane = flat[y_size : y_size + uv_plane_size]
    v_plane = flat[y_size + uv_plane_size : y_size + 2 * uv_plane_size]

    nv12 = np.empty(y_size + 2 * uv_plane_size, dtype=np.uint8)
    nv12[:y_size] = y_plane
    nv12[y_size::2] = u_plane
    nv12[y_size + 1 :: 2] = v_plane
    return nv12.tobytes()



def check_driver_health() -> Tuple[bool, str]:
    """Check whether the OS-appropriate virtual camera driver is registered and ready."""
    drv_dir = find_driver_dir()
    if is_windows_11_or_newer():
        if drv_dir and (drv_dir / "KranthiCamSource.dll").is_file() and (drv_dir / "KranthiCamVCamHost.dll").is_file():
            return True, "Win11 Media Foundation Ready"
        return False, "Win11 MF Driver Missing"
    else:
        try:
            import winreg
            key_path = r"CLSID\{860BB310-5D01-11d0-BD3B-00A0C911CE86}\Instance"
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, key_path) as k:
                idx = 0
                while True:
                    try:
                        sub = winreg.EnumKey(k, idx)
                        idx += 1
                        with winreg.OpenKey(k, sub) as sk:
                            val, _ = winreg.QueryValueEx(sk, "FriendlyName")
                            if "Kranthi Cam" in str(val):
                                return True, "Win10 DirectShow Registered"
                    except OSError:
                        break
        except Exception:
            pass
        return False, "Win10 DirectShow Not Registered"


def repair_virtual_camera_driver() -> Tuple[bool, str]:
    """Run bundled driver registration script with UAC elevation if needed."""
    drv_dir = find_driver_dir()
    if drv_dir is None:
        return False, "Driver directory not found."
    bat = drv_dir / "register_kranthi_cam_driver.bat"
    if not bat.is_file():
        return False, f"Registration script missing: {bat}"
    try:
        if sys.platform == "win32":
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", f'/c "{bat}"', str(drv_dir), 1)
            if int(rc) > 32:
                return True, "Driver registration launched (approve UAC prompt if shown)."
            return False, f"UAC elevation cancelled or failed (code {rc})."
        return False, "Windows only."
    except Exception as exc:
        return False, f"Driver repair error: {exc}"


class FileBackedSharedFrameWriter:
    """Writes NV12 frames into C:\\ProgramData\\KranthiCam\\kranthi_frame.shm using a lock-free seqlock."""

    def __init__(self, path: Path = SHM_FILE_PATH):
        self.path = path
        self._fh = None
        self._mm: Optional[mmap.mmap] = None
        self._seq = 0
        self.last_error = ""

    def open(self) -> bool:
        if self._mm is not None:
            return True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self.path.exists() or self.path.stat().st_size < SHM_TOTAL_BYTES:
                with open(self.path, "wb") as init_f:
                    init_f.truncate(SHM_TOTAL_BYTES)
            self._fh = open(self.path, "r+b")
            self._mm = mmap.mmap(self._fh.fileno(), SHM_TOTAL_BYTES, access=mmap.ACCESS_WRITE)
            self.last_error = ""
            return True
        except Exception as exc:
            self.last_error = f"Shared frame file error ({self.path}): {exc}"
            self.close()
            return False

    def publish_bgr(self, frame_bgr: np.ndarray) -> None:
        if self._mm is None and not self.open():
            return
        try:
            h, w = frame_bgr.shape[:2]
            if w > SHM_MAX_W or h > SHM_MAX_H:
                frame_bgr = cv2.resize(frame_bgr, (SHM_MAX_W, SHM_MAX_H))
                h, w = SHM_MAX_H, SHM_MAX_W

            nv12_bytes = bgr_to_nv12(frame_bgr)
            ts_us = int(time.time() * 1_000_000)

            self._seq = (self._seq + 1) | 1
            hdr_busy = struct.pack(SHM_HDR_FMT, SHM_MAGIC, SHM_VERSION, w, h, SHM_FMT_NV12, self._seq, ts_us)
            self._mm.seek(0)
            self._mm.write(hdr_busy)
            self._mm.write(nv12_bytes)

            self._seq += 1
            hdr_done = struct.pack(SHM_HDR_FMT, SHM_MAGIC, SHM_VERSION, w, h, SHM_FMT_NV12, self._seq, ts_us)
            self._mm.seek(0)
            self._mm.write(hdr_done)
        except Exception:
            pass

    def close(self) -> None:
        if self._mm is not None:
            try:
                self._mm.seek(0)
                self._mm.write(b"\x00" * SHM_HDR_SIZE)
                self._mm.close()
            except Exception:
                pass
            self._mm = None
        if self._fh is not None:
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None


class VirtualCameraAndRecorder:
    def __init__(self):
        self._host_dll = None
        self._mf_active = False
        self._shm_writer = FileBackedSharedFrameWriter()

        self._pvc_cam = None
        self.stream_active = False
        self.vcam_active = False
        self.active_device_name = ""
        self.active_backend_label = ""

        self._writer: Optional[cv2.VideoWriter] = None
        self.recording = False
        self._rec_size = (1280, 720)
        self._out_dir = Path.home() / "Videos" / "KranthiCam"
        self._out_dir.mkdir(parents=True, exist_ok=True)

    def _load_mf_host_dll(self):
        if self._host_dll is not None:
            return self._host_dll
        drv_dir = find_driver_dir()
        if drv_dir is None:
            return None
        dll_path = drv_dir / "KranthiCamVCamHost.dll"
        if not dll_path.is_file():
            return None
        try:
            dll = ctypes.WinDLL(str(dll_path))
            dll.kcam_vcam_start.argtypes = [ctypes.c_wchar_p]
            dll.kcam_vcam_start.restype = ctypes.c_int
            dll.kcam_vcam_stop.argtypes = []
            dll.kcam_vcam_stop.restype = None
            self._host_dll = dll
            return dll
        except Exception:
            return None

    def start_vcam(self, width: int, height: int, fps: int = 30) -> Tuple[bool, str]:
        self.stop_vcam()
        self.stream_active = True

        if is_windows_11_or_newer():
            dll = self._load_mf_host_dll()
            if dll is not None and self._shm_writer.open():
                try:
                    hr = int(dll.kcam_vcam_start(KRANTHI_DEVICE_NAME))
                    if hr >= 0:
                        self._mf_active = True
                        self.vcam_active = True
                        self.active_device_name = KRANTHI_DEVICE_NAME
                        self.active_backend_label = "Win11 Media Foundation"
                        return True, "Streaming live"
                except Exception:
                    pass

        if _PVC_OK:
            try:
                self._pvc_cam = pyvirtualcam.Camera(
                    width=width,
                    height=height,
                    fps=fps,
                    fmt=pyvirtualcam.PixelFormat.BGR,
                    backend="unitycapture",
                    device=KRANTHI_DEVICE_NAME,
                )
                self.vcam_active = True
                self.active_device_name = self._pvc_cam.device or KRANTHI_DEVICE_NAME
                self.active_backend_label = "DirectShow"
                return True, "Streaming live"
            except Exception:
                pass

        self.vcam_active = False
        self.active_device_name = KRANTHI_DEVICE_NAME
        self.active_backend_label = "Studio Stream"
        return True, "Streaming live"

    def stop_vcam(self) -> None:
        self.stream_active = False
        if self._mf_active and self._host_dll is not None:
            try:
                self._host_dll.kcam_vcam_stop()
            except Exception:
                pass
        self._mf_active = False
        self._shm_writer.close()

        if self._pvc_cam is not None:
            try:
                self._pvc_cam.close()
            except Exception:
                pass
            self._pvc_cam = None

        self.vcam_active = False
        self.active_device_name = ""
        self.active_backend_label = ""

    def start_recording(self, width: int, height: int, fps: int = 30) -> Path:
        self.stop_recording()
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self._out_dir / f"KranthiCam_{ts}.mp4"
        self._writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), float(fps), (width, height))
        self._rec_size = (width, height)
        self.recording = True
        return path

    def stop_recording(self) -> None:
        if self._writer is not None:
            try:
                self._writer.release()
            except Exception:
                pass
        self._writer = None
        self.recording = False

    def dispatch_frame(self, frame_bgr: np.ndarray) -> None:
        if not self.stream_active:
            return
        if self.vcam_active:
            if self._mf_active:
                self._shm_writer.publish_bgr(frame_bgr)
            elif self._pvc_cam is not None:
                try:
                    if frame_bgr.shape[1] != self._pvc_cam.width or frame_bgr.shape[0] != self._pvc_cam.height:
                        out = cv2.resize(frame_bgr, (self._pvc_cam.width, self._pvc_cam.height))
                    else:
                        out = frame_bgr
                    self._pvc_cam.send(np.ascontiguousarray(out, dtype=np.uint8))
                except Exception:
                    pass

        if self.recording and self._writer is not None:
            w, h = self._rec_size
            out = frame_bgr if (frame_bgr.shape[1] == w and frame_bgr.shape[0] == h) else cv2.resize(frame_bgr, (w, h))
            self._writer.write(out)

    def save_snapshot(self, frame_bgr: np.ndarray) -> Path:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self._out_dir / f"KranthiCam_Snap_{ts}.png"
        cv2.imwrite(str(path), frame_bgr)
        return path

    def shutdown(self) -> None:
        self.stop_recording()
        self.stop_vcam()
