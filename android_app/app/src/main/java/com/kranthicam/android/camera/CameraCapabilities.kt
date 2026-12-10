package com.kranthicam.android.camera

import android.content.Context
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.MediaCodec
import android.util.Size
import org.json.JSONArray
import org.json.JSONObject

data class LensInfo(
    val id: String,
    val name: String,
    val facing: String,
    val hasFlash: Boolean,
    val minIso: Int,
    val maxIso: Int
)

data class SupportedResolution(
    val width: Int,
    val height: Int,
    val label: String,
    val tag: String
)

object CameraCapabilityProbe {
    fun enumerateLenses(context: Context): List<LensInfo> {
        val manager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
        val result = mutableListOf<LensInfo>()
        for (id in manager.cameraIdList) {
            val chars = manager.getCameraCharacteristics(id)
            val facingInt = chars.get(CameraCharacteristics.LENS_FACING) ?: continue
            val facing = when (facingInt) {
                CameraCharacteristics.LENS_FACING_FRONT -> "front"
                CameraCharacteristics.LENS_FACING_BACK -> "back"
                else -> "external"
            }
            val fl = chars.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS)?.firstOrNull() ?: 0f
            val hasFlash = chars.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            val isoRange = chars.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE)
            val label = when {
                facing == "front" -> "Front ($id)"
                fl in 0.1f..2.6f -> "Ultra-Wide ($id)"
                fl > 7.5f -> "Telephoto ($id)"
                else -> "Rear Wide ($id)"
            }
            result.add(LensInfo(id, label, facing, hasFlash, isoRange?.lower ?: 50, isoRange?.upper ?: 3200))
        }
        return result
    }

    /**
     * Queries the mobile device's Camera2 StreamConfigurationMap for every video resolution
     * supported by MediaCodec on the given lensId (sorted highest to lowest).
     */
    fun enumerateSupportedResolutions(context: Context, lensId: String): List<SupportedResolution> {
        val fallback = listOf(
            SupportedResolution(1920, 1080, "1080p Full HD", "1920×1080"),
            SupportedResolution(1280, 720, "720p HD", "1280×720"),
            SupportedResolution(854, 480, "480p SD", "854×480")
        )
        return try {
            val manager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val targetId = if (manager.cameraIdList.contains(lensId)) lensId else manager.cameraIdList.firstOrNull() ?: return fallback
            val chars = manager.getCameraCharacteristics(targetId)
            val map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP) ?: return fallback
            val rawSizes: Array<Size> = map.getOutputSizes(MediaCodec::class.java) ?: return fallback

            val list = rawSizes
                .filter { it.width >= 320 && it.height >= 240 && it.width <= 4096 && it.height <= 2160 && (it.width % 2 == 0) && (it.height % 2 == 0) }
                .distinctBy { "${it.width}x${it.height}" }
                .sortedByDescending { it.width.toLong() * it.height.toLong() }
                .map { s ->
                    val friendly = when {
                        s.width >= 3840 && s.height >= 2160 -> "4K UHD"
                        s.width >= 2560 && s.height >= 1440 -> "1440p QHD"
                        s.width == 1920 && s.height == 1080 -> "1080p Full HD"
                        s.width == 1280 && s.height == 720 -> "720p HD"
                        s.height == 480 -> "480p SD"
                        s.height == 360 -> "360p"
                        else -> "${s.height}p"
                    }
                    SupportedResolution(
                        width = s.width,
                        height = s.height,
                        label = friendly,
                        tag = "${s.width}×${s.height}"
                    )
                }

            if (list.isNotEmpty()) list else fallback
        } catch (_: Exception) {
            fallback
        }
    }

    /**
     * Queries the actual FPS upper bounds supported by the given lensId.
     */
    fun enumerateSupportedFps(context: Context, lensId: String): List<Int> {
        val fallback = listOf(24, 30, 60)
        return try {
            val manager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val targetId = if (manager.cameraIdList.contains(lensId)) lensId else manager.cameraIdList.firstOrNull() ?: return fallback
            val chars = manager.getCameraCharacteristics(targetId)
            val ranges = chars.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES) ?: return fallback
            val fpsSet = ranges
                .map { it.upper }
                .filter { it in 15..120 }
                .distinct()
                .sorted()
            if (fpsSet.isNotEmpty()) fpsSet else fallback
        } catch (_: Exception) {
            fallback
        }
    }

    fun lensesToJson(lenses: List<LensInfo>): JSONArray {
        val arr = JSONArray()
        for (l in lenses) {
            arr.put(JSONObject().apply {
                put("id", l.id)
                put("name", l.name)
                put("facing", l.facing)
                put("has_flash", l.hasFlash)
            })
        }
        return arr
    }

    fun resolutionsToJson(resolutions: List<SupportedResolution>): JSONArray {
        val arr = JSONArray()
        for (r in resolutions) {
            arr.put(JSONObject().apply {
                put("width", r.width)
                put("height", r.height)
                put("label", "${r.label} (${r.tag})")
            })
        }
        return arr
    }
}
