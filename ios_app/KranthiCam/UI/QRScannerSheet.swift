import AudioToolbox
import AVFoundation
import SwiftUI

struct QRScannerSheet: UIViewControllerRepresentable {
    var onCodeScanned: (String) -> Void
    @Environment(\.dismiss) private var dismiss

    func makeUIViewController(context: Context) -> ScannerViewController {
        let vc = ScannerViewController()
        vc.onScanned = { code in
            onCodeScanned(code)
            dismiss()
        }
        return vc
    }

    func updateUIViewController(_ uiViewController: ScannerViewController, context: Context) {}

    final class ScannerViewController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
        var onScanned: ((String) -> Void)?
        private let captureSession = AVCaptureSession()
        private var previewLayer: AVCaptureVideoPreviewLayer?
        private var didEmit = false

        override func viewDidLoad() {
            super.viewDidLoad()
            view.backgroundColor = .black

            guard let device = AVCaptureDevice.default(for: .video),
                  let input = try? AVCaptureDeviceInput(device: device),
                  captureSession.canAddInput(input) else { return }
            captureSession.addInput(input)

            let metaOut = AVCaptureMetadataOutput()
            if captureSession.canAddOutput(metaOut) {
                captureSession.addOutput(metaOut)
                metaOut.setMetadataObjectsDelegate(self, queue: DispatchQueue.main)
                metaOut.metadataObjectTypes = [.qr]
            }

            let layer = AVCaptureVideoPreviewLayer(session: captureSession)
            layer.videoGravity = .resizeAspectFill
            layer.frame = view.layer.bounds
            view.layer.addSublayer(layer)
            previewLayer = layer

            let hint = UILabel()
            hint.text = "Point at QR Code in Kranthi Cam Studio"
            hint.textColor = .white
            hint.backgroundColor = UIColor.black.withAlphaComponent(0.65)
            hint.textAlignment = .center
            hint.font = .systemFont(ofSize: 14, weight: .semibold)
            hint.layer.cornerRadius = 10
            hint.clipsToBounds = true
            hint.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(hint)
            NSLayoutConstraint.activate([
                hint.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -24),
                hint.centerXAnchor.constraint(equalTo: view.centerXAnchor),
                hint.widthAnchor.constraint(lessThanOrEqualTo: view.widthAnchor, constant: -32),
                hint.heightAnchor.constraint(equalToConstant: 40)
            ])

            DispatchQueue.global(qos: .userInitiated).async {
                self.captureSession.startRunning()
            }
        }

        override func viewDidLayoutSubviews() {
            super.viewDidLayoutSubviews()
            previewLayer?.frame = view.layer.bounds
        }

        override func viewWillDisappear(_ animated: Bool) {
            super.viewWillDisappear(animated)
            if captureSession.isRunning {
                captureSession.stopRunning()
            }
        }

        func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput metadataObjects: [AVMetadataObject], from connection: AVCaptureConnection) {
            guard !didEmit,
                  let obj = metadataObjects.first as? AVMetadataMachineReadableCodeObject,
                  let val = obj.stringValue, !val.isEmpty else { return }
            didEmit = true
            AudioServicesPlaySystemSound(SystemSoundID(kSystemSoundID_Vibrate))
            captureSession.stopRunning()
            onScanned?(val)
        }
    }
}
