"""Wired USB tunneling helper for Android ADB reverse and iOS usbmuxd."""

import socket
import subprocess
from typing import Tuple

from kranthi_cam.protocol import PORT_CONTROL, PORT_MEDIA


class USBTransportBridge:
    @staticmethod
    def enable_android_adb_tunnel(control_port: int = PORT_CONTROL, media_port: int = PORT_MEDIA) -> Tuple[bool, str]:
        try:
            check = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=5)
            lines = [ln.strip() for ln in check.stdout.splitlines()[1:] if ln.strip()]
            authorized = [ln for ln in lines if ln.endswith("\tdevice")]
            if not authorized:
                return False, "No authorized Android USB device found. Enable USB Debugging & tap Allow."
            for port in (control_port, media_port):
                res = subprocess.run(["adb", "reverse", f"tcp:{port}", f"tcp:{port}"], capture_output=True, text=True, timeout=5)
                if res.returncode != 0:
                    return False, f"ADB reverse failed on port {port}: {res.stderr.strip()}"
            return True, "Android USB active! Toggle 'USB' in Kranthi Cam Android app."
        except FileNotFoundError:
            return False, "ADB not found in PATH. Install Android Platform Tools or use Wi-Fi."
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
            return False, "Apple Mobile Device Support not detected. Use Wi-Fi or install Apple Devices."
        finally:
            s.close()
