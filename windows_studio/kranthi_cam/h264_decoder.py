"""Low-latency H.264 Annex-B decoder using PyAV (FFmpeg)."""

from typing import Optional
import av
import numpy as np

_AV_DECODE_ERRORS = tuple(
    err
    for err in (
        getattr(av, "FFmpegError", None),
        getattr(av, "AVError", None),
        ValueError,
    )
    if err is not None
)


class H264StreamDecoder:
    def __init__(self, low_battery_mode: bool = False):
        self.low_battery_mode = bool(low_battery_mode)
        self._sps_pps: Optional[bytes] = None
        self._synced: bool = False
        self._codec_ctx = self._create_ctx(self.low_battery_mode)

    @staticmethod
    def _create_ctx(low_battery_mode: bool = False):
        ctx = av.CodecContext.create("h264", "r")
        ctx.thread_type = "SLICE"
        ctx.thread_count = 2 if low_battery_mode else 4
        try:
            flags_enum = av.codec.context.Flags
            low_delay = getattr(flags_enum, "low_delay", getattr(flags_enum, "LOW_DELAY", 0x80000))
            ctx.flags |= int(low_delay)
        except Exception:
            pass
        try:
            flags2_enum = av.codec.context.Flags2
            fast_flag = getattr(flags2_enum, "fast", getattr(flags2_enum, "FAST", 0x1))
            ctx.flags2 |= int(fast_flag)
        except Exception:
            pass
        if low_battery_mode:
            try:
                skip_enum = getattr(av.codec.context, "SkipFrame", None)
                if skip_enum is not None:
                    ctx.skip_frame = getattr(skip_enum, "NONKEY", ctx.skip_frame)
            except Exception:
                pass
        return ctx

    def set_low_battery_mode(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self.low_battery_mode:
            return
        self.low_battery_mode = enabled
        self._codec_ctx = self._create_ctx(self.low_battery_mode)
        self._synced = False
        if self._sps_pps:
            self._feed_bytes(self._sps_pps)

    def reset(self) -> None:
        self._codec_ctx = self._create_ctx(self.low_battery_mode)
        self._synced = False

    def decode_nal(self, payload: bytes, is_config: bool = False, is_keyframe: bool = False) -> Optional[np.ndarray]:
        if not payload:
            return None
        if is_config:
            self._sps_pps = payload
            self._feed_bytes(payload)
            return None
        if not self._synced:
            if not is_keyframe:
                return None
            self._synced = True
            if self._sps_pps and not payload.startswith(self._sps_pps):
                payload = self._sps_pps + payload
        return self._feed_bytes(payload)

    def _feed_bytes(self, data: bytes) -> Optional[np.ndarray]:
        latest_bgr: Optional[np.ndarray] = None
        try:
            packet = av.Packet(data)
            for frame in self._codec_ctx.decode(packet):
                latest_bgr = frame.to_ndarray(format="bgr24")
        except _AV_DECODE_ERRORS:
            self._synced = False
            return None
        return latest_bgr
