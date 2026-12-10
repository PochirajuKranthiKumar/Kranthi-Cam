package com.kranthicam.android.protocol

import java.nio.ByteBuffer
import java.nio.ByteOrder

object ProtocolConstants {
    const val MAGIC: Int = 0x5354434D
    const val VERSION: Byte = 0x01
    const val STREAM_H264: Byte = 0x01
    const val STREAM_PCM16: Byte = 0x03
    const val HEADER_SIZE: Int = 24
    const val PORT_CONTROL: Int = 8443
    const val PORT_MEDIA: Int = 8444

    const val FLAG_KEYFRAME: Int = 1 shl 0
    const val FLAG_CONFIG: Int = 1 shl 1
}

object FrameHeaderEncoder {
    fun pack(
        buffer: ByteBuffer,
        streamType: Byte,
        flags: Int,
        ptsUs: Long,
        payloadLen: Int,
        seqNum: Int
    ): ByteArray {
        buffer.clear()
        buffer.order(ByteOrder.BIG_ENDIAN)
        buffer.putInt(ProtocolConstants.MAGIC)
        buffer.put(ProtocolConstants.VERSION)
        buffer.put(streamType)
        buffer.putShort(flags.toShort())
        buffer.putLong(ptsUs)
        buffer.putInt(payloadLen)
        buffer.putInt(seqNum)
        return buffer.array()
    }
}

enum class VideoResolution(val label: String, val width: Int, val height: Int) {
    SD_480P("480p", 854, 480),
    HD_720P("720p", 1280, 720),
    FHD_1080P("1080p", 1920, 1080),
    UHD_4K("4K", 3840, 2160)
}

enum class BitratePreset(val label: String, val kbps: Int) {
    BALANCED("8M", 8000),
    HIGH("14M", 14000),
    MAX_WIFI("Max Wi-Fi", 22000)
}

data class CameraControlConfig(
    val lensId: String = "0",
    val micId: Int = 0,
    val micEnabled: Boolean = true,
    val width: Int = 1920,
    val height: Int = 1080,
    val fps: Int = 30,
    val bitrateKbps: Int = 22000,
    val aeMode: String = "auto",
    val iso: Int = 200,
    val shutterNs: Long = 16_666_666L,
    val focusMode: String = "auto",
    val focusDistance: Float = 0.0f,
    val wbMode: String = "auto",
    val wbKelvin: Int = 5500,
    val rotationDeg: Int = 0,
    val torch: Boolean = false,
    val blackout: Boolean = false
)
