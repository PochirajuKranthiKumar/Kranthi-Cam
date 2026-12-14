def make_stream_config_message(
    low_battery_mode: bool = False,
    camera: str = "back",
    width: int = 1920,
    height: int = 1080,
) -> Dict[str, Any]:
    """Build a control payload for max Wi-Fi resolution (default) or basic battery-saver quality."""
    if low_battery_mode:
        return {
            "type": "stream_config",
            "camera": camera,
            "resolution_mode": "basic_low_power",
            "width": 640,
            "height": 480,
            "fps": 24,
            "bitrate_kbps": 1800,
            "low_battery_mode": True,
        }
    return {
        "type": "stream_config",
        "camera": camera,
        "resolution_mode": "highest_available",
        "width": int(width),
        "height": int(height),
        "fps": 60,
        "bitrate_kbps": 16000,
        "low_battery_mode": False,
    }
