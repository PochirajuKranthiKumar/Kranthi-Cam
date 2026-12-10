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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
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
import com.kranthicam.android.camera.SupportedResolution
import com.kranthicam.android.protocol.BitratePreset
import com.kranthicam.android.protocol.CameraControlConfig
import com.kranthicam.android.service.StreamingForegroundService
import com.kranthicam.android.transport.StreamTransportClient
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    private lateinit var encoderEngine: Camera2EncoderEngine
    private lateinit var transport: StreamTransportClient

    private var statusState = mutableStateOf("Ready to Connect")
    private var isConnected = mutableStateOf(false)
    private var isStreaming = mutableStateOf(false)
    private var blackoutMode = mutableStateOf(false)
    private var showQualitySheet = mutableStateOf(false)
    private var hostIp = mutableStateOf("192.168.1.42")
    private var useUsb = mutableStateOf(false)
    private var pairingToken: String = ""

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
            statusState.value = "QR scan cancelled"
        } else {
            handleScannedQr(raw)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        permLauncher.launch(Manifest.permission.CAMERA)
        refreshHardwareCapabilities("0")

        transport = StreamTransportClient(
            context = this,
            onControlConfig = { cfg ->
                runOnUiThread {
                    val lensChanged = cfg.lensId != activeConfigState.value.lensId
                    activeConfigState.value = cfg
                    blackoutMode.value = cfg.blackout
                    if (lensChanged) refreshHardwareCapabilities(cfg.lensId)
                    encoderEngine.updateLiveControls(cfg)
                }
            },
            onKeyframeRequested = { encoderEngine.requestKeyFrame() },
            onStateChanged = { ok, txt ->
                runOnUiThread {
                    isConnected.value = ok
                    statusState.value = txt
                }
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
        val resList = CameraCapabilityProbe.enumerateSupportedResolutions(this, lensId)
        supportedResolutions.value = resList
        val fpsList = CameraCapabilityProbe.enumerateSupportedFps(this, lensId)
        supportedFps.value = fpsList
    }

    private fun applyManualConfig(newConfig: CameraControlConfig) {
        val lensChanged = newConfig.lensId != activeConfigState.value.lensId
        activeConfigState.value = newConfig
        if (lensChanged) {
            refreshHardwareCapabilities(newConfig.lensId)
        }
        transport.syncLocalConfig(newConfig)
        if (isStreaming.value) {
            encoderEngine.updateLiveControls(newConfig)
            statusState.value = "Live: ${newConfig.width}×${newConfig.height} @ ${newConfig.fps}fps"
        }
    }

    private fun launchQrScanner() {
        if (isStreaming.value) {
            stopStreaming()
        }
        val options = ScanOptions().apply {
            setDesiredBarcodeFormats(ScanOptions.QR_CODE)
            setPrompt("Scan the QR Code in Kranthi Cam Desktop")
            setBeepEnabled(true)
            setOrientationLocked(false)
        }
        qrLauncher.launch(options)
    }

    private fun handleScannedQr(raw: String) {
        val trimmed = raw.trim()
        var parsedIp = ""
        var parsedToken = ""

        try {
            val json = JSONObject(trimmed)
            parsedIp = json.optString("ip", "").trim()
            parsedToken = json.optString("token", "").trim()
        } catch (_: Exception) {
            if (Regex("^\\d{1,3}(\\.\\d{1,3}){3}$").matches(trimmed)) {
                parsedIp = trimmed
            }
        }

        if (parsedIp.isNotEmpty()) {
            useUsb.value = false
            hostIp.value = parsedIp
            pairingToken = parsedToken
            statusState.value = "Paired ($parsedIp)"
            window.decorView.postDelayed({
                startStreaming(parsedIp, parsedToken)
            }, 300)
        } else {
            statusState.value = "Invalid Kranthi Cam QR code"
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
                    Text("${cfg.width}×${cfg.height} · ${cfg.fps} FPS", color = Color(0xFF2A3652), fontSize = 12.sp)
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
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 14.dp, vertical = 10.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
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
                            fontSize = 21.sp
                        )
                        Text("Smartphone Webcam", color = textMuted, fontSize = 11.sp)
                    }

                    // Status Pill
                    Surface(
                        color = if (isConnected.value) Color(0xFF0F2E22) else bgCard,
                        shape = RoundedCornerShape(20.dp),
                        border = BorderStroke(1.dp, if (isConnected.value) accentGreen else borderSubtle)
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp)
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(8.dp)
                                    .clip(CircleShape)
                                    .background(if (isConnected.value) accentGreen else accentYellow)
                            )
                            Spacer(Modifier.width(6.dp))
                            Text(
                                text = if (isConnected.value) "Connected" else statusState.value,
                                color = if (isConnected.value) Color(0xFF86EFAC) else Color(0xFFE2E8F0),
                                fontSize = 12.sp,
                                fontWeight = FontWeight.SemiBold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                    }
                }

                // 2. ROUNDED LIVE CAMERA PREVIEW WITH FLOATING HUD BADGES
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(320.dp)
                        .clip(RoundedCornerShape(16.dp))
                        .border(1.dp, borderSubtle, RoundedCornerShape(16.dp))
                        .background(Color.Black)
                ) {
                    AndroidView(
                        factory = { ctx ->
                            SurfaceView(ctx).apply {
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
                        modifier = Modifier.fillMaxSize()
                    )

                    // Top-left Quality Badge (tap to open all mobile video qualities!)
                    Surface(
                        color = Color(0xB30A1124),
                        shape = RoundedCornerShape(12.dp),
                        border = BorderStroke(1.dp, Color(0x663B82F6)),
                        modifier = Modifier
                            .align(Alignment.TopStart)
                            .padding(10.dp)
                            .clickable { showQualitySheet.value = true }
                    ) {
                        Text(
                            text = "${cfg.width}×${cfg.height} · ${cfg.fps} FPS",
                            color = Color.White,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                        )
                    }

                    // Top-right Torch Toggle Badge
                    Surface(
                        color = if (cfg.torch) accentYellow else Color(0xB30A1124),
                        shape = CircleShape,
                        border = BorderStroke(1.dp, if (cfg.torch) accentYellow else borderSubtle),
                        modifier = Modifier
                            .align(Alignment.TopEnd)
                            .padding(10.dp)
                            .clickable { applyManualConfig(cfg.copy(torch = !cfg.torch)) }
                    ) {
                        Text(
                            text = if (cfg.torch) "⚡ ON" else "⚡",
                            color = if (cfg.torch) Color.Black else Color.White,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                        )
                    }

                    // Bottom-left Lens Badge
                    Surface(
                        color = Color(0xB30A1124),
                        shape = RoundedCornerShape(10.dp),
                        modifier = Modifier
                            .align(Alignment.BottomStart)
                            .padding(10.dp)
                    ) {
                        Text(
                            text = currentLensLabel(cfg.lensId).uppercase(),
                            color = Color(0xFFE2E8F0),
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp)
                        )
                    }

                    // Bottom-right Bitrate & Transport Badge
                    Surface(
                        color = Color(0xB30A1124),
                        shape = RoundedCornerShape(10.dp),
                        modifier = Modifier
                            .align(Alignment.BottomEnd)
                            .padding(10.dp)
                    ) {
                        val modeStr = if (useUsb.value) "Wired USB" else "Wi-Fi"
                        Text(
                            text = "${cfg.bitrateKbps / 1000} Mbps · $modeStr",
                            color = Color(0xFF93C5FD),
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Medium,
                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp)
                        )
                    }
                }

                // 3. WINDOWS PC CONNECTION CARD
                Surface(
                    color = bgCard,
                    shape = RoundedCornerShape(16.dp),
                    border = BorderStroke(1.dp, borderSubtle),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Text(
                            "Windows PC Connection",
                            color = Color.White,
                            fontWeight = FontWeight.Bold,
                            fontSize = 15.sp
                        )

                        OutlinedTextField(
                            value = if (useUsb.value) "127.0.0.1" else hostIp.value,
                            onValueChange = { if (!useUsb.value) hostIp.value = it },
                            enabled = !useUsb.value,
                            label = { Text("PC LAN IP Address") },
                            trailingIcon = {
                                if (isConnected.value) {
                                    Text("● Connected", color = accentGreen, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(end = 10.dp))
                                }
                            },
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedTextColor = Color.White,
                                unfocusedTextColor = Color.White,
                                disabledTextColor = Color(0xFF93C5FD),
                                focusedBorderColor = accentBlue,
                                unfocusedBorderColor = borderSubtle,
                                focusedLabelColor = Color(0xFF93C5FD),
                                unfocusedLabelColor = textMuted
                            ),
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier.fillMaxWidth(),
                            singleLine = true
                        )

                        Row(
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Button(
                                onClick = { launchQrScanner() },
                                colors = ButtonDefaults.buttonColors(containerColor = accentBlue),
                                shape = RoundedCornerShape(12.dp),
                                modifier = Modifier
                                    .weight(1f)
                                    .height(48.dp)
                            ) {
                                Text("Scan QR Code", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                            }

                            OutlinedButton(
                                onClick = { useUsb.value = !useUsb.value },
                                shape = RoundedCornerShape(12.dp),
                                border = BorderStroke(1.dp, if (useUsb.value) accentYellow else borderSubtle),
                                colors = ButtonDefaults.outlinedButtonColors(
                                    containerColor = if (useUsb.value) Color(0x33FACC15) else bgTile
                                ),
                                modifier = Modifier
                                    .weight(1f)
                                    .height(48.dp)
                            ) {
                                Text(
                                    if (useUsb.value) "USB Mode: ON" else "USB Mode",
                                    color = if (useUsb.value) accentYellow else Color.White,
                                    fontWeight = FontWeight.SemiBold,
                                    fontSize = 14.sp
                                )
                            }
                        }
                    }
                }

                // 4. STREAM CONTROLS CARD
                Surface(
                    color = bgCard,
                    shape = RoundedCornerShape(16.dp),
                    border = BorderStroke(1.dp, borderSubtle),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Text(
                            "Stream Controls",
                            color = Color.White,
                            fontWeight = FontWeight.Bold,
                            fontSize = 15.sp
                        )

                        // Full-width Primary Start / Stop Button
                        Button(
                            onClick = { toggleStreaming() },
                            colors = ButtonDefaults.buttonColors(
                                containerColor = if (isStreaming.value) accentRed else accentBlue
                            ),
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(50.dp)
                        ) {
                            Text(
                                text = if (isStreaming.value) "■  STOP STREAM" else "▶  START STREAM",
                                color = Color.White,
                                fontWeight = FontWeight.ExtraBold,
                                fontSize = 15.sp
                            )
                        }

                        // 2x2 Action Tile Grid
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            ControlTile(
                                title = "Flip Lens",
                                subtitle = currentLensLabel(cfg.lensId),
                                modifier = Modifier.weight(1f),
                                onClick = {
                                    val lenses = availableLenses.value
                                    val nextLens = if (lenses.size > 1) {
                                        val idx = lenses.indexOfFirst { it.id == cfg.lensId }
                                        lenses[(idx + 1) % lenses.size].id
                                    } else {
                                        if (cfg.lensId == "0") "1" else "0"
                                    }
                                    applyManualConfig(cfg.copy(lensId = nextLens))
                                }
                            )
                            ControlTile(
                                title = "OLED Blackout",
                                subtitle = "Battery Saver",
                                modifier = Modifier.weight(1f),
                                onClick = { blackoutMode.value = true }
                            )
                        }

                        Row(
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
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
                            ControlTile(
                                title = "Flash / Torch",
                                subtitle = if (cfg.torch) "Torch: ON" else "Torch: OFF",
                                modifier = Modifier.weight(1f),
                                onClick = { applyManualConfig(cfg.copy(torch = !cfg.torch)) }
                            )
                        }
                    }
                }
            }

            // 5. DYNAMIC VIDEO QUALITY MODAL BOTTOM SHEET (Lists ALL resolutions & FPS supported by this phone!)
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
                            .padding(bottom = 24.dp),
                        verticalArrangement = Arrangement.spacedBy(12.dp)
                    ) {
                        Text(
                            text = "Video Quality (${currentLensLabel(cfg.lensId)})",
                            color = Color.White,
                            fontWeight = FontWeight.Bold,
                            fontSize = 18.sp
                        )
                        Text(
                            text = "All ${supportedResolutions.value.size} hardware resolutions detected on this phone:",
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

                        // Bitrate Selector Row
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text("Bitrate:", color = accentYellow, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                            BitratePreset.entries.forEach { preset ->
                                FilterChip(
                                    selected = (cfg.bitrateKbps == preset.kbps),
                                    onClick = { applyManualConfig(cfg.copy(bitrateKbps = preset.kbps)) },
                                    label = { Text(preset.label, fontSize = 11.sp) }
                                )
                            }
                        }

                        HorizontalDivider(color = borderSubtle)

                        // Scrollable List of ALL Hardware Resolutions on this Phone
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
                                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp)
                                    ) {
                                        Column {
                                            Text(
                                                text = res.label,
                                                color = Color.White,
                                                fontWeight = FontWeight.Bold,
                                                fontSize = 14.sp
                                            )
                                            Text(
                                                text = res.tag,
                                                color = textMuted,
                                                fontSize = 12.sp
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
        onClick: () -> Unit
    ) {
        Surface(
            color = bgTile,
            shape = RoundedCornerShape(12.dp),
            border = BorderStroke(1.dp, if (highlight) accentYellow else borderSubtle),
            modifier = modifier
                .height(66.dp)
                .clickable(onClick = onClick)
        ) {
            Column(
                verticalArrangement = Arrangement.Center,
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp)
            ) {
                Text(
                    text = title,
                    color = if (highlight) accentYellow else Color.White,
                    fontWeight = FontWeight.Bold,
                    fontSize = 13.sp,
                    maxLines = 1
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    text = subtitle,
                    color = textMuted,
                    fontSize = 11.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
        }
    }

    private fun startStreaming(targetHost: String, token: String = pairingToken) {
        val cfg = activeConfigState.value
        transport.syncLocalConfig(cfg)
        ContextCompat.startForegroundService(this, Intent(this, StreamingForegroundService::class.java))
        transport.connect(targetHost, token)
        encoderEngine.start(cfg)
        isStreaming.value = true
    }

    private fun stopStreaming() {
        encoderEngine.stop()
        transport.disconnect()
        stopService(Intent(this, StreamingForegroundService::class.java))
        isStreaming.value = false
    }

    private fun toggleStreaming() {
        if (!isStreaming.value) {
            val target = if (useUsb.value) "127.0.0.1" else hostIp.value.trim()
            startStreaming(target)
        } else {
            stopStreaming()
        }
    }

    override fun onDestroy() {
        stopStreaming()
        super.onDestroy()
    }
}
