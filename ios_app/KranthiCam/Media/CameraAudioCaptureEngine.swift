import AVFoundation
import CoreMedia
import Foundation
import UIKit

final class CameraAudioCaptureEngine: NSObject, ObservableObject, AVCaptureVideoDataOutputSampleBufferDelegate, AVCaptureAudioDataOutputSampleBufferDelegate {
    let session = AVCaptureSession()
    private let sessionQueue = DispatchQueue(label: "com.kranthicam.ios.capture", qos: .userInitiated)
    private let videoOutput = AVCaptureVideoDataOutput()
    private let audioOutput = AVCaptureAudioDataOutput()
    private let encoder = HardwareH264Encoder()

    private var videoInput: AVCaptureDeviceInput?
    private var audioInput: AVCaptureDeviceInput?
    private var audioConverter: AVAudioConverter?
    private let targetAudioFormat: AVAudioFormat? = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 48000, channels: 1, interleaved: true)

    @Published var availableLenses: [CameraLensOption] = []
    @Published var availableMics: [AudioInputOption] = []
    @Published var selectedMobileMicId: String = "default"
    @Published var currentConfig = StudioControlState()
    @Published var isRunning = false
    @Published var lastError: String?

    var onEncodedH264: ((_ payload: Data, _ flags: UInt16, _ ptsUs: UInt64) -> Void)?
    var onEncodedPCM16: ((_ pcmData: Data, _ ptsUs: UInt64) -> Void)?

    let supportedQualities: [VideoQualityOption] = [
        VideoQualityOption(label: "4K UHD", width: 3840, height: 2160),
        VideoQualityOption(label: "1080p Full HD", width: 1920, height: 1080),
        VideoQualityOption(label: "720p HD", width: 1280, height: 720),
        VideoQualityOption(label: "480p SD", width: 854, height: 480)
    ]

    override init() {
        super.init()
        encoder.onEncodedPacket = { [weak self] payload, flags, ptsUs in
            self?.onEncodedH264?(payload, flags, ptsUs)
        }
        discoverLenses()
        availableMics = [AudioInputOption(id: "default", name: "iPhone Built-in Microphone")]
    }

    func discoverLenses() {
        let types: [AVCaptureDevice.DeviceType] = [
            .builtInWideAngleCamera,
            .builtInUltraWideCamera,
            .builtInTelephotoCamera
        ]
        let discovery = AVCaptureDevice.DiscoverySession(deviceTypes: types, mediaType: .video, position: .unspecified)
        var list: [CameraLensOption] = []
        for dev in discovery.devices {
            let pos = dev.position == .front ? "front" : "back"
            list.append(CameraLensOption(id: dev.uniqueID, name: dev.localizedName, position: pos))
        }
        if list.isEmpty {
            list.append(CameraLensOption(id: "default_back", name: "Rear Camera", position: "back"))
        }
        DispatchQueue.main.async {
            self.availableLenses = list
            if !list.contains(where: { $0.id == self.currentConfig.lensId }), let first = list.first {
                self.currentConfig.lensId = first.id
            }
        }
    }


    func discoverAudioInputs() {
        guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
            DispatchQueue.main.async {
                if self.availableMics.isEmpty {
                    self.availableMics = [AudioInputOption(id: "default", name: "iPhone Built-in Microphone")]
                }
            }
            return
        }
        let audioSession = AVAudioSession.sharedInstance()
        do {
            try audioSession.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetooth])
            try audioSession.setActive(true)
        } catch {
            // Non-fatal on older iOS devices
        }
        var list: [AudioInputOption] = []
        if let inputs = audioSession.availableInputs {
            for port in inputs {
                list.append(AudioInputOption(id: port.uid, name: port.portName))
            }
        }
        if list.isEmpty {
            list.append(AudioInputOption(id: "default", name: "iPhone Built-in Microphone"))
        }
        DispatchQueue.main.async {
            self.availableMics = list
            if !list.contains(where: { $0.id == self.selectedMobileMicId }), let first = list.first {
                self.selectedMobileMicId = first.id
            }
        }
    }

    func selectMobileMic(uid: String) {
        let session = AVAudioSession.sharedInstance()
        if let port = session.availableInputs?.first(where: { $0.uid == uid }) {
            try? session.setPreferredInput(port)
        }
        DispatchQueue.main.async {
            self.selectedMobileMicId = uid
        }
    }

    func requestPermissionsAndStart() {
        AVCaptureDevice.requestAccess(for: .video) { [weak self] camGranted in
            guard let self else { return }
            if !camGranted {
                DispatchQueue.main.async { self.lastError = "Camera permission denied in Settings." }
                return
            }
            AVCaptureDevice.requestAccess(for: .audio) { [weak self] micGranted in
                guard let self else { return }
                if micGranted {
                    self.discoverAudioInputs()
                }
                self.startSession()
            }
        }
    }

    func startSession() {
        sessionQueue.async { [weak self] in
            guard let self else { return }
            self.configureSessionLocked(config: self.currentConfig)
            if !self.session.isRunning {
                self.session.startRunning()
                DispatchQueue.main.async { self.isRunning = true }
            }
        }
    }

    func stopSession() {
        sessionQueue.async { [weak self] in
            guard let self else { return }
            if self.session.isRunning {
                self.session.stopRunning()
            }
            self.encoder.stop()
            DispatchQueue.main.async { self.isRunning = false }
        }
    }

    func requestKeyframe() {
        encoder.requestKeyframe()
    }

    func applyConfig(_ newConfig: StudioControlState) {
        let oldConfig = currentConfig
        DispatchQueue.main.async {
            self.currentConfig = newConfig
        }
        sessionQueue.async { [weak self] in
            guard let self else { return }
            let needsSessionReconfig =
                oldConfig.lensId != newConfig.lensId ||
                oldConfig.width != newConfig.width ||
                oldConfig.height != newConfig.height ||
                oldConfig.fps != newConfig.fps ||
                oldConfig.rotationDeg != newConfig.rotationDeg

            if needsSessionReconfig {
                self.configureSessionLocked(config: newConfig)
            } else {
                self.encoder.configure(width: newConfig.width, height: newConfig.height, fps: newConfig.fps, bitrateKbps: newConfig.bitrateKbps)
            }
            self.applyTorchLocked(enabled: newConfig.torch)
        }
    }

    private func resolveDevice(for lensId: String) -> AVCaptureDevice? {
        if let exact = AVCaptureDevice(uniqueID: lensId) {
            return exact
        }
        return AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back)
            ?? AVCaptureDevice.default(for: .video)
    }

    private func configureSessionLocked(config: StudioControlState) {
        session.beginConfiguration()
        defer { session.commitConfiguration() }

        let wants4K = config.width >= 3840 || config.height >= 2160
        if wants4K && session.canSetSessionPreset(.hd4K3840x2160) {
            session.sessionPreset = .hd4K3840x2160
        } else if (config.width >= 1920 || config.height >= 1080) && session.canSetSessionPreset(.hd1920x1080) {
            session.sessionPreset = .hd1920x1080
        } else if session.canSetSessionPreset(.hd1280x720) {
            session.sessionPreset = .hd1280x720
        } else {
            session.sessionPreset = .high
        }

        if let existingVideo = videoInput {
            session.removeInput(existingVideo)
            videoInput = nil
        }

        if let device = resolveDevice(for: config.lensId),
           let input = try? AVCaptureDeviceInput(device: device),
           session.canAddInput(input) {
            session.addInput(input)
            videoInput = input
            configureFrameRateLocked(device: device, fps: config.fps)
        }

        if audioInput == nil,
           AVCaptureDevice.authorizationStatus(for: .audio) == .authorized,
           let mic = AVCaptureDevice.default(for: .audio),
           let aInput = try? AVCaptureDeviceInput(device: mic),
           session.canAddInput(aInput) {
            session.addInput(aInput)
            audioInput = aInput
        }

        if !session.outputs.contains(videoOutput) {
            videoOutput.videoSettings = [
                kCVPixelBufferPixelFormatTypeKey as String: Int(kCVPixelFormatType_420YpCbCr8BiPlanarFullRange)
            ]
            videoOutput.alwaysDiscardsLateVideoFrames = true
            videoOutput.setSampleBufferDelegate(self, queue: sessionQueue)
            if session.canAddOutput(videoOutput) {
                session.addOutput(videoOutput)
            }
        }

        if !session.outputs.contains(audioOutput) {
            audioOutput.setSampleBufferDelegate(self, queue: sessionQueue)
            if session.canAddOutput(audioOutput) {
                session.addOutput(audioOutput)
            }
        }

        if let conn = videoOutput.connection(with: .video) {
            let angle: CGFloat
            switch ((config.rotationDeg % 360) + 360) % 360 {
            case 90: angle = 180
            case 180: angle = 270
            case 270: angle = 0
            default: angle = 90
            }
            if #available(iOS 17.0, *) {
                if conn.isVideoRotationAngleSupported(angle) {
                    conn.videoRotationAngle = angle
                }
            } else if conn.isVideoOrientationSupported {
                switch ((config.rotationDeg % 360) + 360) % 360 {
                case 90: conn.videoOrientation = .portraitUpsideDown
                case 180: conn.videoOrientation = .landscapeLeft
                case 270: conn.videoOrientation = .portrait
                default: conn.videoOrientation = .landscapeRight
                }
            }
            if conn.isVideoMirroringSupported {
                conn.isVideoMirrored = (videoInput?.device.position == .front)
            }
        }

        let outW = (config.rotationDeg % 180 == 90) ? config.height : config.width
        let outH = (config.rotationDeg % 180 == 90) ? config.width : config.height
        let effectiveBitrate: Int
        if max(outW, outH) >= 3840 {
            effectiveBitrate = max(config.bitrateKbps, 40000)
        } else if max(outW, outH) >= 1920 {
            effectiveBitrate = max(config.bitrateKbps, 22000)
        } else {
            effectiveBitrate = max(config.bitrateKbps, 10000)
        }
        encoder.configure(width: outW, height: outH, fps: config.fps, bitrateKbps: effectiveBitrate)
    }

    private func configureFrameRateLocked(device: AVCaptureDevice, fps: Int) {
        let targetFps = Double(fps)
        let supports = device.activeFormat.videoSupportedFrameRateRanges.contains {
            $0.minFrameRate <= targetFps && targetFps <= $0.maxFrameRate
        }
        guard supports else { return }
        do {
            try device.lockForConfiguration()
            let duration = CMTime(value: 1, timescale: CMTimeScale(fps))
            device.activeVideoMinFrameDuration = duration
            device.activeVideoMaxFrameDuration = duration
            device.unlockForConfiguration()
        } catch {}
    }

    private func applyTorchLocked(enabled: Bool) {
        guard let dev = videoInput?.device, dev.hasTorch else { return }
        do {
            try dev.lockForConfiguration()
            dev.torchMode = enabled ? .on : .off
            dev.unlockForConfiguration()
        } catch {}
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        if output === videoOutput {
            encoder.encode(sampleBuffer: sampleBuffer)
        } else if output === audioOutput {
            guard currentConfig.micEnabled else { return }
            convertAndEmitAudio(sampleBuffer: sampleBuffer)
        }
    }

    private func convertAndEmitAudio(sampleBuffer: CMSampleBuffer) {
        guard let fmtDesc = CMSampleBufferGetFormatDescription(sampleBuffer),
              let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(fmtDesc) else { return }
        guard let srcFormat = AVAudioFormat(streamDescription: asbd) else { return }

        guard let dstFormat = targetAudioFormat else { return }
        if audioConverter == nil || audioConverter?.inputFormat != srcFormat {
            audioConverter = AVAudioConverter(from: srcFormat, to: dstFormat)
        }
        guard let converter = audioConverter else { return }

        let numSamples = CMSampleBufferGetNumSamples(sampleBuffer)
        guard numSamples > 0, let inPCM = AVAudioPCMBuffer(pcmFormat: srcFormat, frameCapacity: AVAudioFrameCount(numSamples)) else { return }
        inPCM.frameLength = AVAudioFrameCount(numSamples)

        let statusCopy = CMSampleBufferCopyPCMDataIntoAudioBufferList(
            sampleBuffer,
            at: 0,
            frameCount: Int32(numSamples),
            into: inPCM.mutableAudioBufferList
        )
        guard statusCopy == noErr else { return }

        let ratio = dstFormat.sampleRate / srcFormat.sampleRate
        let outCap = AVAudioFrameCount(Double(numSamples) * ratio) + 64
        guard let outPCM = AVAudioPCMBuffer(pcmFormat: dstFormat, frameCapacity: outCap) else { return }

        var consumed = false
        var err: NSError?
        converter.convert(to: outPCM, error: &err) { _, outStatus in
            if consumed {
                outStatus.pointee = .noDataNow
                return nil
            }
            consumed = true
            outStatus.pointee = .haveData
            return inPCM
        }

        guard err == nil, outPCM.frameLength > 0, let ch0 = outPCM.int16ChannelData?[0] else { return }
        let byteCount = Int(outPCM.frameLength) * 2
        let pcmData = Data(bytes: ch0, count: byteCount)
        let pts = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
        let ptsUs: UInt64 = pts.isValid && pts.timescale > 0
            ? UInt64(max(0.0, CMTimeGetSeconds(pts) * 1_000_000.0))
            : UInt64(Date().timeIntervalSince1970 * 1_000_000.0)
        onEncodedPCM16?(pcmData, ptsUs)
    }
}
