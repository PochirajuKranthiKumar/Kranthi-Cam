package com.kranthicam.android.camera

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.MediaRecorder
import java.util.concurrent.atomic.AtomicBoolean

class MicrophoneAudioStreamer(
    private val context: Context,
    private val onPcmFrame: (pcmBytes: ByteArray, ptsUs: Long) -> Unit
) {
    private val recording = AtomicBoolean(false)
    private var audioRecord: AudioRecord? = null
    private var captureThread: Thread? = null
    private var selectedMicId: Int = 0

    @SuppressLint("MissingPermission")
    fun start(micId: Int) {
        stop()
        selectedMicId = micId
        val sampleRate = 48000
        val channelConfig = AudioFormat.CHANNEL_IN_MONO
        val encoding = AudioFormat.ENCODING_PCM_16BIT
        val minBuf = AudioRecord.getMinBufferSize(sampleRate, channelConfig, encoding)
        val bufSize = maxOf(minBuf * 2, 3840) // ~40ms of 48kHz mono PCM16

        try {
            val rec = AudioRecord(
                MediaRecorder.AudioSource.VOICE_COMMUNICATION,
                sampleRate,
                channelConfig,
                encoding,
                bufSize
            )
            if (rec.state != AudioRecord.STATE_INITIALIZED) {
                rec.release()
                return
            }

            if (micId > 0) {
                val am = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
                val targetDev = am.getDevices(AudioManager.GET_DEVICES_INPUTS).firstOrNull { it.id == micId }
                if (targetDev != null) {
                    rec.preferredDevice = targetDev
                }
            }

            rec.startRecording()
            audioRecord = rec
            recording.set(true)

            captureThread = Thread({
                val chunk = ByteArray(1920) // 20ms @ 48kHz mono 16-bit
                val startNs = System.nanoTime()
                while (recording.get()) {
                    val activeRec = audioRecord ?: break
                    val read = try {
                        activeRec.read(chunk, 0, chunk.size)
                    } catch (_: Exception) {
                        break
                    }
                    if (read > 0) {
                        val ptsUs = (System.nanoTime() - startNs) / 1000L
                        val out = if (read == chunk.size) chunk else chunk.copyOf(read)
                        onPcmFrame(out, ptsUs)
                    }
                }
            }, "KranthiMicStreamer").apply { start() }
        } catch (_: Exception) {
            stop()
        }
    }

    fun updateMic(micId: Int, enabled: Boolean) {
        if (!enabled) {
            stop()
            return
        }
        if (!recording.get() || micId != selectedMicId) {
            start(micId)
        }
    }

    fun stop() {
        recording.set(false)
        try { audioRecord?.stop() } catch (_: Exception) {}
        try { audioRecord?.release() } catch (_: Exception) {}
        audioRecord = null
        captureThread?.interrupt()
        captureThread = null
    }
}
