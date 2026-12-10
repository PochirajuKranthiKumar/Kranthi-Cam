package com.kranthicam.android.camera

import android.annotation.SuppressLint
import android.content.Context
import android.hardware.camera2.*
import android.hardware.camera2.params.OutputConfiguration
import android.hardware.camera2.params.RggbChannelVector
import android.hardware.camera2.params.SessionConfiguration
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.util.Range
import android.view.Surface
import com.kranthicam.android.protocol.CameraControlConfig
import com.kranthicam.android.protocol.ProtocolConstants
import kotlin.math.abs
import kotlin.math.ln
import kotlin.math.pow

class Camera2EncoderEngine(
    private val context: Context,
    private val onEncodedNal: (payload: ByteArray, flags: Int, ptsUs: Long) -> Unit,
    private val onEngineError: (message: String) -> Unit = {}
) {
    private val cameraManager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
    private var bgThread: HandlerThread? = null
    private var bgHandler: Handler? = null
    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var encoder: MediaCodec? = null
    private var encoderSurface: Surface? = null
    private var previewSurface: Surface? = null
    private var currentConfig = CameraControlConfig()
    private var maxFocusDiopters: Float = 10.0f
    private var availableFpsRanges: Array<Range<Int>> = emptyArray()
    @Volatile private var running = false

    fun setPreviewSurface(surface: Surface?) {
        previewSurface = surface
        if (running && cameraDevice != null && encoderSurface != null) {
            try {
                createCapturePipeline(cameraDevice!!)
            } catch (_: Exception) {}
        }
    }

    /**
     * Computes maximum unrestricted Wi-Fi bitrate based on chosen resolution & FPS
     * unless the user explicitly selected a lower cap.
     */
    fun resolveEffectiveBitrateKbps(cfg: CameraControlConfig): Int {
        val pixels = cfg.width.toLong() * cfg.height.toLong()
        val autoMaxKbps = when {
            pixels >= 3840L * 2160L -> if (cfg.fps >= 60) 28000 else 24000
            pixels >= 2560L * 1440L -> if (cfg.fps >= 60) 24000 else 20000
            pixels >= 1920L * 1080L -> if (cfg.fps >= 60) 22000 else 18000
            pixels >= 1280L * 720L  -> if (cfg.fps >= 60) 14000 else 10000
            else -> 6000
        }
        return if (cfg.bitrateKbps >= 20000) autoMaxKbps else cfg.bitrateKbps
    }

    @SuppressLint("MissingPermission")
    fun start(config: CameraControlConfig) {
        stop()
        currentConfig = config
        running = true
        bgThread = HandlerThread("KranthiCam2Bg").apply { start() }
        bgHandler = Handler(bgThread!!.looper)

        try {
            val chars = cameraManager.getCameraCharacteristics(config.lensId)
        val rot = ((config.rotationDeg % 360) + 360) % 360
        val outW = if (rot == 90 || rot == 270) config.height else config.width
        val outH = if (rot == 90 || rot == 270) config.width else config.height
            maxFocusDiopters = chars.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE) ?: 10.0f
            availableFpsRanges = chars.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES) ?: emptyArray()
            configureEncoder(config)

            cameraManager.openCamera(config.lensId, object : CameraDevice.StateCallback() {
                override fun onOpened(device: CameraDevice) {
                    cameraDevice = device
                    createCapturePipeline(device)
                }
                override fun onDisconnected(device: CameraDevice) { stop() }
                override fun onError(device: CameraDevice, error: Int) {
                    onEngineError("Camera error ($error) at ${config.width}x${config.height}@${config.fps}")
                    stop()
                }
            }, bgHandler)
        } catch (e: Exception) {
            onEngineError("Unsupported mode (${config.width}x${config.height}@${config.fps}): ${e.message}")
            stop()
        }
    }

    private fun buildMediaFormat(cfg: CameraControlConfig, forceBaseline: Boolean): MediaFormat {
        val effectiveKbps = resolveEffectiveBitrateKbps(cfg)
        val rot = ((cfg.rotationDeg % 360) + 360) % 360
        val outW = if (rot == 90 || rot == 270) cfg.height else cfg.width
        val outH = if (rot == 90 || rot == 270) cfg.width else cfg.height
        return MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, cfg.width, cfg.height).apply {
            setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
            setInteger(MediaFormat.KEY_BIT_RATE, effectiveKbps * 1000)
            setInteger(MediaFormat.KEY_FRAME_RATE, cfg.fps)
            setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
            setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0)
            if (forceBaseline) {
                setInteger(MediaFormat.KEY_PROFILE, MediaCodecInfo.CodecProfileLevel.AVCProfileBaseline)
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
            }
        }
    }

    private fun configureEncoder(cfg: CameraControlConfig) {
        val tryBaseline = (cfg.width <= 1920 && cfg.fps <= 30)
        val codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
        try {
            codec.configure(buildMediaFormat(cfg, forceBaseline = tryBaseline), null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
        } catch (_: Exception) {
            codec.reset()
            codec.configure(buildMediaFormat(cfg, forceBaseline = false), null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
        }
        encoder = codec.apply {
            encoderSurface = createInputSurface()
            start()
        }
        Thread({ drainEncoderLoop() }, "KranthiEncoderDrain").start()
    }

    private fun createCapturePipeline(device: CameraDevice) {
        val targets = mutableListOf<Surface>()
        encoderSurface?.let { targets.add(it) }
        previewSurface?.takeIf { it.isValid }?.let { targets.add(it) }
        val configs = targets.map { OutputConfiguration(it) }
        val sessionCfg = SessionConfiguration(
            SessionConfiguration.SESSION_REGULAR,
            configs,
            { cmd -> bgHandler?.post(cmd) },
            object : CameraCaptureSession.StateCallback() {
                override fun onConfigured(session: CameraCaptureSession) {
                    captureSession = session
                    applyRepeatingRequest()
                }
                override fun onConfigureFailed(session: CameraCaptureSession) {
                    onEngineError("Camera rejected ${currentConfig.width}x${currentConfig.height}@${currentConfig.fps}fps. Try a lower resolution or 30 FPS.")
                }
            }
        )
        device.createCaptureSession(sessionCfg)
    }

    fun updateLiveControls(newConfig: CameraControlConfig) {
        val needsRestart = (newConfig.lensId != currentConfig.lensId) ||
            (newConfig.rotationDeg != currentConfig.rotationDeg) ||
            (newConfig.width != currentConfig.width) ||
            (newConfig.height != currentConfig.height) ||
            (newConfig.fps != currentConfig.fps)

        if (needsRestart && running) {
            start(newConfig)
            return
        }

        val bitrateChanged = newConfig.bitrateKbps != currentConfig.bitrateKbps
        currentConfig = newConfig

        if (bitrateChanged && running) {
            updateBitrateDynamically(resolveEffectiveBitrateKbps(newConfig))
        }
        applyRepeatingRequest()
    }

    fun updateBitrateDynamically(bitrateKbps: Int) {
        try {
            val params = Bundle().apply {
                putInt(MediaCodec.PARAMETER_KEY_VIDEO_BITRATE, bitrateKbps * 1000)
                putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0)
            }
            encoder?.setParameters(params)
        } catch (_: Exception) {}
    }

    fun requestKeyFrame() {
        try {
            encoder?.setParameters(Bundle().apply { putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0) })
        } catch (_: Exception) {}
    }

    private fun pickBestFpsRange(targetFps: Int): Range<Int> {
        if (availableFpsRanges.isEmpty()) return Range(targetFps, targetFps)
        availableFpsRanges.firstOrNull { it.lower == targetFps && it.upper == targetFps }?.let { return it }
        availableFpsRanges.filter { it.upper == targetFps }.maxByOrNull { it.lower }?.let { return it }
        return availableFpsRanges.minByOrNull { abs(it.upper - targetFps) } ?: Range(targetFps, targetFps)
    }

    private fun applyRepeatingRequest() {
        val device = cameraDevice ?: return
        val session = captureSession ?: return
        val encSurf = encoderSurface ?: return
        val fpsRange = pickBestFpsRange(currentConfig.fps)

        val req = device.createCaptureRequest(CameraDevice.TEMPLATE_RECORD).apply {
            addTarget(encSurf)
            previewSurface?.takeIf { it.isValid }?.let { addTarget(it) }
            set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, fpsRange)

            if (currentConfig.aeMode == "manual") {
                set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_OFF)
                set(CaptureRequest.SENSOR_SENSITIVITY, currentConfig.iso)
                set(CaptureRequest.SENSOR_EXPOSURE_TIME, currentConfig.shutterNs)
            } else {
                set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON)
            }

            if (currentConfig.focusMode == "manual") {
                set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_OFF)
                set(CaptureRequest.LENS_FOCUS_DISTANCE, currentConfig.focusDistance * maxFocusDiopters)
            } else {
                set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO)
            }

            if (currentConfig.wbMode == "manual") {
                set(CaptureRequest.CONTROL_AWB_MODE, CaptureRequest.CONTROL_AWB_MODE_OFF)
                set(CaptureRequest.COLOR_CORRECTION_MODE, CaptureRequest.COLOR_CORRECTION_MODE_TRANSFORM_MATRIX)
                set(CaptureRequest.COLOR_CORRECTION_GAINS, kelvinToRggb(currentConfig.wbKelvin))
            } else {
                set(CaptureRequest.CONTROL_AWB_MODE, CaptureRequest.CONTROL_AWB_MODE_AUTO)
            }

            set(CaptureRequest.FLASH_MODE, if (currentConfig.torch) CaptureRequest.FLASH_MODE_TORCH else CaptureRequest.FLASH_MODE_OFF)
            val jpegRot = ((currentConfig.rotationDeg % 360) + 360) % 360
            try { set(CaptureRequest.JPEG_ORIENTATION, jpegRot) } catch (_: Exception) {}
        }
        try {
            session.setRepeatingRequest(req.build(), null, bgHandler)
        } catch (_: Exception) {}
    }

    private fun kelvinToRggb(kelvin: Int): RggbChannelVector {
        val k = kelvin.coerceIn(2000, 10000) / 100f
        val r = if (k <= 66f) 1.0f else (1.29 * (k - 60f).toDouble().pow(-0.133)).toFloat().coerceIn(0.6f, 2.2f)
        val b = if (k >= 66f) 1.0f else (0.54f * ln((k - 10f).coerceAtLeast(1f)) - 1.19f).coerceIn(0.6f, 2.2f)
        return RggbChannelVector(r * 1.4f, 1.0f, 1.0f, b * 1.4f)
    }

    private fun drainEncoderLoop() {
        val info = MediaCodec.BufferInfo()
        while (running) {
            val enc = encoder ?: break
            val idx = try { enc.dequeueOutputBuffer(info, 10_000) } catch (_: Exception) { break }
            if (idx >= 0) {
                val outBuf = enc.getOutputBuffer(idx)
                if (outBuf != null && info.size > 0) {
                    val bytes = ByteArray(info.size)
                    outBuf.position(info.offset)
                    outBuf.get(bytes)
                    var flags = 0
                    if ((info.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0) flags = flags or ProtocolConstants.FLAG_KEYFRAME
                    if ((info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) flags = flags or ProtocolConstants.FLAG_CONFIG
                    onEncodedNal(bytes, flags, info.presentationTimeUs)
                }
                enc.releaseOutputBuffer(idx, false)
            }
        }
    }

    fun stop() {
        running = false
        try { captureSession?.close() } catch (_: Exception) {}
        try { cameraDevice?.close() } catch (_: Exception) {}
        try { encoder?.stop(); encoder?.release() } catch (_: Exception) {}
        try { encoderSurface?.release() } catch (_: Exception) {}
        captureSession = null
        cameraDevice = null
        encoder = null
        encoderSurface = null
        bgThread?.quitSafely()
        bgThread = null
        bgHandler = null
    }
}
