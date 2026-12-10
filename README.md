# Kranthi-Cam

**Turn Your Smartphone into a Native Windows 11 Webcam**

Kranthi-Cam is a local-first virtual webcam and studio suite that streams live H.264 video from an Android smartphone over **Wi-Fi / LAN** to **Kranthi Cam Studio** on Windows, applies real-time color grading and 3D LUTs, and exposes **`Kranthi Cam`** natively to Windows 11 Settings, WhatsApp Desktop, Zoom, Microsoft Teams, Google Chrome, Discord, and OBS Studio.

## Repository Structure

```text
Kranthi-Cam/
├── .github/workflows/main.yml   # Automated GitHub Actions builds (.exe installer + .apk)
├── windows_driver_mf/           # Native Windows 11 Media Foundation Virtual Camera COM DLLs (C++20)
├── windows_studio/              # Windows Desktop Studio v3.2 (Python + PyQt6 + PyAV + Inno Setup 6)
└── android_app/                 # Android Companion App v1.5 (Kotlin + Jetpack Compose + Camera2)
```

## Quick Start

1. **Build via GitHub Actions:** Push this repository to GitHub (`main` branch). The **Actions** tab will automatically build:
   * **`KranthiCam-Windows-Installer`** (`KranthiCam_Setup.exe`)
   * **`KranthiCam-Android-APK`** (`Kranthi-Cam.apk`)
2. **Install on Windows 11:** Run `KranthiCam_Setup.exe` as Administrator to install **Kranthi Cam Studio** and register the native Windows 11 Media Foundation camera driver.
3. **Install on Android:** Install `Kranthi-Cam.apk` on your Android phone, ensure both devices are on the same Wi-Fi network, and scan the QR code shown in **Pair Smartphone (Wi-Fi / LAN)**.
