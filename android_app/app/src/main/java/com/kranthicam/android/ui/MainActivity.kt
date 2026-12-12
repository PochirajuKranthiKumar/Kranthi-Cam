package com.kranthicam.android.ui

import android.Manifest
import android.content.Intent
import android.os.Bundle
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import com.kranthicam.android.camera.Camera2EncoderEngine
import com.kranthicam.android.camera.CameraCapabilityProbe
import com.kranthicam.android.camera.LensInfo
import com.kranthicam.android.camera.MicInfo
import com.kranthicam.android.camera.MicrophoneAudioStreamer
import com.kranthicam.android.camera.SupportedResolution
import com.kranthicam.android.protocol.BitratePreset
import com.kranthicam.android.protocol.CameraControlConfig
import com.kranthicam.android.service.StreamingForegroundService
import com.kranthicam.android.transport.StreamTransportClient
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    private lateinit var encoderEngine: Camera2EncoderEngine
    private var previewSurfaceView: SurfaceView? = null
    private val rotateCooldownSec = mutableIntStateOf(0)
    private var lastRotateClickMs = 0L
    private lateinit var micStreamer: MicrophoneAudioStreamer
    private var availableMics = mutableStateOf<List<MicInfo>>(emptyList())
    private var windowsMics = mutableStateOf<List<Pair<Int, String>>>(emptyList())
    private var selectedWindowsMic = mutableStateOf<Pair<Int, String>?>(null)
    private var showCameraSheet = mutableStateOf(false)
    private var showMicSheet = mutableStateOf(false)
    private lateinit var transport: StreamTransportClient

    private var statusState = mutableStateOf("Scan QR Code to Pair")
    private var isConnected = mutableStateOf(false)
    private var isStreaming = mutableStateOf(false)
    private var blackoutMode = mutableStateOf(false)
    private var showQualitySheet = mutableStateOf(false)
    private var pairedHostIp = mutableStateOf("")
    private var pairedCtrlPort: Int = 8443
    private var pairedMediaPort: Int = 8444
    private var pairingToken: String = ""
    @Volatile private var isTransitioning = false

    private var activeConfigState = mutableStateOf(CameraControlConfig())
    private var availableLenses = mutableStateOf<List<LensInfo>>(emptyList())
    private var supportedResolutions = mutableStateOf<List<SupportedResolution>>(emptyList())
    private var supportedFps = mutableStateOf<List<Int>>(listOf(24, 30, 60))

    // Kranthi-Cam Brand Palette
    private val bgDeep = Color(0xFF0A1124)
    private val bgCard = Color(0xFF131D36)
    private val bgTile = Color(0xFF1A2746)
    private val borderSubtle = Color(0xFF283A63)
    private val accentYellow = Color(0xFFFACC15)
    private val accentBlue = Color(0xFF2563EB)
    private val accentGreen = Color(0xFF22C55E)
    private val accentRed = Color(0xFFDC2626)
    private val textMuted = Color(0xFF94A3B8)

    private val permLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) {
            refreshHardwareCapabilities(activeConfigState.value.lensId)
        } else {
            statusState.value = "Camera permission required"
        }
    }

    private val qrLauncher = registerForActivityResult(ScanContract()) { result ->
        val raw = result.contents
        if (raw.isNullOrBlank()) {
            statusState.value = if (pairedHostIp.value.isNotEmpty()) "Paired (${pairedHostIp.value})" else "Scan QR Code to Pair"
        } else {
            handleScannedQr(raw)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        permLauncher.launch(Manifest.permission.CAMERA)
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            registerForActivityResult(ActivityResultContracts.RequestPermission()) {}.launch(Manifest.permission.RECORD_AUDIO)
        }
        refreshHardwareCapabilities("0")

        transport = StreamTransportClient(
            context = this,
            onControlConfig = { cfg ->
                runOnUiThread {
                    val lensChanged = cfg.lensId != activeConfigState.value.lensId
                    activeConfigState.value = cfg
                    blackoutMode.value = cfg.blackout
                    previewSurfaceView?.rotation = cfg.rotationDeg.toFloat()
                    if (lensChanged) refreshHardwareCapabilities(cfg.lensId)
                    encoderEngine.updateLiveControls(cfg)
                }
            },
            onKeyframeRequested = { encoderEngine.requestKeyFrame() },
            onHostResolved = { resolvedIp ->
                runOnUiThread {
                    if (pairedHostIp.value.isNotEmpty()) pairedHostIp.value = resolvedIp
                }
            },
            onWindowsAudioInputs = { pcList ->
                runOnUiThread {
                    windowsMics.value = pcList
                }
            },
            onStateChanged = { ok, txt ->
                runOnUiThread {
                    isConnected.value = ok
                    if (!ok) {
                        windowsMics.value = emptyList()
                        selectedWindowsMic.value = null
                    }
                    statusState.value = txt
                }
            }
        )

        micStreamer = MicrophoneAudioStreamer(
            context = this,
            onPcmFrame = { pcmBytes, ptsUs ->
                transport.sendPcmAudio(pcmBytes, ptsUs)
            }
        )

        encoderEngine = Camera2EncoderEngine(
            context = this,
            onEncodedNal = { payload, flags, ptsUs ->
                transport.sendMediaNal(payload, flags, ptsUs)
            },
            onEngineError = { errMsg ->
                runOnUiThread {
                    statusState.value = errMsg
                }
            }
        )

        setContent { KranthiAndroidUI() }
    }

    private fun refreshHardwareCapabilities(lensId: String) {
        val lenses = CameraCapabilityProbe.enumerateLenses(this)
        if (lenses.isNotEmpty()) {
            availableLenses.value = lenses
        }
        val mics = CameraCapabilityProbe.enumerateMicrophones(this)
        if (mics.isNotEmpty()) availableMics.value = mics
        val resList = CameraCapabilityProbe.enumerateSupportedResolutions(this, lensId)
        supportedResolutions.value = resList
        val fpsList = CameraCapabilityProbe.enumerateSupportedFps(this, lensId)
        supportedFps.value = fpsList
    }

    private fun applyManualConfig(newConfig: CameraControlConfig) {
        val lensChanged = newConfig.lensId != activeConfigState.value.lensId
        activeConfigState.value = newConfig
        runOnUiThread {
            previewSurfaceView?.rotation = newConfig.rotationDeg.toFloat()
            previewSurfaceView?.invalidate()
        }
        if (lensChanged) {
            refreshHardwareCapabilities(newConfig.lensId)
        }
        transport.syncLocalConfig(newConfig)
        if (isStreaming.value) {
            encoderEngine.updateLiveControls(newConfig)
            micStreamer.updateMic(newConfig.micId, newConfig.micEnabled)
            statusState.value = "Live: ${newConfig.width}×${newConfig.height} @ ${newConfig.fps}fps"
        }
    }

    private fun launchQrScanner() {
        if (isStreaming.value) {
            stopStreaming()
        }
        val options = ScanOptions().apply {
            setDesiredBarcodeFormats(ScanOptions.QR_CODE)
            setPrompt("Scan the QR Code in Kranthi Cam Studio")
            setBeepEnabled(true)
            setOrientationLocked(false)
        }
        qrLauncher.launch(options)
    }

    private fun handleScannedQr(raw: String) {
        val trimmed = raw.trim()
        var parsedIp = ""
        var parsedToken = ""

        var parsedCtrl = 8443
        var parsedMedia = 8444
        try {
            val json = JSONObject(trimmed)
            parsedIp = json.optString("ip", "").trim()
            parsedCtrl = json.optInt("c", json.optInt("ctrl_port", 8443))
            parsedMedia = json.optInt("m", json.optInt("media_port", 8444))
            parsedToken = json.optString("token", "").trim()
        } catch (_: Exception) {
            if (Regex("^\\d{1,3}(\\.\\d{1,3}){3}$").matches(trimmed)) {
                parsedIp = trimmed
            }
        }

        if (parsedIp.isNotEmpty()) {
            pairedHostIp.value = parsedIp
            pairedCtrlPort = parsedCtrl
            pairedMediaPort = parsedMedia
            pairingToken = parsedToken
            statusState.value = "Paired ($parsedIp)"
            window.decorView.postDelayed({
                startStreaming(parsedIp, parsedToken, parsedCtrl, parsedMedia)
            }, 200)
        } else {
            statusState.value = "Invalid QR code — scan PC QR"
        }
    }

    private fun currentLensLabel(lensId: String): String {
        val match = availableLenses.value.firstOrNull { it.id == lensId }
        return match?.name ?: if (lensId == "1") "Front Camera" else "Rear Camera"
    }

    @OptIn(ExperimentalMaterial3Api::class)
    @Composable
    private fun KranthiAndroidUI() {
        val cfg = activeConfigState.value
        val rotCooldown = rotateCooldownSec.intValue
        LaunchedEffect(rotCooldown) {
            if (rotCooldown > 0) {
                kotlinx.coroutines.delay(1000L)
                if (rotateCooldownSec.intValue > 0) {
                    rotateCooldownSec.intValue = rotateCooldownSec.intValue - 1
                }
            }
        }
        val effectiveMbps = encoderEngine.resolveEffectiveBitrateKbps(cfg) / 1000

        if (blackoutMode.value) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black)
                    .clickable { blackoutMode.value = false },
                contentAlignment = Alignment.Center
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text("KRANTHI-CAM STREAMING", color = Color(0xFF3B4A6B), fontWeight = FontWeight.Bold, fontSize = 14.sp)
                    Spacer(Modifier.height(6.dp))
                    Text("${cfg.width}×${cfg.height} · ${cfg.fps} FPS · Max Wi-Fi", color = Color(0xFF2A3652), fontSize = 12.sp)
                    Spacer(Modifier.height(12.dp))
                    Text("Tap anywhere to wake screen", color = Color(0xFF475569), fontSize = 12.sp)
                }
            }
            return
        }

        val bgBrush = Brush.verticalGradient(listOf(Color(0xFF0E1B3D), bgDeep))

        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(bgBrush)
                .systemBarsPadding()
        ) {
            // Single-screen non-scrolling layout: preview uses weight(1f) so everything fits cleanly
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 12.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                // 1. BRANDED HEADER BAR
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column {
                        Text(
                            text = buildAnnotatedString {
                                withStyle(SpanStyle(color = Color.White, fontWeight = FontWeight.ExtraBold)) {
                                    append("Kranthi-")
                                }
                                withStyle(SpanStyle(color = accentYellow, fontWeight = FontWeight.ExtraBold)) {
                                    append("Cam")
                                }
                            },
                            fontSize = 20.sp
                        )
                        Text("Smartphone Webcam • Max Wi-Fi", color = textMuted, fontSize = 11.sp)
                    }

                    Surface(
                        color = if (isConnected.value) Color(0xFF0F2E22) else bgCard,
                        shape = RoundedCornerShape(20.dp),
                        border = BorderStroke(1.dp, if (isConnected.value) accentGreen else borderSubtle)
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(8.dp)
                                    .clip(CircleShape)
                                    .background(if (isConnected.value) accentGreen else accentYellow)
                            )
                            Spacer(Modifier.width(6.dp))
                            Text(
                                text = if (isConnected.value) "Connected (${pairedHostIp.value})" else statusState.value,
                                color = if (isConnected.value) Color(0xFF86EFAC) else Color(0xFFE2E8F0),
                                fontSize = 11.sp,
                                fontWeight = FontWeight.SemiBold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                    }
                }

                // 2. FLEXIBLE LIVE CAMERA PREVIEW (Scales to fill remaining height on any phone without scrolling)
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f)
                        .clip(RoundedCornerShape(14.dp))
                        .border(1.dp, borderSubtle, RoundedCornerShape(14.dp))
                        .background(Color.Black)
                ) {
                    AndroidView(
                        factory = { ctx ->
                            SurfaceView(ctx).apply {
                                previewSurfaceView = this
                                rotation = cfg.rotationDeg.toFloat()
                                holder.addCallback(object : SurfaceHolder.Callback {
                                    override fun surfaceCreated(h: SurfaceHolder) {
                                        encoderEngine.setPreviewSurface(h.surface)
                                    }
                                    override fun surfaceChanged(h: SurfaceHolder, f: Int, w: Int, ht: Int) {}
                                    override fun surfaceDestroyed(h: SurfaceHolder) {
                                        encoderEngine.setPreviewSurface(null)
                                    }
                                })
                            }
                        },
                        modifier = Modifier.fillMaxSize().also {
                            previewSurfaceView?.rotation = cfg.rotationDeg.toFloat()
                        }
                    )

                    // Top-left Quality Badge (tap to open all mobile video qualities)
                    Surface(
                        color = Color(0xB30A1124),
                        shape = RoundedCornerShape(10.dp),
                        border = BorderStroke(1.dp, Color(0x663B82F6)),
                        modifier = Modifier
                            .align(Alignment.TopStart)
                            .padding(8.dp)
                            .clickable {
                                refreshHardwareCapabilities(cfg.lensId)
                                showQualitySheet.value = true
                            }
                    ) {
                        Text(
                            text = "${cfg.width}×${cfg.height} · ${cfg.fps} FPS",
                            color = Color.White,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp)
                        )
                    }

                    // Top-right Torch Toggle Badge
                    Surface(
                        color = if (cfg.torch) accentYellow else Color(0xB30A1124),
                        shape = CircleShape,
                        border = BorderStroke(1.dp, if (cfg.torch) accentYellow else borderSubtle),
                        modifier = Modifier
                            .align(Alignment.TopEnd)
                            .padding(8.dp)
                            .clickable { applyManualConfig(cfg.copy(torch = !cfg.torch)) }
                    ) {
                        Text(
                            text = if (cfg.torch) "⚡ ON" else "⚡",
                            color = if (cfg.torch) Color.Black else Color.White,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp)
                        )
                    }

                    // Bottom-left Lens Badge
                    Surface(
                        color = Color(0xB30A1124),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier
                            .align(Alignment.BottomStart)
                            .padding(8.dp)
                    ) {
                        Text(
                            text = currentLensLabel(cfg.lensId).uppercase(),
                            color = Color(0xFFE2E8F0),
                            fontSize = 10.sp,
                            fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp)
                        )
                    }

                    // Bottom-right Max Wi-Fi Bandwidth Badge
                    Surface(
                        color = Color(0xB30A1124),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier
                            .align(Alignment.BottomEnd)
                            .padding(8.dp)
                    ) {
                        Text(
                            text = "Max Wi-Fi · ${effectiveMbps} Mbps",
                            color = Color(0xFF93C5FD),
                            fontSize = 10.sp,
                            fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp)
                        )
                    }
                }

                // 3. AUTO-FETCHED WINDOWS PC WIFI CONNECTION BAR (No manual IP edit, No USB Mode)
                Surface(
                    color = bgCard,
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(1.dp, borderSubtle),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp)
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Windows PC (Auto Wi-Fi)",
                                color = textMuted,
                                fontSize = 11.sp,
                                fontWeight = FontWeight.Medium
                            )
                            Spacer(Modifier.height(2.dp))
                            Text(
                                text = if (pairedHostIp.value.isNotEmpty()) pairedHostIp.value else "Not Paired (Scan QR)",
                                color = if (isConnected.value) accentGreen else Color.White,
                                fontWeight = FontWeight.Bold,
                                fontSize = 15.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }

                        Button(
                            onClick = { launchQrScanner() },
                            colors = ButtonDefaults.buttonColors(containerColor = accentBlue),
                            shape = RoundedCornerShape(10.dp),
                            contentPadding = PaddingValues(horizontal = 14.dp, vertical = 0.dp),
                            modifier = Modifier.height(42.dp)
                        ) {
                            Text("Scan QR Code", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                        }
                    }
                }

                // 4. COMPACT STREAM CONTROLS CARD (Fits cleanly with zero scrolling)
                Surface(
                    color = bgCard,
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(1.dp, borderSubtle),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(
                        modifier = Modifier.padding(10.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Button(
                            onClick = { toggleStreaming() },
                            colors = ButtonDefaults.buttonColors(
                                containerColor = if (isStreaming.value) accentRed else accentBlue
                            ),
                            shape = RoundedCornerShape(10.dp),
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(44.dp)
                        ) {
                            Text(
                                text = if (isStreaming.value) "■  STOP STREAM" else "▶  START STREAM",
                                color = Color.White,
                                fontWeight = FontWeight.ExtraBold,
                                fontSize = 14.sp,
                                maxLines = 1
                            )
                        }

                        val totalAudioInputs = availableMics.value.size + windowsMics.value.size
                        val activeMicLabel = selectedWindowsMic.value?.second
                            ?: availableMics.value.firstOrNull { it.id == cfg.micId }?.name
                            ?: availableMics.value.firstOrNull()?.name
                            ?: "Phone Microphone"

                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            ControlTile(
                                title = "Cameras (${availableLenses.value.size})",
                                subtitle = currentLensLabel(cfg.lensId),
                                modifier = Modifier.weight(1f),
                                onClick = {
                                    refreshHardwareCapabilities(cfg.lensId)
                                    showCameraSheet.value = true
                                }
                            )
                            ControlTile(
                                title = "Microphone (${totalAudioInputs})",
                                subtitle = if (cfg.micEnabled || selectedWindowsMic.value != null) activeMicLabel else "Mic Muted",
                                modifier = Modifier.weight(1f),
                                onClick = {
                                    refreshHardwareCapabilities(cfg.lensId)
                                    showMicSheet.value = true
                                }
                            )
                        }

                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            ControlTile(
                                title = "Video Quality",
                                subtitle = "${cfg.width}×${cfg.height} @ ${cfg.fps}fps (${supportedResolutions.value.size} modes)",
                                highlight = true,
                                modifier = Modifier.weight(1f),
                                onClick = {
                                    refreshHardwareCapabilities(cfg.lensId)
                                    showQualitySheet.value = true
                                }
                            )

                        }

                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            ControlTile(
                                title = "Flash / Torch",
                                subtitle = if (cfg.torch) "Torch: ON" else "Torch: OFF",
                                modifier = Modifier.weight(1f),
                                onClick = { applyManualConfig(cfg.copy(torch = !cfg.torch)) }
                            )
                            ControlTile(
                                title = "Run Background",
                                subtitle = "Keep Video Live",
                                modifier = Modifier.weight(1f),
                                onClick = {
                                    if (!isStreaming.value && pairedHostIp.value.isNotEmpty()) {
                                        startStreaming(pairedHostIp.value, pairingToken, pairedCtrlPort, pairedMediaPort)
                                    }
                                    ContextCompat.startForegroundService(
                                        this@MainActivity,
                                        Intent(this@MainActivity, StreamingForegroundService::class.java)
                                    )
                                    moveTaskToBack(true)
                                }
                            )
                        }

                        Button(
                            onClick = { exitAppCleanly() },
                            colors = ButtonDefaults.buttonColors(
                                containerColor = Color(0xFF1E293B),
                                contentColor = Color(0xFFFCA5A5)
                            ),
                            border = BorderStroke(1.dp, Color(0xFF7F1D1D)),
                            shape = RoundedCornerShape(10.dp),
                            contentPadding = PaddingValues(vertical = 8.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text(
                                text = "Exit App · Stop Stream & Close",
                                fontWeight = FontWeight.Bold,
                                fontSize = 12.sp
                            )
                        }
                    }
                }
            }


            if (showCameraSheet.value) {
                ModalBottomSheet(
                    onDismissRequest = { showCameraSheet.value = false },
                    containerColor = bgCard,
                    contentColor = Color.White
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp)
                            .padding(bottom = 20.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Text("Select Mobile Camera (${availableLenses.value.size})", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 17.sp)
                        availableLenses.value.forEach { lens ->
                            val isSel = (cfg.lensId == lens.id)
                            Surface(
                                color = if (isSel) Color(0x332563EB) else bgTile,
                                shape = RoundedCornerShape(10.dp),
                                border = BorderStroke(1.dp, if (isSel) accentYellow else borderSubtle),
                                modifier = Modifier.fillMaxWidth().clickable {
                                    applyManualConfig(cfg.copy(lensId = lens.id))
                                    showCameraSheet.value = false
                                }
                            ) {
                                Row(
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 11.dp)
                                ) {
                                    Text(lens.name, color = Color.White, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                                    if (isSel) Text("✓ Active", color = accentYellow, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                                }
                            }
                        }
                    }
                }
            }

            if (showMicSheet.value) {
                ModalBottomSheet(
                    onDismissRequest = { showMicSheet.value = false },
                    containerColor = bgCard,
                    contentColor = Color.White
                ) {
                    LazyColumn(
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(max = 440.dp)
                            .padding(horizontal = 16.dp)
                            .padding(bottom = 20.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        item {
                            Row(
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Text("Audio Input Devices", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 17.sp)
                                FilterChip(
                                    selected = cfg.micEnabled,
                                    onClick = { applyManualConfig(cfg.copy(micEnabled = !cfg.micEnabled)) },
                                    label = { Text(if (cfg.micEnabled) "Mic Enabled" else "Mic Muted") }
                                )
                            }
                        }

                        item {
                            Text(
                                text = "Connected Mobile Audio Input Devices (${availableMics.value.size})",
                                color = accentYellow,
                                fontWeight = FontWeight.Bold,
                                fontSize = 12.sp
                            )
                        }

                        items(availableMics.value) { mic ->
                            val isSel = (selectedWindowsMic.value == null && cfg.micId == mic.id && cfg.micEnabled)
                            Surface(
                                color = if (isSel) Color(0x332563EB) else bgTile,
                                shape = RoundedCornerShape(10.dp),
                                border = BorderStroke(1.dp, if (isSel) accentYellow else borderSubtle),
                                modifier = Modifier.fillMaxWidth().clickable {
                                    selectedWindowsMic.value = null
                                    applyManualConfig(cfg.copy(micId = mic.id, micEnabled = true))
                                    showMicSheet.value = false
                                }
                            ) {
                                Row(
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 11.dp)
                                ) {
                                    Text(mic.name, color = Color.White, fontWeight = FontWeight.Bold, fontSize = 14.sp, modifier = Modifier.weight(1f))
                                    if (isSel) Text("✓ Active", color = accentYellow, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                                }
                            }
                        }

                        item {
                            Spacer(Modifier.height(4.dp))
                            Text(
                                text = if (windowsMics.value.isNotEmpty())
                                    "Connected Windows App Audio Input Devices (${windowsMics.value.size})"
                                else
                                    "Connected Windows App Audio Input Devices (Connect PC to load)",
                                color = Color(0xFF93C5FD),
                                fontWeight = FontWeight.Bold,
                                fontSize = 12.sp
                            )
                        }

                        if (windowsMics.value.isEmpty()) {
                            item {
                                Surface(
                                    color = bgTile,
                                    shape = RoundedCornerShape(10.dp),
                                    border = BorderStroke(1.dp, borderSubtle),
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Text(
                                        text = "Pair & connect with Windows Kranthi Cam Studio to list Windows audio inputs",
                                        color = textMuted,
                                        fontSize = 12.sp,
                                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)
                                    )
                                }
                            }
                        } else {
                            items(windowsMics.value) { pcMic ->
                                val isSel = (selectedWindowsMic.value?.first == pcMic.first && selectedWindowsMic.value?.second == pcMic.second)
                                Surface(
                                    color = if (isSel) Color(0x332563EB) else bgTile,
                                    shape = RoundedCornerShape(10.dp),
                                    border = BorderStroke(1.dp, if (isSel) accentYellow else borderSubtle),
                                    modifier = Modifier.fillMaxWidth().clickable {
                                        selectedWindowsMic.value = pcMic
                                        transport.selectWindowsAudioInput(pcMic.first)
                                        showMicSheet.value = false
                                    }
                                ) {
                                    Row(
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                        verticalAlignment = Alignment.CenterVertically,
                                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 11.dp)
                                    ) {
                                        Text(pcMic.second, color = Color.White, fontWeight = FontWeight.Bold, fontSize = 14.sp, modifier = Modifier.weight(1f))
                                        if (isSel) Text("✓ Active", color = accentYellow, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // 5. ALL AVAILABLE MOBILE VIDEO QUALITIES SHEET (Matches Windows Studio list)
            if (showQualitySheet.value) {
                ModalBottomSheet(
                    onDismissRequest = { showQualitySheet.value = false },
                    containerColor = bgCard,
                    contentColor = Color.White
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp)
                            .padding(bottom = 20.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Text(
                            text = "Video Quality (${currentLensLabel(cfg.lensId)})",
                            color = Color.White,
                            fontWeight = FontWeight.Bold,
                            fontSize = 17.sp
                        )
                        Text(
                            text = "All ${supportedResolutions.value.size} resolutions supported by this mobile camera:",
                            color = textMuted,
                            fontSize = 12.sp
                        )

                        // Frame Rate Selector Row (Dynamic from phone camera)
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text("FPS:", color = accentYellow, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                            supportedFps.value.forEach { fps ->
                                FilterChip(
                                    selected = (cfg.fps == fps),
                                    onClick = { applyManualConfig(cfg.copy(fps = fps)) },
                                    label = { Text("$fps fps", fontSize = 12.sp) }
                                )
                            }
                        }

                        // Wi-Fi Bandwidth Selector Row (Defaults to Max Wi-Fi)
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text("Wi-Fi:", color = accentYellow, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                            BitratePreset.entries.forEach { preset ->
                                FilterChip(
                                    selected = (cfg.bitrateKbps == preset.kbps),
                                    onClick = { applyManualConfig(cfg.copy(bitrateKbps = preset.kbps)) },
                                    label = { Text(preset.label, fontSize = 11.sp) }
                                )
                            }
                        }

                        HorizontalDivider(color = borderSubtle)

                        LazyColumn(
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(max = 320.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            items(supportedResolutions.value) { res ->
                                val isSelected = (cfg.width == res.width && cfg.height == res.height)
                                Surface(
                                    color = if (isSelected) Color(0x332563EB) else bgTile,
                                    shape = RoundedCornerShape(12.dp),
                                    border = BorderStroke(1.dp, if (isSelected) accentYellow else borderSubtle),
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable {
                                            applyManualConfig(cfg.copy(width = res.width, height = res.height))
                                            showQualitySheet.value = false
                                        }
                                ) {
                                    Row(
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                        verticalAlignment = Alignment.CenterVertically,
                                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)
                                    ) {
                                        Column {
                                            Text(
                                                text = "${res.label} (${res.tag})",
                                                color = Color.White,
                                                fontWeight = FontWeight.Bold,
                                                fontSize = 14.sp
                                            )
                                            Text(
                                                text = "${cfg.fps} FPS • ${encoderEngine.resolveEffectiveBitrateKbps(cfg.copy(width = res.width, height = res.height)) / 1000} Mbps Wi-Fi",
                                                color = textMuted,
                                                fontSize = 11.sp
                                            )
                                        }
                                        if (isSelected) {
                                            Text(
                                                text = "✓ Active",
                                                color = accentYellow,
                                                fontWeight = FontWeight.Bold,
                                                fontSize = 13.sp
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    @Composable
    private fun ControlTile(
        title: String,
        subtitle: String,
        modifier: Modifier = Modifier,
        highlight: Boolean = false,
        enabled: Boolean = true,
        onClick: () -> Unit
    ) {
        Surface(
            color = if (enabled) bgTile else Color(0xFF0E162B),
            shape = RoundedCornerShape(10.dp),
            border = BorderStroke(1.dp, if (!enabled) Color(0xFF1F2D4D) else if (highlight) accentYellow else borderSubtle),
            modifier = modifier
                .height(52.dp)
                .clickable(enabled = enabled, onClick = onClick)
        ) {
            Column(
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 10.dp, vertical = 5.dp)
            ) {
                Text(
                    text = title,
                    color = if (!enabled) textMuted else if (highlight) accentYellow else Color.White,
                    fontWeight = FontWeight.Bold,
                    fontSize = 13.sp,
                    textAlign = androidx.compose.ui.text.style.TextAlign.Center,
                    maxLines = 1,
                    modifier = Modifier.fillMaxWidth()
                )
                Spacer(Modifier.height(1.dp))
                Text(
                    text = subtitle,
                    color = textMuted,
                    fontSize = 11.sp,
                    textAlign = androidx.compose.ui.text.style.TextAlign.Center,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.fillMaxWidth()
                )
            }
        }
    }

    private fun startStreaming(
        targetHost: String = pairedHostIp.value,
        token: String = pairingToken,
        ctrlPort: Int = pairedCtrlPort,
        mediaPort: Int = pairedMediaPort
    ) {
        if (isTransitioning) return
        val host = targetHost.trim()
        if (host.isEmpty()) {
            statusState.value = "Scan QR Code first to pair"
            launchQrScanner()
            return
        }
        isTransitioning = true
        try {
            val cfg = activeConfigState.value
            transport.syncLocalConfig(cfg)
            ContextCompat.startForegroundService(this, Intent(this, StreamingForegroundService::class.java))
            transport.connect(host, token, ctrlPort, mediaPort)
            encoderEngine.start(cfg)
            if (cfg.micEnabled) micStreamer.start(cfg.micId)
            isStreaming.value = true
            statusState.value = "Streaming to $host"
            try {
                val m = transport.javaClass.getDeclaredMethod("sendControlJson", org.json.JSONObject::class.java)
                m.isAccessible = true
                m.invoke(transport, org.json.JSONObject().apply {
                    put("type", "stream_state")
                    put("streaming", true)
                })
            } catch (_: Exception) {}
        } finally {
            isTransitioning = false
        }
    }

    private fun exitAppCleanly() {
        try {
            micStreamer.stop()
        } catch (_: Exception) {}
        try {
            encoderEngine.stop()
        } catch (_: Exception) {}
        try {
            val m = transport.javaClass.getDeclaredMethod("sendControlJson", org.json.JSONObject::class.java)
            m.isAccessible = true
            m.invoke(transport, org.json.JSONObject().apply {
                put("type", "stream_state")
                put("streaming", false)
            })
        } catch (_: Exception) {}
        try {
            transport.disconnect()
        } catch (_: Exception) {}
        try {
            stopService(Intent(this, StreamingForegroundService::class.java))
        } catch (_: Exception) {}
        isStreaming.value = false
        isConnected.value = false
        finishAndRemoveTask()
    }

    private fun stopStreaming() {
        if (isTransitioning) return
        isTransitioning = true
        try {
            try {
                val m = transport.javaClass.getDeclaredMethod("sendControlJson", org.json.JSONObject::class.java)
                m.isAccessible = true
                m.invoke(transport, org.json.JSONObject().apply {
                    put("type", "stream_state")
                    put("streaming", false)
                })
            } catch (_: Exception) {}
            isStreaming.value = false
            isConnected.value = false
            micStreamer.stop()
            encoderEngine.stop()
            transport.disconnect()
            stopService(Intent(this, StreamingForegroundService::class.java))
            statusState.value = if (pairedHostIp.value.isNotEmpty()) "Stopped (${pairedHostIp.value})" else "Scan QR Code to Pair"
        } finally {
            isTransitioning = false
        }
    }

    private fun toggleStreaming() {
        if (isTransitioning) return
        if (!isStreaming.value) {
            startStreaming(pairedHostIp.value, pairingToken, pairedCtrlPort, pairedMediaPort)
        } else {
            stopStreaming()
        }
    }

    override fun onStop() {
        super.onStop()
        if (isStreaming.value) {
            ContextCompat.startForegroundService(this, Intent(this, StreamingForegroundService::class.java))
        }
    }

    override fun onResume() {
        super.onResume()
        if (isStreaming.value) {
            ContextCompat.startForegroundService(this, Intent(this, StreamingForegroundService::class.java))
        }
    }

    override fun onDestroy() {
        if (!isStreaming.value || isFinishing) {
            try { micStreamer.stop() } catch (_: Exception) {}
            try { encoderEngine.stop() } catch (_: Exception) {}
            try { transport.disconnect() } catch (_: Exception) {}
            try { stopService(Intent(this, StreamingForegroundService::class.java)) } catch (_: Exception) {}
        }
        super.onDestroy()
    }
}
