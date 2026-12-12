import AVFoundation
import CoreMedia
import Foundation
import VideoToolbox

final class HardwareH264Encoder {
    private var session: VTCompressionSession?
    private var width: Int32 = 1920
    private var height: Int32 = 1080
    private var fps: Int32 = 30
    private var bitrateKbps: Int = 16000
    private var forceKeyframeNext = true
    private var lastSentConfigData: Data?
    private let encodeQueue = DispatchQueue(label: "com.kranthicam.ios.h264", qos: .userInteractive)

    var onEncodedPacket: ((_ payload: Data, _ flags: UInt16, _ ptsUs: UInt64) -> Void)?

    func configure(width: Int, height: Int, fps: Int, bitrateKbps: Int) {
        encodeQueue.async { [weak self] in
            guard let self else { return }
            let w = Int32(width)
            let h = Int32(height)
            let f = Int32(max(15, fps))
            if self.session != nil && self.width == w && self.height == h && self.fps == f {
                self.bitrateKbps = bitrateKbps
                if let s = self.session {
                    VTSessionSetProperty(s, key: kVTCompressionPropertyKey_AverageBitRate, value: NSNumber(value: bitrateKbps * 1000))
                }
                return
            }
            self.teardownLocked()
            self.width = w
            self.height = h
            self.fps = f
            self.bitrateKbps = bitrateKbps
            self.lastSentConfigData = nil
            self.forceKeyframeNext = true
            self.createSessionLocked()
        }
    }

    func requestKeyframe() {
        encodeQueue.async { [weak self] in
            self?.forceKeyframeNext = true
            self?.lastSentConfigData = nil
        }
    }

    func encode(sampleBuffer: CMSampleBuffer) {
        guard let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let pts = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
        let dur = CMSampleBufferGetDuration(sampleBuffer)

        encodeQueue.async { [weak self] in
            guard let self else { return }
            if self.session == nil {
                self.createSessionLocked()
            }
            guard let session = self.session else { return }

            var frameProps: [String: Any]? = nil
            if self.forceKeyframeNext {
                frameProps = [kVTEncodeFrameOptionKey_ForceKeyFrame as String: true]
                self.forceKeyframeNext = false
            }

            let refcon = Unmanaged.passUnretained(self).toOpaque()
            VTCompressionSessionEncodeFrame(
                session,
                imageBuffer: pixelBuffer,
                presentationTimeStamp: pts,
                duration: dur,
                frameProperties: frameProps as CFDictionary?,
                sourceFrameRefcon: refcon,
                infoFlagsOut: nil
            )
        }
    }

    func stop() {
        encodeQueue.async { [weak self] in
            self?.teardownLocked()
        }
    }

