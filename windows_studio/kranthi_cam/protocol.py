"""Shared 24-byte STCM binary media header and length-prefixed JSON control framing."""

from dataclasses import dataclass
import json
import struct
from typing import Any, Dict

KCAM_MAGIC = 0x5354434D
KCAM_VERSION = 0x01
KCAM_HEADER_FMT = ">IBBHQII"
KCAM_HEADER_SIZE = struct.calcsize(KCAM_HEADER_FMT)

PORT_CONTROL = 8443
PORT_MEDIA = 8444

STREAM_H264 = 0x01
STREAM_HEVC = 0x02
STREAM_PCM16 = 0x03

FLAG_KEYFRAME = 1 << 0
FLAG_CONFIG = 1 << 1
FLAG_DISCONT = 1 << 2


@dataclass
class MediaPacketHeader:
    magic: int
    version: int
    stream_type: int
    flags: int
    pts_us: int
    payload_len: int
    seq_num: int

    @property
    def is_keyframe(self) -> bool:
        return bool(self.flags & FLAG_KEYFRAME)

    @property
    def is_config(self) -> bool:
        return bool(self.flags & FLAG_CONFIG)

    @classmethod
    def unpack(cls, raw: bytes) -> "MediaPacketHeader":
        if len(raw) != KCAM_HEADER_SIZE:
            raise ValueError(f"Expected {KCAM_HEADER_SIZE} header bytes, got {len(raw)}")
        magic, ver, stype, flags, pts, plen, seq = struct.unpack(KCAM_HEADER_FMT, raw)
        if magic != KCAM_MAGIC or ver != KCAM_VERSION:
            raise ValueError(f"Invalid STCM header: magic=0x{magic:08X}, version={ver}")
        return cls(magic, ver, stype, flags, pts, plen, seq)


def encode_control_frame(payload: Dict[str, Any]) -> bytes:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(body)) + body


def decode_control_length(raw_len: bytes) -> int:
    if len(raw_len) != 4:
        raise ValueError("Control length header must be 4 bytes")
    return struct.unpack(">I", raw_len)[0]
