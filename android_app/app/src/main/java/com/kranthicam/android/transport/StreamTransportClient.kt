package com.kranthicam.android.transport

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager
import com.kranthicam.android.camera.CameraCapabilityProbe
import com.kranthicam.android.protocol.CameraControlConfig
import com.kranthicam.android.protocol.FrameHeaderEncoder
import com.kranthicam.android.protocol.ProtocolConstants
import org.json.JSONArray
import org.json.JSONObject
import java.io.DataInputStream
import java.io.DataOutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.nio.ByteBuffer
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

class StreamTransportClient(
    private val context: Context,
    private val onControlConfig: (CameraControlConfig) -> Unit,
    private val onKeyframeRequested: () -> Unit,
    private val onStateChanged: (connected: Boolean, statusText: String) -> Unit
) {
    private var ctrlSocket: Socket? = null
    private var mediaSocket: Socket? = null
    private var ctrlOut: DataOutputStream? = null
    private var mediaOut: DataOutputStream? = null
    private val running = AtomicBoolean(false)
    private val seqNum = AtomicInteger(0)
    private val mediaLock = Any()
    private val headerBuf = ByteBuffer.allocate(ProtocolConstants.HEADER_SIZE)
    @Volatile private var lastConfig = CameraControlConfig()

    /** Keeps transport state synchronized when the user manually changes quality/lens on the phone. */
    fun syncLocalConfig(config: CameraControlConfig) {
        lastConfig = config
    }

    fun connect(host: String, token: String = "") {
        disconnect()
        running.set(true)
        seqNum.set(0)
        Thread({
            while (running.get()) {
                try {
                    onStateChanged(false, "Connecting to $host...")
                    val cs = Socket().apply {
                        tcpNoDelay = true
                        connect(InetSocketAddress(host, ProtocolConstants.PORT_CONTROL), 4000)
                    }
                    val ms = Socket().apply {
                        tcpNoDelay = true
                        connect(InetSocketAddress(host, ProtocolConstants.PORT_MEDIA), 4000)
                    }
                    ctrlSocket = cs
                    mediaSocket = ms
                    ctrlOut = DataOutputStream(cs.getOutputStream())
                    mediaOut = DataOutputStream(ms.getOutputStream())
                    sendHandshake(token)
                    onStateChanged(true, "Connected ($host)")

                    val telThread = Thread { telemetryLoop() }.apply { start() }
                    readControlLoop(DataInputStream(cs.getInputStream()))
                    telThread.interrupt()
                } catch (e: Exception) {
                    onStateChanged(false, "Reconnecting: ${e.message}")
                    closeSockets()
                    try { Thread.sleep(1500) } catch (_: InterruptedException) { break }
                }
            }
        }, "KranthiTransportLoop").start()
    }

    fun sendMediaNal(payload: ByteArray, flags: Int, ptsUs: Long) {
        val out = mediaOut ?: return
        synchronized(mediaLock) {
            try {
                val hdr = FrameHeaderEncoder.pack(headerBuf, ProtocolConstants.STREAM_H264, flags, ptsUs, payload.size, seqNum.getAndIncrement())
                out.write(hdr)
                out.write(payload)
                out.flush()
            } catch (_: Exception) {
                closeSockets()
            }
        }
    }

    private fun sendControlJson(obj: JSONObject) {
        val out = ctrlOut ?: return
        try {
            val bytes = obj.toString().toByteArray(Charsets.UTF_8)
            synchronized(out) {
                out.writeInt(bytes.size)
                out.write(bytes)
                out.flush()
            }
        } catch (_: Exception) {}
    }

    private fun sendHandshake(token: String) {
        val lenses = CameraCapabilityProbe.enumerateLenses(context)
        val resList = CameraCapabilityProbe.enumerateSupportedResolutions(context, lastConfig.lensId)
        val (bat, charging) = readBattery()
        sendControlJson(JSONObject().apply {
            put("type", "handshake")
            put("token", token)
            put("platform", "android")
            put("device_name", "${Build.MANUFACTURER} ${Build.MODEL}")
            put("lenses", CameraCapabilityProbe.lensesToJson(lenses))
            put("supported_resolutions", CameraCapabilityProbe.resolutionsToJson(resList))
            put("iso_range", JSONArray(listOf(lenses.firstOrNull()?.minIso ?: 50, lenses.firstOrNull()?.maxIso ?: 3200)))
            put("battery", bat)
            put("charging", charging)
            put("thermal", readThermalStatus())
        })
    }

    private fun readControlLoop(input: DataInputStream) {
        while (running.get()) {
            val len = input.readInt()
            if (len <= 0 || len > 1_048_576) break
            val buf = ByteArray(len)
            input.readFully(buf)
            val json = JSONObject(String(buf, Charsets.UTF_8))
            when (json.optString("type")) {
                "request_keyframe" -> onKeyframeRequested()
                "set_camera_config" -> {
                    lastConfig = lastConfig.copy(
                        lensId = json.optString("lens_id", lastConfig.lensId),
                        width = json.optInt("width", lastConfig.width),
                        height = json.optInt("height", lastConfig.height),
                        fps = json.optInt("fps", lastConfig.fps),
                        bitrateKbps = json.optInt("bitrate_kbps", lastConfig.bitrateKbps),
                        aeMode = json.optString("ae_mode", lastConfig.aeMode),
                        iso = json.optInt("iso", lastConfig.iso),
                        shutterNs = json.optLong("shutter_ns", lastConfig.shutterNs),
                        focusMode = json.optString("focus_mode", lastConfig.focusMode),
                        focusDistance = json.optDouble("focus_distance", lastConfig.focusDistance.toDouble()).toFloat(),
                        wbMode = json.optString("wb_mode", lastConfig.wbMode),
                        wbKelvin = json.optInt("wb_kelvin", lastConfig.wbKelvin),
                        torch = json.optBoolean("torch", lastConfig.torch),
                        blackout = json.optBoolean("blackout", lastConfig.blackout)
                    )
                    onControlConfig(lastConfig)
                }
            }
        }
    }

    private fun telemetryLoop() {
        while (running.get() && ctrlSocket?.isConnected == true) {
            try {
                Thread.sleep(5000)
                val (bat, charging) = readBattery()
                sendControlJson(JSONObject().apply {
                    put("type", "telemetry")
                    put("battery", bat)
                    put("charging", charging)
                    put("thermal", readThermalStatus())
                    put("sent_ts_ms", System.currentTimeMillis())
                })
            } catch (_: InterruptedException) {
                break
            }
        }
    }

    private fun readBattery(): Pair<Int, Boolean> {
        val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = intent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = intent?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
        val status = intent?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        val pct = if (level >= 0 && scale > 0) (level * 100) / scale else 100
        val charging = status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL
        return Pair(pct, charging)
    }

    private fun readThermalStatus(): String {
        val pm = context.getSystemService(Context.POWER_SERVICE) as PowerManager
        return when (pm.currentThermalStatus) {
            PowerManager.THERMAL_STATUS_NONE, PowerManager.THERMAL_STATUS_LIGHT -> "nominal"
            PowerManager.THERMAL_STATUS_MODERATE -> "moderate"
            else -> "severe"
        }
    }

    private fun closeSockets() {
        try { ctrlSocket?.close() } catch (_: Exception) {}
        try { mediaSocket?.close() } catch (_: Exception) {}
        ctrlSocket = null
        mediaSocket = null
        ctrlOut = null
        mediaOut = null
    }

    fun disconnect() {
        running.set(false)
        closeSockets()
        onStateChanged(false, "Disconnected")
    }
}
