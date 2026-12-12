"""Wired USB tunneling helper for Android ADB reverse and iOS usbmuxd."""

from pathlib import Path
import shutil
import socket
import subprocess
from typing import Optional, Tuple

from kranthi_cam.protocol import PORT_CONTROL, PORT_MEDIA


def _resolve_adb_binary() -> Optional[str]:
    found = shutil.which("adb")
    if found:
        return found
    local_candidates = [
        Path.home() / "AppData/Local/Android/Sdk/platform-tools/adb.exe",
        Path(r"C:\Program Files\Kranthi Cam\driver\adb.exe"),
        Path(r"C:\platform-tools\adb.exe"),
    ]
    for c in local_candidates:
        if c.is_file():
            return str(c)
    return None


class USBTransportBridge:
    @staticmethod
    def enable_android_adb_tunnel(control_port: int = PORT_CONTROL, media_port: int = PORT_MEDIA) -> Tuple[bool, str]:
        adb_bin = _resolve_adb_binary()
        if not adb_bin:
            return False, "ADB not found in PATH or Android SDK. Install Platform Tools or use Wi-Fi."
        try:
            check = subprocess.run([adb_bin, "devices"], capture_output=True, text=True, timeout=5)
            lines = [ln.strip() for ln in check.stdout.splitlines()[1:] if ln.strip()]
            authorized = [ln for ln in lines if ln.endswith("\tdevice")]
            if not authorized:
                return False, "No authorized Android USB device detected. Enable USB Debugging & tap Allow."
            for port in (control_port, media_port):
                res = subprocess.run([adb_bin, "reverse", f"tcp:{port}", f"tcp:{port}"], capture_output=True, text=True, timeout=5)
                if res.returncode != 0:
                    return False, f"ADB reverse failed on port {port}: {res.stderr.strip()}"
            return True, "USB Bridge Ready! Connect to 127.0.0.1 in Kranthi Cam Android app."
        except Exception as exc:
            return False, f"ADB error: {exc}"

    @staticmethod
    def check_ios_usbmuxd_status() -> Tuple[bool, str]:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.5)
        try:
            s.connect(("127.0.0.1", 27015))
            return True, "Apple usbmuxd service detected on 127.0.0.1:27015."
        except OSError:
            return False, "Apple Mobile Device Support not detected."
        finally:
            s.close()
