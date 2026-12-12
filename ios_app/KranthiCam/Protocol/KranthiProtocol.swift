import Foundation

enum KranthiProtocol {
    static let magic: UInt32 = 0x5354434D
    static let version: UInt8 = 0x01
    static let headerSize: Int = 24

    static let defaultControlPort: UInt16 = 8443
    static let defaultMediaPort: UInt16 = 8444

    static let streamH264: UInt8 = 0x01
    static let streamHEVC: UInt8 = 0x02
    static let streamPCM16: UInt8 = 0x03

    static let flagKeyframe: UInt16 = 1 << 0
    static let flagConfig: UInt16 = 1 << 1
    static let flagDiscont: UInt16 = 1 << 2

    static func packMediaHeader(
        streamType: UInt8,
        flags: UInt16,
        ptsUs: UInt64,
        payloadLen: UInt32,
        seqNum: UInt32
    ) -> Data {
        var data = Data(capacity: headerSize)
        var m = magic.bigEndian
        var v = version
        var st = streamType
        var fl = flags.bigEndian
        var pts = ptsUs.bigEndian
        var plen = payloadLen.bigEndian
        var seq = seqNum.bigEndian

        withUnsafeBytes(of: &m) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: &v) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: &st) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: &fl) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: &pts) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: &plen) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: &seq) { data.append(contentsOf: $0) }
        return data
    }

    static func encodeControlJSON(_ dict: [String: Any]) -> Data? {
        guard let body = try? JSONSerialization.data(withJSONObject: dict, options: []) else {
            return nil
        }
        var packet = Data(capacity: 4 + body.count)
        var len = UInt32(body.count).bigEndian
        withUnsafeBytes(of: &len) { packet.append(contentsOf: $0) }
        packet.append(body)
        return packet
    }
}

struct CameraLensOption: Identifiable, Hashable {
    let id: String
    let name: String
    let position: String
}

struct VideoQualityOption: Identifiable, Hashable {
    var id: String { "\(width)x\(height)" }
    let label: String
    let width: Int
    let height: Int
}

struct StudioControlState {
    var lensId: String = "back_wide"
    var micEnabled: Bool = true
    var width: Int = 1920
    var height: Int = 1080
    var fps: Int = 30
    var bitrateKbps: Int = 16000
    var rotationDeg: Int = 0
    var torch: Bool = false
    var blackout: Bool = false
}

struct AudioInputOption: Identifiable, Hashable {
    let id: String
    let name: String
}
