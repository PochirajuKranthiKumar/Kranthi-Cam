import SwiftUI
import UIKit

struct ContentView: View {
    @StateObject private var capture = CameraAudioCaptureEngine()
    @StateObject private var transport = KranthiTransportClient()

    @State private var showQRScanner = false
    @State private var showManualIpAlert = false
    @State private var manualIpText = ""
    @State private var showQualitySheet = false
    @State private var showCameraSheet = false
    @State private var showMicSheet = false
    @State private var selectedWindowsMic: (id: Int, name: String)? = nil

    private let bgDeep = Color(red: 0.039, green: 0.067, blue: 0.141)
    private let bgCard = Color(red: 0.075, green: 0.114, blue: 0.212)
    private let bgTile = Color(red: 0.102, green: 0.153, blue: 0.275)
    private let borderSubtle = Color(red: 0.157, green: 0.227, blue: 0.388)
    private let accentYellow = Color(red: 0.980, green: 0.800, blue: 0.082)
    private let accentBlue = Color(red: 0.145, green: 0.388, blue: 0.922)
    private let accentGreen = Color(red: 0.133, green: 0.773, blue: 0.369)
    private let accentRed = Color(red: 0.863, green: 0.149, blue: 0.149)

    var body: some View {
        GeometryReader { geo in
            let isLandscape = geo.size.width > geo.size.height
            let isCompactHeight = geo.size.height < 720
            let hPad: CGFloat = geo.size.width >= 768 ? 24 : 12
            let vSpacing: CGFloat = isCompactHeight ? 6 : 10
            let previewHeight: CGFloat = isLandscape
                ? max(165, geo.size.height * 0.44)
                : min(max(210, geo.size.height * (isCompactHeight ? 0.33 : 0.40)), geo.size.height * 0.46)

            ZStack {
                bgDeep.ignoresSafeArea()

                ScrollView(.vertical, showsIndicators: false) {
                    VStack(spacing: vSpacing) {
                        // 1. Top Header Matching Android
                        HStack(spacing: 8) {
                            VStack(alignment: .leading, spacing: 2) {
                                HStack(spacing: 0) {
                                    Text("Kranthi-")
                                        .font(isCompactHeight ? .headline.weight(.heavy) : .title3.weight(.heavy))
                                        .foregroundColor(.white)
                                    Text("Cam")
                                        .font(isCompactHeight ? .headline.weight(.heavy) : .title3.weight(.heavy))
                                        .foregroundColor(accentYellow)
                                }
                                Text("Smartphone Webcam · Max Wi-Fi")
                                    .font(.caption2)
                                    .foregroundColor(.gray)
                                    .lineLimit(1)
                            }
                            .layoutPriority(1)

                            Spacer(minLength: 6)

                            HStack(spacing: 6) {
                                Circle()
                                    .fill(transport.isConnected ? accentGreen : accentYellow)
                                    .frame(width: 8, height: 8)
                                Text(transport.isConnected ? "Connected" : "Scan QR Code to Pair")
                                    .font(.caption.weight(.semibold))
                                    .foregroundColor(transport.isConnected ? accentGreen : .white)
                                    .lineLimit(1)
                                    .minimumScaleFactor(0.85)
                            }
                            .padding(.horizontal, 10)
                            .padding(.vertical, 6)
                            .background(transport.isConnected ? Color(red: 0.059, green: 0.180, blue: 0.133) : bgCard)
                            .clipShape(Capsule())
                            .overlay(Capsule().stroke(transport.isConnected ? accentGreen : borderSubtle, lineWidth: 1))
                        }

                        // 2. Live Preview Card with Blackout Mode Overlay
                        ZStack {
                            CameraPreviewView(session: capture.session)
                                .frame(maxWidth: .infinity, maxHeight: .infinity)
                                .clipShape(RoundedRectangle(cornerRadius: 14))
                                .overlay(RoundedRectangle(cornerRadius: 14).stroke(borderSubtle, lineWidth: 1))

                            if capture.currentConfig.blackout {
                                Color.black
                                    .clipShape(RoundedRectangle(cornerRadius: 14))
                                    .overlay(
                                        VStack(spacing: 6) {
                                            Text("RUN BACKGROUND ACTIVE")
                                                .font(.caption.bold())
                                                .foregroundColor(accentYellow)
                                            Text("Video stream stays live · Tap to wake")
                                                .font(.caption2)
                                                .foregroundColor(.gray)
                                        }
                                    )
                                    .onTapGesture {
                                        var cfg = capture.currentConfig
                                        cfg.blackout = false
                                        capture.applyConfig(cfg)
                                    }
                            }

                            VStack {
                                HStack {
                                    Button {
                                        showQualitySheet = true
                                    } label: {
                                        Text("\(capture.currentConfig.width)×\(capture.currentConfig.height) · \(capture.currentConfig.fps) FPS")
                                            .font(.caption.weight(.semibold))
                                            .foregroundColor(.white)
                                            .lineLimit(1)
                                            .minimumScaleFactor(0.85)
                                            .padding(.horizontal, 10)
                                            .padding(.vertical, 5)
                                            .background(Color.black.opacity(0.72))
                                            .clipShape(RoundedRectangle(cornerRadius: 8))
                                    }
                                    Spacer()
                                    Button {
                                        var cfg = capture.currentConfig
                                        cfg.torch.toggle()
                                        capture.applyConfig(cfg)
                                    } label: {
                                        Text(capture.currentConfig.torch ? "⚡ ON" : "⚡")
                                            .font(.caption.bold())
                                            .foregroundColor(capture.currentConfig.torch ? .black : .white)
                                            .padding(.horizontal, 10)
                                            .padding(.vertical, 6)
                                            .background(capture.currentConfig.torch ? accentYellow : Color.black.opacity(0.72))
                                            .clipShape(Circle())
                                    }
                                }
                                Spacer()
                                HStack(spacing: 6) {
                                    Text(activeLensName.uppercased())
                                        .font(.caption2.weight(.bold))
                                        .foregroundColor(.white)
                                        .lineLimit(1)
                                        .minimumScaleFactor(0.8)
                                        .padding(.horizontal, 8)
                                        .padding(.vertical, 4)
                                        .background(Color.black.opacity(0.72))
                                        .clipShape(RoundedRectangle(cornerRadius: 6))
                                    Spacer(minLength: 4)
                                    Text("Full Wi-Fi · 48kHz Audio")
                                        .font(.caption2.weight(.semibold))
                                        .foregroundColor(Color(red: 0.576, green: 0.773, blue: 0.992))
                                        .lineLimit(1)
                                        .minimumScaleFactor(0.8)
                                        .padding(.horizontal, 8)
                                        .padding(.vertical, 4)
                                        .background(Color.black.opacity(0.72))
                                        .clipShape(RoundedRectangle(cornerRadius: 6))
                                }
                            }
                            .padding(10)
                        }
                        .frame(maxWidth: .infinity)
                        .frame(height: previewHeight)

                        // 3. Pairing Card Matching Android ("Scan QR Code")
                        HStack(spacing: 8) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Windows PC (Auto Wi-Fi)")
                                    .font(.caption2)
                                    .foregroundColor(.gray)
                                    .lineLimit(1)
                                Text(transport.pairedHostIp.isEmpty ? "Not Paired (Scan QR)" : transport.pairedHostIp)
                                    .font(.subheadline.bold())
                                    .foregroundColor(transport.isConnected ? accentGreen : .white)
                                    .lineLimit(1)
                                    .minimumScaleFactor(0.85)
                            }
                            .layoutPriority(1)

                            Spacer(minLength: 4)

                            Button("IP") {
                                manualIpText = transport.pairedHostIp
                                showManualIpAlert = true
                            }
                            .font(.caption.bold())
                            .foregroundColor(accentYellow)
                            .lineLimit(1)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 10)
                            .background(bgTile)
                            .clipShape(RoundedRectangle(cornerRadius: 10))
                            .overlay(RoundedRectangle(cornerRadius: 10).stroke(borderSubtle, lineWidth: 1))

                            Button("Scan QR Code") {
                                if transport.isStreaming { transport.disconnect() }
                                showQRScanner = true
                            }
                            .font(.caption.bold())
                            .foregroundColor(.white)
                            .lineLimit(1)
                            .minimumScaleFactor(0.85)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 10)
                            .background(accentBlue)
                            .clipShape(RoundedRectangle(cornerRadius: 10))
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, isCompactHeight ? 9 : 11)
                        .frame(maxWidth: .infinity)
                        .background(bgCard)
                        .clipShape(RoundedRectangle(cornerRadius: 14))
                        .overlay(RoundedRectangle(cornerRadius: 14).stroke(borderSubtle, lineWidth: 1))

                        // 4. Stream Controls Card Matching Android (Start Stream, 2x2 Grid, Run Background, Exit App)
                        VStack(spacing: isCompactHeight ? 6 : 8) {
                            Button {
                                if transport.isStreaming {
                                    transport.disconnect()
                                } else if !transport.pairedHostIp.isEmpty {
                                    transport.connect(host: transport.pairedHostIp)
                                } else {
                                    showQRScanner = true
                                }
                            } label: {
                                Text(transport.isStreaming ? "■  STOP STREAM" : "▶  START STREAM")
                                    .font(.subheadline.weight(.heavy))
                                    .foregroundColor(.white)
                                    .frame(maxWidth: .infinity)
                                    .frame(height: isCompactHeight ? 42 : 46)
                                    .background(transport.isStreaming ? accentRed : accentBlue)
                                    .clipShape(RoundedRectangle(cornerRadius: 10))
                            }

                            HStack(spacing: 8) {
                                controlTile(
                                    title: "Cameras (\(capture.availableLenses.count))",
                                    subtitle: activeLensName,
                                    compact: isCompactHeight
                                ) {
                                    showCameraSheet = true
                                }
                                controlTile(
                                    title: "Microphone (\(capture.availableMics.count + transport.windowsAudioInputs.count))",
                                    subtitle: (capture.currentConfig.micEnabled || selectedWindowsMic != nil) ? activeMicName : "Mic Muted",
                                    compact: isCompactHeight
                                ) {
                                    capture.discoverAudioInputs()
                                    showMicSheet = true
                                }
                            }

                            HStack(spacing: 8) {
                                controlTile(
                                    title: "Video Quality",
                                    subtitle: "\(capture.currentConfig.width)×\(capture.currentConfig.height) @ \(capture.currentConfig.fps)fps",
                                    highlight: true,
                                    compact: isCompactHeight
                                ) {
                                    showQualitySheet = true
                                }
                                controlTile(
                                    title: "Flash / Torch",
                                    subtitle: capture.currentConfig.torch ? "Torch: ON" : "Torch: OFF",
                                    compact: isCompactHeight
                                ) {
                                    var cfg = capture.currentConfig
                                    cfg.torch.toggle()
                                    capture.applyConfig(cfg)
                                }
                            }

                            // Full-width Run Background Card Matching Android
                            controlTile(
                                title: "Run Background",
                                subtitle: capture.currentConfig.blackout ? "Screen Dimmed · Keep Video Live" : "Keep Video Live",
                                highlight: capture.currentConfig.blackout,
                                compact: isCompactHeight
                            ) {
                                var cfg = capture.currentConfig
                                cfg.blackout.toggle()
                                capture.applyConfig(cfg)
                            }

                            // Full-width Exit App Card Matching Android
                            Button {
                                exitAppCleanly()
                            } label: {
                                VStack(spacing: 2) {
                                    Text("Exit App · Stop Stream & Close")
                                        .font(.caption.bold())
                                        .foregroundColor(Color(red: 1.0, green: 0.42, blue: 0.42))
                                        .multilineTextAlignment(.center)
                                        .lineLimit(1)
                                        .minimumScaleFactor(0.85)
                                }
                                .frame(maxWidth: .infinity)
                                .frame(height: isCompactHeight ? 38 : 42)
                                .background(Color(red: 0.22, green: 0.06, blue: 0.08))
                                .clipShape(RoundedRectangle(cornerRadius: 10))
                                .overlay(RoundedRectangle(cornerRadius: 10).stroke(Color(red: 0.65, green: 0.16, blue: 0.18), lineWidth: 1))
                            }
                        }
                        .padding(isCompactHeight ? 8 : 10)
                        .frame(maxWidth: .infinity)
                        .background(bgCard)
                        .clipShape(RoundedRectangle(cornerRadius: 14))
                        .overlay(RoundedRectangle(cornerRadius: 14).stroke(borderSubtle, lineWidth: 1))
                    }
                    .frame(maxWidth: geo.size.width >= 768 ? 680 : .infinity)
                    .frame(minHeight: geo.size.height, alignment: .top)
                    .padding(.horizontal, hPad)
                    .padding(.vertical, isCompactHeight ? 6 : 8)
                    .frame(maxWidth: .infinity)
                }
            }
        }
        .onAppear {
            UIApplication.shared.isIdleTimerDisabled = true
            wirePipelines()
            DispatchQueue.main.async {
                capture.requestPermissionsAndStart()
            }
        }
        .onDisappear {
            UIApplication.shared.isIdleTimerDisabled = false
        }
        .sheet(isPresented: $showQRScanner) {
            QRScannerSheet { code in
                transport.handleScannedPayload(code)
            }
        }
        .sheet(isPresented: $showCameraSheet) {
            cameraSelectorSheet
        }
        .sheet(isPresented: $showMicSheet) {
            micSelectorSheet
        }
        .sheet(isPresented: $showQualitySheet) {
            qualitySelectorSheet
        }
        .alert("Connect to Windows PC IP", isPresented: $showManualIpAlert) {
            TextField("e.g. 192.168.29.110", text: $manualIpText)
                .keyboardType(.decimalPad)
            Button("Connect") {
                transport.connect(host: manualIpText)
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Enter the PC LAN IP displayed under the QR code in Kranthi Cam Studio.")
        }
    }

    private func exitAppCleanly() {
        transport.disconnect()
        capture.stopSession()
        UIApplication.shared.isIdleTimerDisabled = false
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) {
            exit(0)
        }
    }

    private var activeLensName: String {
        capture.availableLenses.first(where: { $0.id == capture.currentConfig.lensId })?.name ?? "Rear Camera"
    }

    private var activeMicName: String {
        if let pcMic = selectedWindowsMic {
            return pcMic.name
        }
        return capture.availableMics.first(where: { $0.id == capture.selectedMobileMicId })?.name ?? "iPhone Microphone"
    }

    @ViewBuilder
    private func controlTile(
        title: String,
        subtitle: String,
        highlight: Bool = false,
        compact: Bool = false,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            VStack(alignment: .center, spacing: 2) {
                Text(title)
                    .font(.caption.bold())
                    .foregroundColor(highlight ? accentYellow : .white)
                    .multilineTextAlignment(.center)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
                Text(subtitle)
                    .font(.caption2)
                    .foregroundColor(.gray)
                    .multilineTextAlignment(.center)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .frame(maxWidth: .infinity, alignment: .center)
            .padding(.horizontal, 8)
            .padding(.vertical, compact ? 6 : 8)
            .background(bgTile)
            .clipShape(RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(highlight ? accentYellow : borderSubtle, lineWidth: 1))
        }
    }

    private var micSelectorSheet: some View {
        NavigationStack {
            List {
                Section {
                    Toggle("Enable Mobile Microphone", isOn: Binding(
                        get: { capture.currentConfig.micEnabled },
                        set: { enabled in
                            var cfg = capture.currentConfig
                            cfg.micEnabled = enabled
                            capture.applyConfig(cfg)
                        }
                    ))
                }

                Section("Connected Mobile Audio Input Devices (\(capture.availableMics.count))") {
                    ForEach(capture.availableMics) { mic in
                        Button {
                            selectedWindowsMic = nil
                            capture.selectMobileMic(uid: mic.id)
                            var cfg = capture.currentConfig
                            cfg.micEnabled = true
                            capture.applyConfig(cfg)
                            showMicSheet = false
                        } label: {
                            HStack {
                                Text(mic.name)
                                Spacer()
                                if selectedWindowsMic == nil && mic.id == capture.selectedMobileMicId && capture.currentConfig.micEnabled {
                                    Image(systemName: "checkmark")
                                }
                            }
                        }
                    }
                }

                Section("Connected Windows App Audio Input Devices (\(transport.windowsAudioInputs.count))") {
                    if transport.windowsAudioInputs.isEmpty {
                        Text("Pair & connect with Windows Kranthi Cam Studio to list Windows audio inputs")
                            .font(.caption)
                            .foregroundColor(.gray)
                    } else {
                        ForEach(transport.windowsAudioInputs, id: \.0) { pcMic in
                            Button {
                                selectedWindowsMic = pcMic
                                transport.selectWindowsAudioInput(deviceId: pcMic.id)
                                showMicSheet = false
                            } label: {
                                HStack {
                                    Text(pcMic.name)
                                    Spacer()
                                    if selectedWindowsMic?.id == pcMic.id && selectedWindowsMic?.name == pcMic.name {
                                        Image(systemName: "checkmark")
                                    }
                                }
                            }
                        }
                    }
                }
            }
            .navigationTitle("Audio Input Devices")
            .navigationBarTitleDisplayMode(.inline)
        }
        .presentationDetents([.medium, .large])
    }

    private var cameraSelectorSheet: some View {
        NavigationStack {
            List(capture.availableLenses) { lens in
                Button {
                    var cfg = capture.currentConfig
                    cfg.lensId = lens.id
                    capture.applyConfig(cfg)
                    showCameraSheet = false
                } label: {
                    HStack {
                        Text(lens.name)
                        Spacer()
                        if lens.id == capture.currentConfig.lensId {
                            Image(systemName: "checkmark")
                        }
                    }
                }
            }
            .navigationTitle("Select iPhone Camera")
            .navigationBarTitleDisplayMode(.inline)
        }
        .presentationDetents([.medium])
    }

    private var qualitySelectorSheet: some View {
        NavigationStack {
            List {
                Section("Frame Rate") {
                    Picker("FPS", selection: Binding(
                        get: { capture.currentConfig.fps },
                        set: { newFps in
                            var cfg = capture.currentConfig
                            cfg.fps = (cfg.width >= 3840 && newFps > 30) ? 30 : newFps
                            capture.applyConfig(cfg)
                        }
                    )) {
                        Text("24 FPS").tag(24)
                        Text("30 FPS").tag(30)
                        if capture.currentConfig.width < 3840 {
                            Text("60 FPS").tag(60)
                        }
                    }
                    .pickerStyle(.segmented)
                }
                Section("Resolution") {
                    ForEach(capture.supportedQualities) { q in
                        Button {
                            var cfg = capture.currentConfig
                            cfg.width = q.width
                            cfg.height = q.height
                            if q.width >= 3840 && cfg.fps > 30 {
                                cfg.fps = 30
                            }
                            capture.applyConfig(cfg)
                            showQualitySheet = false
                        } label: {
                            HStack {
                                Text("\(q.label) (\(q.width)×\(q.height))")
                                Spacer()
                                if q.width == capture.currentConfig.width && q.height == capture.currentConfig.height {
                                    Image(systemName: "checkmark")
                                }
                            }
                        }
                    }
                }
            }
            .navigationTitle("Video Quality")
            .navigationBarTitleDisplayMode(.inline)
        }
        .presentationDetents([.medium])
    }

    private func wirePipelines() {
        capture.onEncodedH264 = { payload, flags, ptsUs in
            transport.sendMediaPacket(streamType: KranthiProtocol.streamH264, payload: payload, flags: flags, ptsUs: ptsUs)
        }
        capture.onEncodedPCM16 = { pcmData, ptsUs in
            transport.sendMediaPacket(streamType: KranthiProtocol.streamPCM16, payload: pcmData, flags: 0, ptsUs: ptsUs)
        }
        transport.onKeyframeRequested = {
            capture.requestKeyframe()
        }
        transport.getHandshakeMetadata = {
            (capture.availableLenses, capture.availableMics, capture.supportedQualities)
        }
        transport.onRemoteConfig = { patch in
            DispatchQueue.main.async {
                var cfg = capture.currentConfig
                if let lens = patch["lens_id"] as? String { cfg.lensId = lens }
                if let micEn = patch["mic_enabled"] as? Bool { cfg.micEnabled = micEn }
                if let w = patch["width"] as? Int, w > 0 { cfg.width = w }
                if let h = patch["height"] as? Int, h > 0 { cfg.height = h }
                if let fps = patch["fps"] as? Int, fps > 0 { cfg.fps = fps }
                if let rot = patch["rotation_deg"] as? Int { cfg.rotationDeg = rot }
                if let torch = patch["torch"] as? Bool { cfg.torch = torch }
                if let bo = patch["blackout"] as? Bool { cfg.blackout = bo }
                capture.applyConfig(cfg)
            }
        }
    }
}
