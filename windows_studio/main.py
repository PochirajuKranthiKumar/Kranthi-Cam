"""Entry point for Kranthi Cam Desktop Studio."""

import sys
import traceback
from pathlib import Path
from kranthi_cam.ui.studio_window import run_app


def _install_crash_logger() -> None:
    log_path = Path(r"C:\ProgramData\KranthiCam\studio_crash.log")

    def _log_exc(exc_type, exc_value, exc_tb):
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write("\n--- Unhandled Exception ---\n")
                traceback.print_exception(exc_type, exc_value, exc_tb, file=fh)
        except Exception:
            pass

    sys.excepthook = _log_exc


if __name__ == "__main__":
    _install_crash_logger()
    run_app()
