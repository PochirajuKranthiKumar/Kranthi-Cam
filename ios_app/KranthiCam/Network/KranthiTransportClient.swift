import Foundation
import Network
import UIKit

final class KranthiTransportClient: ObservableObject {
    @Published var isConnected = false
    @Published var isStreaming = false
    @Published var statusText = "Scan QR Code or Enter PC IP"
    @Published var pairedHostIp: String = UserDefaults.standard.string(forKey: "kranthicam_last_ip") ?? ""
    @Published var windowsAudioInputs: [(id: Int, name: String)] = []

    private var ctrlPort: UInt16 = KranthiProtocol.defaultControlPort
    private var mediaPort: UInt16 = KranthiProtocol.defaultMediaPort
    private var pairingToken: String = ""

    private var ctrlConn: NWConnection?
    private var mediaConn: NWConnection?
    private let netQueue = DispatchQueue(label: "com.kranthicam.ios.network", qos: .userInitiated)
    private var seqNum: UInt32 = 0
    private var ctrlRecvBuffer = Data()
    private var telemetryTimer: Timer?
    private var shouldReconnect = false

    var onRemoteConfig: ((_ patch: [String: Any]) -> Void)?
    var onKeyframeRequested: (() -> Void)?
    var getHandshakeMetadata: (() -> (lenses: [CameraLensOption], mics: [AudioInputOption], qualities: [VideoQualityOption]))?

