package com.kranthicam.android.transport

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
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
import java.net.Inet4Address
import java.net.InetSocketAddress
import java.net.Socket
import java.nio.ByteBuffer
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference

class StreamTransportClient(
    private val context: Context,
    private val onControlConfig: (CameraControlConfig) -> Unit,
    private val onKeyframeRequested: () -> Unit,
    private val onHostResolved: (resolvedIp: String) -> Unit = {},
    private val onWindowsAudioInputs: (List<Pair<Int, String>>) -> Unit = {},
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
    private var wifiLock: WifiManager.WifiLock? = null
    @Volatile private var loopThread: Thread? = null

    fun syncLocalConfig(config: CameraControlConfig) {
        val lensChanged = config.lensId != lastConfig.lensId
        lastConfig = config
        if (lensChanged && ctrlSocket?.isConnected == true) {
            sendHandshake("")
        }
    }

    @Suppress("DEPRECATION")
    private fun acquireMaxWifiLock() {
        if (wifiLock?.isHeld == true) return
        try {
            val wm = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            val mode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                WifiManager.WIFI_MODE_FULL_LOW_LATENCY
            } else {
                WifiManager.WIFI_MODE_FULL_HIGH_PERF
            }
            wifiLock = wm.createWifiLock(mode, "KranthiCam:MaxWifiBandwidth").apply {
                setReferenceCounted(false)
                acquire()
            }
        } catch (_: Exception) {}
    }

    private fun releaseMaxWifiLock() {
        try {
            if (wifiLock?.isHeld == true) wifiLock?.release()
        } catch (_: Exception) {}
        wifiLock = null
    }

    private fun findWifiNetwork(): Network? {
        return try {
            val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            cm.allNetworks.firstOrNull { net ->
                val caps = cm.getNetworkCapabilities(net)
                caps != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
            }
        } catch (_: Exception) {
            null
        }
    }

    fun discoverStudioHostAuto(timeoutMs: Long = 3500L): String? {
        val found = AtomicReference<String?>(null)
        val latch = CountDownLatch(1)
        val nsd = context.getSystemService(Context.NSD_SERVICE) as NsdManager

        val listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(regType: String) {}
            override fun onServiceFound(service: NsdServiceInfo) {
                if (service.serviceType.contains("_kranthicam")) {
                    try {
                        @Suppress("DEPRECATION")
                        nsd.resolveService(service, object : NsdManager.ResolveListener {
                            override fun onResolveFailed(si: NsdServiceInfo, errorCode: Int) {}
                            override fun onServiceResolved(si: NsdServiceInfo) {
                                @Suppress("DEPRECATION")
                                val addr = si.host?.hostAddress
                                if (!addr.isNullOrBlank() && !addr.startsWith("127.")) {
                                    found.compareAndSet(null, addr)
                                    latch.countDown()
                                }
                            }
                        })
                    } catch (_: Exception) {}
                }
            }
            override fun onServiceLost(service: NsdServiceInfo) {}
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) { latch.countDown() }
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
        }

        try {
            nsd.discoverServices("_kranthicam._tcp.", NsdManager.PROTOCOL_DNS_SD, listener)
            latch.await(timeoutMs, TimeUnit.MILLISECONDS)
        } catch (_: Exception) {
        } finally {
            try { nsd.stopServiceDiscovery(listener) } catch (_: Exception) {}
        }

        found.get()?.let { return it }

        val localIp = getLocalWifiIpv4() ?: return null
        val prefix = localIp.substringBeforeLast(".")
        val pool = Executors.newFixedThreadPool(32)
        val scanLatch = CountDownLatch(1)
        for (i in 1..254) {
            val candidate = "$prefix.$i"
            if (candidate == localIp) continue
            pool.execute {
                if (found.get() != null) return@execute
                try {
                    Socket().use { s ->
                        s.connect(InetSocketAddress(candidate, ProtocolConstants.PORT_CONTROL), 220)
                        found.compareAndSet(null, candidate)
                        scanLatch.countDown()
                    }
                } catch (_: Exception) {}
            }
        }
        try { scanLatch.await(1800L, TimeUnit.MILLISECONDS) } catch (_: Exception) {}
        pool.shutdownNow()
        return found.get()
    }

    private fun getLocalWifiIpv4(): String? {
        return try {
            val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            val wifiNet = findWifiNetwork() ?: cm.activeNetwork ?: return null
            val props = cm.getLinkProperties(wifiNet) ?: return null
            props.linkAddresses
                .map { it.address }
                .filterIsInstance<Inet4Address>()
                .firstOrNull { !it.isLoopbackAddress }
                ?.hostAddress
        } catch (_: Exception) {
            null
        }
    }

    fun connect(pairedHost: String, token: String = "", ctrlPort: Int = ProtocolConstants.PORT_CONTROL, mediaPort: Int = ProtocolConstants.PORT_MEDIA) {
        stopConnectionLoop()
        val targetHost = pairedHost.trim()
        if (targetHost.isEmpty()) {
            onStateChanged(false, "Scan QR Code to Pair")
            return
        }

        running.set(true)
        seqNum.set(0)
        acquireMaxWifiLock()

        val worker = Thread({
            while (running.get()) {
                try {
                    onStateChanged(false, "Connecting to $targetHost...")
                    val wifiNet = findWifiNetwork()

                    val cs = Socket().apply {
                        wifiNet?.bindSocket(this)
                        tcpNoDelay = true
                        trafficClass = 0x10
                        connect(InetSocketAddress(targetHost, ctrlPort), 4000)
                    }
                    val ms = Socket().apply {
                        wifiNet?.bindSocket(this)
                        tcpNoDelay = true
                        sendBufferSize = 1024 * 1024
                        trafficClass = 0x10
                        connect(InetSocketAddress(targetHost, mediaPort), 4000)
                    }

                    ctrlSocket = cs
                    mediaSocket = ms
                    ctrlOut = DataOutputStream(cs.getOutputStream())
                    mediaOut = DataOutputStream(ms.getOutputStream())
                    sendHandshake(token)
                    onHostResolved(targetHost)
                    onStateChanged(true, "Connected ($targetHost)")

                    val telThread = Thread { telemetryLoop() }.apply { start() }
                    readControlLoop(DataInputStream(cs.getInputStream()))
                    telThread.interrupt()
                } catch (_: Exception) {
                    if (!running.get()) break
                    onStateChanged(false, "Reconnecting to $targetHost...")
                    closeSockets()
                    try { Thread.sleep(1000) } catch (_: InterruptedException) { break }
                }
            }
            closeSockets()
            releaseMaxWifiLock()
            onStateChanged(false, "Ready")
        }, "KranthiTransportLoop")
        loopThread = worker
        worker.start()
    }

    fun sendMediaNal(payload: ByteArray, flags: Int, ptsUs: Long) {
        if (!running.get()) return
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

    fun sendPcmAudio(pcmBytes: ByteArray, ptsUs: Long) {
        if (!running.get()) return
        val out = mediaOut ?: return
        synchronized(mediaLock) {
            try {
                val hdr = FrameHeaderEncoder.pack(headerBuf, ProtocolConstants.STREAM_PCM16, 0, ptsUs, pcmBytes.size, seqNum.getAndIncrement())
                out.write(hdr)
                out.write(pcmBytes)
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
        val mics = CameraCapabilityProbe.enumerateMicrophones(context)
        val resList = CameraCapabilityProbe.enumerateSupportedResolutions(context, lastConfig.lensId)
        val (bat, charging) = readBattery()
        sendControlJson(JSONObject().apply {
            put("type", "handshake")
            put("token", token)
            put("platform", "android")
            put("device_name", "${Build.MANUFACTURER} ${Build.MODEL}")
            put("lenses", CameraCapabilityProbe.lensesToJson(lenses))
            put("microphones", CameraCapabilityProbe.micsToJson(mics))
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
                "pc_audio_inputs" -> {
                    val arr = json.optJSONArray("devices")
                    val list = mutableListOf<Pair<Int, String>>()
                    if (arr != null) {
                        for (i in 0 until arr.length()) {
                            val item = arr.optJSONObject(i) ?: continue
                            val id = item.optInt("id", i)
                            val name = item.optString("name", "Windows Audio Input")
                            list.add(Pair(id, name))
                        }
                    }
                    onWindowsAudioInputs(list)
                }
                "set_camera_config" -> {
                    lastConfig = lastConfig.copy(
                        lensId = json.optString("lens_id", lastConfig.lensId),
                        micId = json.optInt("mic_id", lastConfig.micId),
                        micEnabled = json.optBoolean("mic_enabled", lastConfig.micEnabled),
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
                        rotationDeg = json.optInt("rotation_deg", lastConfig.rotationDeg),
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

    private fun stopConnectionLoop() {
        running.set(false)
        closeSockets()
        releaseMaxWifiLock()
        loopThread?.interrupt()
        loopThread = null
    }

    fun selectWindowsAudioInput(deviceId: Int) {
        sendControlJson(JSONObject().apply {
            put("type", "set_pc_audio_input")
            put("device_id", deviceId)
        })
    }

    fun disconnect() {
        stopConnectionLoop()
        onStateChanged(false, "Disconnected")
    }
}
