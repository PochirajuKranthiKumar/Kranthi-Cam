@echo off
title Register Kranthi Cam Native Windows 11 Camera Driver
echo ============================================================
echo   Registering Kranthi Cam Native Media Foundation Driver
echo ============================================================
echo.
if not exist "C:\ProgramData\KranthiCam" mkdir "C:\ProgramData\KranthiCam"
icacls "C:\ProgramData\KranthiCam" /grant *S-1-1-0:(OI)(CI)M /T >nul 2>nul

echo Unregistering legacy DirectShow filters (if present)...
"%SystemRoot%\System32\regsvr32.exe" /u /s "%~dp0UnityCaptureFilter64.dll"
"%SystemRoot%\SysWOW64\regsvr32.exe" /u /s "%~dp0UnityCaptureFilter32.dll"

echo Registering KranthiCamSource.dll (Windows 11 Frame Server)...
"%SystemRoot%\System32\regsvr32.exe" /s "%~dp0KranthiCamSource.dll"
if %errorlevel% equ 0 (
    echo [SUCCESS] Kranthi Cam Native Windows 11 Camera Driver registered!
    echo Restart Kranthi Cam Studio to see "Kranthi Cam" in Windows Settings -^> Cameras, WhatsApp, and Zoom.
) else (
    echo [ERROR] Registration failed. Make sure you ran this script as Administrator.
)
pause
