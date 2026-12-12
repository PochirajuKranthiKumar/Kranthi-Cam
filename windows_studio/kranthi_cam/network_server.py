"""Dual-channel async TCP server (Control 8443 + Media 8444) + Bonjour mDNS + Virtual Mic Audio Router."""

import asyncio
from dataclasses import dataclass, field
import json
import math
import secrets
import socket
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from zeroconf import ServiceInfo, Zeroconf

from kranthi_cam.h264_decoder import H264StreamDecoder
from kranthi_cam.protocol import (
    KCAM_HEADER_SIZE,
    MediaPacketHeader,
    PORT_CONTROL,
    PORT_MEDIA,
    STREAM_H264,
    STREAM_PCM16,
    decode_control_length,
    encode_control_frame,
)


def get_local_lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def enumerate_audio_outputs() -> List[Tuple[str, Optional[int], bool]]:
    """Return list of (label, sounddevice_index, is_virtual_cable) for routing phone mic audio."""
    outputs: List[Tuple[str, Optional[int], bool]] = [("System Default Speakers / Output", None, False)]
    try:
        import sounddevice as sd
        devices = sd.query_devices()
        hostapis = sd.query_hostapis()
        seen_names = set()
        for idx, dev in enumerate(devices):
            if int(dev.get("max_output_channels", 0)) <= 0:
                continue
            name = str(dev.get("name", f"Output {idx}")).strip()
            api_idx = int(dev.get("hostapi", 0))
            api_name = str(hostapis[api_idx].get("name", "")) if 0 <= api_idx < len(hostapis) else ""
            if "WDM-KS" in api_name:
                continue
            key = name.lower()
            if key in seen_names:
                continue
            seen_names.add(key)
            is_vcable = any(k in key for k in ("cable input", "vb-audio", "voicemeeter", "virtual", "kranthi"))
            tag = " [Virtual Mic Input]" if is_vcable else ""
            outputs.append((f"{name}{tag}", idx, is_vcable))
    except Exception:
        pass
    head = outputs[:1]
    vcables = [x for x in outputs[1:] if x[2]]
    others = [x for x in outputs[1:] if not x[2]]
    return head + vcables + others


@dataclass
class MobileTelemetry:
    connected: bool = False
    remote_streaming: Optional[bool] = None
    platform: str = ""
    device_name: str = "No Device Connected"
    transport: str = "Wi-Fi"
    lenses: List[Dict[str, Any]] = field(default_factory=list)
    microphones: List[Dict[str, Any]] = field(default_factory=list)
    supported_resolutions: List[Dict[str, Any]] = field(default_factory=list)
    width: int = 0
    height: int = 0
    fps: float = 0.0
    battery: Optional[int] = None
    charging: Optional[bool] = None
    thermal: str = "nominal"
    last_frame_ts: float = 0.0
    audio_level_pct: int = 0
    last_audio_ts: float = 0.0