    private func createSessionLocked() {
        var newSession: VTCompressionSession?
        let status = VTCompressionSessionCreate(
            allocator: kCFAllocatorDefault,
            width: width,
            height: height,
            codecType: kCMVideoCodecType_H264,
            encoderSpecification: nil,
            imageBufferAttributes: nil,
            compressedDataAllocator: nil,
            outputCallback: HardwareH264Encoder.compressionCallback,
            refcon: Unmanaged.passUnretained(self).toOpaque(),
            compressionSessionOut: &newSession
        )
        guard status == noErr, let s = newSession else { return }

        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_RealTime, value: kCFBooleanTrue)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_ProfileLevel, value: kVTProfileLevel_H264_High_AutoLevel)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_AllowFrameReordering, value: kCFBooleanFalse)
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_ExpectedFrameRate, value: NSNumber(value: fps))
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_MaxKeyFrameInterval, value: NSNumber(value: fps * 2))
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_MaxKeyFrameIntervalDuration, value: NSNumber(value: 2.0))
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_AverageBitRate, value: NSNumber(value: bitrateKbps * 1000))

        let byteLimit = (bitrateKbps * 1000 / 8) * 2
        let limits: [NSNumber] = [NSNumber(value: byteLimit), NSNumber(value: 1)]
        VTSessionSetProperty(s, key: kVTCompressionPropertyKey_DataRateLimits, value: limits as CFArray)

        VTCompressionSessionPrepareToEncodeFrames(s)
        self.session = s
    }

    private func teardownLocked() {
        if let s = session {
            VTCompressionSessionInvalidate(s)
            session = nil
        }
        lastSentConfigData = nil
    }

    private static let compressionCallback: VTCompressionOutputCallback = { refcon, _, status, _, sampleBuffer in
        guard status == noErr, let refcon, let sampleBuffer else { return }
        let encoder = Unmanaged<HardwareH264Encoder>.fromOpaque(refcon).takeUnretainedValue()
        encoder.handleCompressedSample(sampleBuffer)
    }

    private func handleCompressedSample(_ sampleBuffer: CMSampleBuffer) {
        let pts = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
        let ptsUs: UInt64 = pts.isValid && pts.timescale > 0
            ? UInt64(max(0.0, CMTimeGetSeconds(pts) * 1_000_000.0))
            : UInt64(Date().timeIntervalSince1970 * 1_000_000.0)

        var isKeyframe = false
        if let attachments = CMSampleBufferGetSampleAttachmentsArray(sampleBuffer, createIfNecessary: false) as? [[CFString: Any]],
           let first = attachments.first {
            let notSync = (first[kCMSampleAttachmentKey_NotSync] as? Bool) ?? false
            isKeyframe = !notSync
        }

        let startCode = Data([0x00, 0x00, 0x00, 0x01])

        // Extract SPS & PPS on keyframes and send Annex-B config packet so PyAV decoder initializes immediately
        if isKeyframe, let fmtDesc = CMSampleBufferGetFormatDescription(sampleBuffer) {
            var spsPtr: UnsafePointer<UInt8>?
            var spsSize: Int = 0
            var ppsPtr: UnsafePointer<UInt8>?
            var ppsSize: Int = 0

            let spsOk = CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
                fmtDesc, parameterSetIndex: 0,
                parameterSetPointerOut: &spsPtr, parameterSetSizeOut: &spsSize,
                parameterSetCountOut: nil, nalUnitHeaderLengthOut: nil
            )
            let ppsOk = CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
                fmtDesc, parameterSetIndex: 1,
                parameterSetPointerOut: &ppsPtr, parameterSetSizeOut: &ppsSize,
                parameterSetCountOut: nil, nalUnitHeaderLengthOut: nil
            )

            if spsOk == noErr, ppsOk == noErr, let spsPtr, let ppsPtr {
                var configAnnexB = Data(capacity: 8 + spsSize + ppsSize)
                configAnnexB.append(startCode)
                configAnnexB.append(spsPtr, count: spsSize)
                configAnnexB.append(startCode)
                configAnnexB.append(ppsPtr, count: ppsSize)

                if configAnnexB != lastSentConfigData {
                    lastSentConfigData = configAnnexB
                    onEncodedPacket?(configAnnexB, KranthiProtocol.flagConfig, ptsUs)
                }
            }
        }

        // Convert AVCC length-prefixed NALUs in CMBlockBuffer -> Annex-B (00 00 00 01)
        guard let blockBuf = CMSampleBufferGetDataBuffer(sampleBuffer) else { return }
        var totalLen: Int = 0
        var dataPtr: UnsafeMutablePointer<Int8>?
        guard CMBlockBufferGetDataPointer(blockBuf, atOffset: 0, lengthAtOffsetOut: nil, totalLengthOut: &totalLen, dataPointerOut: &dataPtr) == noErr,
              let dataPtr, totalLen > 4 else { return }

        var annexB = Data(capacity: totalLen + 16)
        var offset = 0
        while offset + 4 <= totalLen {
            var bigLen: UInt32 = 0
            memcpy(&bigLen, dataPtr.advanced(by: offset), 4)
            let nalLen = Int(UInt32(bigEndian: bigLen))
            offset += 4
            guard nalLen > 0, offset + nalLen <= totalLen else { break }
            annexB.append(startCode)
            let rawPtr = UnsafeRawPointer(dataPtr.advanced(by: offset)).assumingMemoryBound(to: UInt8.self)
            annexB.append(rawPtr, count: nalLen)
            offset += nalLen
        }

        if !annexB.isEmpty {
            let flags: UInt16 = isKeyframe ? KranthiProtocol.flagKeyframe : 0
            onEncodedPacket?(annexB, flags, ptsUs)
        }
    }
}
