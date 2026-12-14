"""Simplified USB bridge stub (Wi-Fi / LAN mode prioritized)."""

from typing import Tuple

from kranthi_cam.protocol import PORT_CONTROL, PORT_MEDIA


class USBTransportBridge:
    @staticmethod
    def enable_android_adb_tunnel(
        control_port: int = PORT_CONTROL,
        media_port: int = PORT_MEDIA,
    ) -> Tuple[bool, str]:
        _ = (control_port, media_port)
        return False, "USB mode disabled in simplified build. Connect over Wi-Fi / LAN."

    @staticmethod
    def check_ios_usbmuxd_status() -> Tuple[bool, str]:
        return False, "USB mode disabled in simplified build. Connect over Wi-Fi / LAN."