class KranthiNetworkServer:
    def __init__(self, control_port: int = PORT_CONTROL, media_port: int = PORT_MEDIA):
        self.control_port = control_port
        self.media_port = media_port
        self.lan_ip = get_local_lan_ip()
        self.pairing_token = secrets.token_hex(8)
        self.telemetry = MobileTelemetry()

        self._decoder = H264StreamDecoder()
        self._frame_lock = threading.Lock()
        self._latest_frame: Optional[np.ndarray] = None
        self._audio_lock = threading.Lock()
        self._latest_pcm: Optional[bytes] = None
        self._audio_out_stream = None
        self._audio_output_device: Optional[int] = None
        self._audio_enabled = True
        self._frame_times: List[float] = []
        self._last_seq: Optional[int] = None

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ctrl_writer: Optional[asyncio.StreamWriter] = None
        self._zeroconf: Optional[Zeroconf] = None
        self._service_info: Optional[ServiceInfo] = None
        self._running = False

    def refresh_lan_ip(self) -> str:
        self.lan_ip = get_local_lan_ip()
        return self.lan_ip

    def qr_payload_json(self) -> str:
        return json.dumps({"ip": self.lan_ip, "c": self.control_port, "m": self.media_port}, separators=(",", ":"))

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._register_mdns()
        self._thread = threading.Thread(target=self._run_event_loop, name="KranthiNetServer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self._close_audio_stream()
        self._unregister_mdns()
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)

    def _close_audio_stream(self) -> None:
        with self._audio_lock:
            if self._audio_out_stream is not None:
                try:
                    self._audio_out_stream.stop()
                    self._audio_out_stream.close()
                except Exception:
                    pass
                self._audio_out_stream = None

    def set_audio_output_enabled(self, enabled: bool) -> None:
        self._audio_enabled = enabled
        if not enabled:
            self.telemetry.audio_level_pct = 0

    def set_audio_output_device(self, device_idx: Optional[int]) -> None:
        if self._audio_output_device != device_idx:
            self._audio_output_device = device_idx
            self._close_audio_stream()

    def _play_pcm_chunk(self, pcm_bytes: bytes) -> None:
        if not pcm_bytes:
            return
        try:
            samples = np.frombuffer(pcm_bytes, dtype=np.int16)
            if samples.size > 0:
                rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))
                db = 20.0 * math.log10(max(rms, 1.0) / 32768.0)
                pct = int(max(0.0, min(100.0, (db + 54.0) * (100.0 / 50.0))))
                self.telemetry.audio_level_pct = pct if self._audio_enabled else 0
                self.telemetry.last_audio_ts = time.time()
        except Exception:
            pass

        if not self._audio_enabled:
            return
        with self._audio_lock:
            self._latest_pcm = pcm_bytes
            try:
                import sounddevice as sd
                if self._audio_out_stream is None:
                    self._audio_out_stream = sd.RawOutputStream(
                        samplerate=48000,
                        channels=1,
                        dtype="int16",
                        blocksize=960,
                        device=self._audio_output_device,
                    )
                    self._audio_out_stream.start()
                self._audio_out_stream.write(pcm_bytes)
            except Exception:
                self._audio_out_stream = None

    def get_latest_frame(self) -> Optional[np.ndarray]:
        with self._frame_lock:
            if self._latest_frame is None:
                return None
            if time.time() - self.telemetry.last_frame_ts > 3.0:
                return None
            return self._latest_frame.copy()

    def send_control(self, message: Dict[str, Any]) -> None:
        if not self._loop or not self._ctrl_writer:
            return
        raw = encode_control_frame(message)
        asyncio.run_coroutine_threadsafe(self._write_control(raw), self._loop)

    async def _write_control(self, raw: bytes) -> None:
        if self._ctrl_writer and not self._ctrl_writer.is_closing():
            try:
                self._ctrl_writer.write(raw)
                await self._ctrl_writer.drain()
            except Exception:
                pass

    def _register_mdns(self) -> None:
        try:
            self._zeroconf = Zeroconf()
            hostname = socket.gethostname()
            self._service_info = ServiceInfo(
                type_="_kranthicam._tcp.local.",
                name=f"KranthiCam-{hostname}._kranthicam._tcp.local.",
                addresses=[socket.inet_aton(self.lan_ip)],
                port=self.control_port,
                properties={b"v": b"1", b"media_port": str(self.media_port).encode("utf-8")},
            )
            self._zeroconf.register_service(self._service_info)
        except Exception:
            pass

    def _unregister_mdns(self) -> None:
        if self._zeroconf and self._service_info:
            try:
                self._zeroconf.unregister_service(self._service_info)
                self._zeroconf.close()
            except Exception:
                pass
        self._zeroconf = None

    def _run_event_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._start_servers())
            self._loop.run_forever()
        finally:
            self._loop.close()

    async def _start_servers(self) -> None:
        self._ctrl_srv = await asyncio.start_server(self._handle_control_client, "0.0.0.0", self.control_port)
        self._media_srv = await asyncio.start_server(self._handle_media_client, "0.0.0.0", self.media_port)

    async def _handle_control_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        peer_ip = peer[0] if peer else ""
        self._ctrl_writer = writer
        self.telemetry.connected = True
        self.telemetry.transport = "Wired USB" if peer_ip in ("127.0.0.1", "::1") else "Wi-Fi / LAN"

        try:
            while self._running:
                len_bytes = await reader.readexactly(4)
                msg_len = decode_control_length(len_bytes)
                if msg_len == 0 or msg_len > 1_048_576:
                    break
                body = await reader.readexactly(msg_len)
                self._process_control_msg(json.loads(body.decode("utf-8")))
        except (asyncio.IncompleteReadError, ConnectionResetError, OSError):
            pass
        finally:
            if self._ctrl_writer is writer:
                self._ctrl_writer = None
                self.telemetry.connected = False
                self.telemetry.fps = 0.0
                self.telemetry.audio_level_pct = 0
                self.telemetry.device_name = "No Device Connected"
            writer.close()

    def _process_control_msg(self, data: Dict[str, Any]) -> None:
        mtype = data.get("type", "")
        if mtype == "handshake":
            self.telemetry.platform = data.get("platform", "mobile")
            self.telemetry.device_name = data.get("device_name", "Mobile Camera")
            self.telemetry.lenses = data.get("lenses", [])
            self.telemetry.microphones = data.get("microphones", [])
            self.telemetry.supported_resolutions = data.get("supported_resolutions", [])
            self.telemetry.battery = data.get("battery")
            self.telemetry.charging = data.get("charging")
            self.telemetry.thermal = data.get("thermal", "nominal")
            self.send_control({"type": "request_keyframe", "reason": "handshake_sync"})
        elif mtype == "stream_state":
            self.telemetry.remote_streaming = bool(data.get("streaming", False))
        elif mtype == "telemetry":
            self.telemetry.battery = data.get("battery", self.telemetry.battery)
            self.telemetry.charging = data.get("charging", self.telemetry.charging)
            self.telemetry.thermal = data.get("thermal", self.telemetry.thermal)

    async def _handle_media_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        sock = writer.get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        self._decoder.reset()
        self._last_seq = None
        self._frame_times.clear()

        try:
            while self._running:
                hdr_bytes = await reader.readexactly(KCAM_HEADER_SIZE)
                hdr = MediaPacketHeader.unpack(hdr_bytes)
                if hdr.payload_len > 16 * 1024 * 1024:
                    break
                payload = await reader.readexactly(hdr.payload_len)

                if self._last_seq is not None and hdr.seq_num > self._last_seq + 1:
                    self.send_control({"type": "request_keyframe", "reason": "seq_gap"})
                self._last_seq = hdr.seq_num

                if hdr.stream_type == STREAM_PCM16:
                    self._play_pcm_chunk(payload)
                elif hdr.stream_type == STREAM_H264:
                    frame = self._decoder.decode_nal(payload, is_config=hdr.is_config, is_keyframe=hdr.is_keyframe)
                    if frame is not None:
                        now = time.time()
                        with self._frame_lock:
                            self._latest_frame = frame
                            self.telemetry.last_frame_ts = now
                            self.telemetry.height, self.telemetry.width = frame.shape[:2]
                        self._frame_times.append(now)
                        cutoff = now - 1.5
                        self._frame_times = [t for t in self._frame_times if t >= cutoff]
                        if len(self._frame_times) >= 2:
                            dt = self._frame_times[-1] - self._frame_times[0]
                            if dt > 0:
                                self.telemetry.fps = (len(self._frame_times) - 1) / dt
        except (asyncio.IncompleteReadError, ConnectionResetError, ValueError, OSError):
            pass
        finally:
            writer.close()