    func handleScannedPayload(_ raw: String) {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        var ip = ""
        var cPort: UInt16 = 8443
        var mPort: UInt16 = 8444
        var token = ""

        if let data = trimmed.data(using: .utf8),
           let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            ip = (json["ip"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if let c = json["c"] as? Int { cPort = UInt16(clamping: c) }
            if let m = json["m"] as? Int { mPort = UInt16(clamping: m) }
            token = (json["token"] as? String ?? "")
        } else if trimmed.split(separator: ".").count == 4 {
            ip = trimmed
        }

        guard !ip.isEmpty else {
            DispatchQueue.main.async { self.statusText = "Invalid QR code" }
            return
        }

        connect(host: ip, ctrlPort: cPort, mediaPort: mPort, token: token)
    }

    func connect(host: String, ctrlPort: UInt16 = 8443, mediaPort: UInt16 = 8444, token: String = "") {
        let cleanHost = host.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanHost.isEmpty else { return }

        UserDefaults.standard.set(cleanHost, forKey: "kranthicam_last_ip")
        DispatchQueue.main.async {
            self.pairedHostIp = cleanHost
            self.statusText = "Connecting to \(cleanHost)..."
        }

        self.ctrlPort = ctrlPort
        self.mediaPort = mediaPort
        self.pairingToken = token
        self.shouldReconnect = true
        self.seqNum = 0

        netQueue.async { [weak self] in
            self?.openSocketsLocked()
        }
    }


    func selectWindowsAudioInput(deviceId: Int) {
        netQueue.async { [weak self] in
            guard let self, let cConn = self.ctrlConn, cConn.state == .ready,
                  let pkt = KranthiProtocol.encodeControlJSON(["type": "set_pc_audio_input", "device_id": deviceId]) else { return }
            cConn.send(content: pkt, completion: .idempotent)
        }
    }

    func disconnect() {
        shouldReconnect = false
        sendStreamState(streaming: false)
        netQueue.async { [weak self] in
            self?.closeSocketsLocked()
        }
        DispatchQueue.main.async {
            self.telemetryTimer?.invalidate()
            self.telemetryTimer = nil
            self.isConnected = false
            self.isStreaming = false
            self.windowsAudioInputs = []
            self.statusText = self.pairedHostIp.isEmpty ? "Scan QR Code or Enter PC IP" : "Stopped (\(self.pairedHostIp))"
        }
    }

    private func openSocketsLocked() {
        closeSocketsLocked()
        ctrlRecvBuffer.removeAll(keepingCapacity: true)

        let tcpOptions = NWProtocolTCP.Options()
        tcpOptions.noDelay = true
        tcpOptions.enableKeepalive = true
        tcpOptions.connectionTimeout = 10
        let params = NWParameters(tls: nil, tcp: tcpOptions)
        params.serviceClass = .interactiveVideo
        params.includePeerToPeer = true

        let nwHost = NWEndpoint.Host(pairedHostIp)
        let cEndpoint = NWEndpoint.Port(rawValue: ctrlPort) ?? .init(integerLiteral: 8443)
        let mEndpoint = NWEndpoint.Port(rawValue: mediaPort) ?? .init(integerLiteral: 8444)

        let cConn = NWConnection(host: nwHost, port: cEndpoint, using: params)
        let mConn = NWConnection(host: nwHost, port: mEndpoint, using: params)

        cConn.stateUpdateHandler = { [weak self] state in
            guard let self else { return }
            switch state {
            case .ready:
                self.sendHandshakeLocked()
                self.sendStreamStateLocked(streaming: true)
                self.receiveControlLoopLocked(conn: cConn)
                DispatchQueue.main.async {
                    self.isConnected = true
                    self.isStreaming = true
                    self.statusText = "Connected (\(self.pairedHostIp))"
                    self.startTelemetryTimer()
                }
            case .failed(let err):
                DispatchQueue.main.async {
                    self.isConnected = false
                    self.statusText = "Connection failed: \(err.localizedDescription)"
                }
                self.scheduleReconnectLocked()
            case .cancelled:
                break
            default:
                break
            }
        }

        mConn.stateUpdateHandler = { [weak self] state in
            if case .failed = state {
                self?.scheduleReconnectLocked()
            }
        }

        ctrlConn = cConn
        mediaConn = mConn
        cConn.start(queue: netQueue)
        mConn.start(queue: netQueue)
    }

    private func scheduleReconnectLocked() {
        guard shouldReconnect else { return }
        netQueue.asyncAfter(deadline: .now() + 1.5) { [weak self] in
            guard let self, self.shouldReconnect else { return }
            self.openSocketsLocked()
        }
    }

    private func closeSocketsLocked() {
        ctrlConn?.cancel()
        mediaConn?.cancel()
        ctrlConn = nil
        mediaConn = nil
    }

    func sendMediaPacket(streamType: UInt8, payload: Data, flags: UInt16, ptsUs: UInt64) {
        netQueue.async { [weak self] in
            guard let self, let mConn = self.mediaConn, mConn.state == .ready else { return }
            let seq = self.seqNum
            self.seqNum &+= 1
            let hdr = KranthiProtocol.packMediaHeader(
                streamType: streamType,
                flags: flags,
                ptsUs: ptsUs,
                payloadLen: UInt32(payload.count),
                seqNum: seq
            )
            var packet = Data(capacity: hdr.count + payload.count)
            packet.append(hdr)
            packet.append(payload)
            mConn.send(content: packet, completion: .idempotent)
        }
    }

    func sendStreamState(streaming: Bool) {
        netQueue.async { [weak self] in
            self?.sendStreamStateLocked(streaming: streaming)
        }
    }

    private func sendStreamStateLocked(streaming: Bool) {
        guard let cConn = ctrlConn, cConn.state == .ready,
              let pkt = KranthiProtocol.encodeControlJSON(["type": "stream_state", "streaming": streaming]) else { return }
        cConn.send(content: pkt, completion: .idempotent)
    }

    private func sendHandshakeLocked() {
        guard let cConn = ctrlConn, cConn.state == .ready else { return }
        UIDevice.current.isBatteryMonitoringEnabled = true
        let rawBat = UIDevice.current.batteryLevel
        let batPct = rawBat >= 0 ? Int(rawBat * 100) : 100
        let charging = (UIDevice.current.batteryState == .charging || UIDevice.current.batteryState == .full)

        let meta = getHandshakeMetadata?()
        let lensesJson: [[String: Any]] = (meta?.lenses ?? []).map {
            ["id": $0.id, "name": $0.name]
        }
        let resJson: [[String: Any]] = (meta?.qualities ?? []).map {
            ["width": $0.width, "height": $0.height, "label": $0.label]
        }
        let rawMics = meta?.mics ?? []
        let micsJson: [[String: Any]] = rawMics.isEmpty
            ? [["id": 0, "name": "iPhone Built-in Microphone"]]
            : rawMics.enumerated().map { idx, m in ["id": idx, "name": m.name] }

        let handshake: [String: Any] = [
            "type": "handshake",
            "token": pairingToken,
            "platform": "ios",
            "device_name": UIDevice.current.name,
            "lenses": lensesJson,
            "microphones": micsJson,
            "supported_resolutions": resJson,
            "battery": batPct,
            "charging": charging,
            "thermal": readThermalString()
        ]
        if let pkt = KranthiProtocol.encodeControlJSON(handshake) {
            cConn.send(content: pkt, completion: .idempotent)
        }
    }

    private func startTelemetryTimer() {
        telemetryTimer?.invalidate()
        telemetryTimer = Timer.scheduledTimer(withTimeInterval: 5.0, repeats: true) { [weak self] _ in
            guard let self else { return }
            self.netQueue.async {
                guard let cConn = self.ctrlConn, cConn.state == .ready else { return }
                UIDevice.current.isBatteryMonitoringEnabled = true
                let rawBat = UIDevice.current.batteryLevel
                let batPct = rawBat >= 0 ? Int(rawBat * 100) : 100
                let charging = (UIDevice.current.batteryState == .charging || UIDevice.current.batteryState == .full)
                let msg: [String: Any] = [
                    "type": "telemetry",
                    "battery": batPct,
                    "charging": charging,
                    "thermal": self.readThermalString()
                ]
                if let pkt = KranthiProtocol.encodeControlJSON(msg) {
                    cConn.send(content: pkt, completion: .idempotent)
                }
            }
        }
    }

    private func readThermalString() -> String {
        switch ProcessInfo.processInfo.thermalState {
        case .nominal, .fair: return "nominal"
        case .serious: return "moderate"
        case .critical: return "severe"
        @unknown default: return "nominal"
        }
    }

    private func receiveControlLoopLocked(conn: NWConnection) {
        conn.receive(minimumIncompleteLength: 1, maximumLength: 262144) { [weak self] data, _, isComplete, error in
            guard let self else { return }
            if let data, !data.isEmpty {
                self.ctrlRecvBuffer.append(data)
                self.parseControlFramesLocked()
            }
            if error == nil && !isComplete && conn.state == .ready {
                self.receiveControlLoopLocked(conn: conn)
            }
        }
    }

    private func parseControlFramesLocked() {
        while ctrlRecvBuffer.count >= 4 {
            var bigLen: UInt32 = 0
            _ = withUnsafeMutableBytes(of: &bigLen) { ptr in
                ctrlRecvBuffer.copyBytes(to: ptr, count: 4)
            }
            let bodyLen = Int(UInt32(bigEndian: bigLen))
            guard bodyLen > 0, bodyLen <= 1_048_576 else {
                ctrlRecvBuffer.removeAll()
                return
            }
            guard ctrlRecvBuffer.count >= 4 + bodyLen else { return }
            let body = ctrlRecvBuffer.subdata(in: 4..<(4 + bodyLen))
            ctrlRecvBuffer.removeSubrange(0..<(4 + bodyLen))

            if let json = try? JSONSerialization.jsonObject(with: body) as? [String: Any],
               let type = json["type"] as? String {
                if type == "request_keyframe" {
                    onKeyframeRequested?()
                } else if type == "set_camera_config" {
                    onRemoteConfig?(json)
                } else if type == "pc_audio_inputs" {
                    var parsed: [(id: Int, name: String)] = []
                    if let arr = json["devices"] as? [[String: Any]] {
                        for (idx, item) in arr.enumerated() {
                            let devId = (item["id"] as? Int) ?? idx
                            let devName = (item["name"] as? String) ?? "Windows Audio Input"
                            parsed.append((id: devId, name: devName))
                        }
                    }
                    DispatchQueue.main.async {
                        self.windowsAudioInputs = parsed
                    }
                }
            }
        }
    }
}
