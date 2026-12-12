; Kranthi Cam v3.2 Windows Installer (Inno Setup 6)
; Features custom Kranthi-Cam Wizard Banner, App Icon, and Native Windows 11 Media Foundation Driver

[Setup]
AppId={{9A7B21E0-3D4C-4B21-88F0-KRANTHICAM01}
AppName=Kranthi Cam
AppVersion=5.0.0
AppPublisher=Kranthi Cam Studio
DefaultDirName={autopf}\Kranthi Cam
DefaultGroupName=Kranthi Cam
OutputDir=Output
OutputBaseFilename=KranthiCam_Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
WizardImageFile=assets\wizard_banner.bmp
WizardSmallImageFile=assets\wizard_small.bmp
WizardImageStretch=yes
SetupIconFile=assets\kranthi_cam.ico
UninstallDisplayIcon={app}\KranthiCam.exe
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Dirs]
Name: "{commonappdata}\KranthiCam"; Permissions: everyone-modify

[Files]
Source: "dist\KranthiCam\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "driver\KranthiCamSource.dll"; DestDir: "{app}\driver"; Flags: ignoreversion restartreplace
Source: "driver\KranthiCamVCamHost.dll"; DestDir: "{app}\driver"; Flags: ignoreversion restartreplace
Source: "driver\UnityCaptureFilter64.dll"; DestDir: "{app}\driver"; Flags: ignoreversion
Source: "driver\UnityCaptureFilter32.dll"; DestDir: "{app}\driver"; Flags: ignoreversion
Source: "driver\register_kranthi_cam_driver.bat"; DestDir: "{app}\driver"; Flags: ignoreversion

[Icons]
Name: "{group}\Kranthi Cam"; Filename: "{app}\KranthiCam.exe"; IconFilename: "{app}\KranthiCam.exe"
Name: "{autodesktop}\Kranthi Cam"; Filename: "{app}\KranthiCam.exe"; IconFilename: "{app}\KranthiCam.exe"; Tasks: desktopicon

[Run]
Filename: "{sys}\regsvr32.exe"; Parameters: "/u /s ""{app}\driver\UnityCaptureFilter64.dll"""; MinVersion: 10.0.22000; Flags: runhidden waituntilterminated
Filename: "{syswow64}\regsvr32.exe"; Parameters: "/u /s ""{app}\driver\UnityCaptureFilter32.dll"""; MinVersion: 10.0.22000; Flags: runhidden waituntilterminated
Filename: "{sys}\regsvr32.exe"; Parameters: "/s ""{app}\driver\KranthiCamSource.dll"""; MinVersion: 10.0.22000; StatusMsg: "Registering Kranthi Cam Native Windows 11 Camera Driver..."; Flags: runhidden waituntilterminated
Filename: "{sys}\regsvr32.exe"; Parameters: "/s ""/i:UnityCaptureName=Kranthi Cam"" ""{app}\driver\UnityCaptureFilter64.dll"""; OnlyBelowVersion: 10.0.22000; StatusMsg: "Registering Kranthi Cam Windows 10 Video Device..."; Flags: runhidden waituntilterminated
Filename: "{syswow64}\regsvr32.exe"; Parameters: "/s ""/i:UnityCaptureName=Kranthi Cam"" ""{app}\driver\UnityCaptureFilter32.dll"""; OnlyBelowVersion: 10.0.22000; StatusMsg: "Registering Kranthi Cam Windows 10 Video Device..."; Flags: runhidden waituntilterminated
Filename: "{app}\KranthiCam.exe"; Description: "{cm:LaunchProgram,Kranthi Cam}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\regsvr32.exe"; Parameters: "/u /s ""{app}\driver\KranthiCamSource.dll"""; RunOnceId: "UnregKranthiMF"; Flags: runhidden waituntilterminated
Filename: "{sys}\regsvr32.exe"; Parameters: "/u /s ""{app}\driver\UnityCaptureFilter64.dll"""; RunOnceId: "UnregKranthiDS64"; Flags: runhidden waituntilterminated
Filename: "{syswow64}\regsvr32.exe"; Parameters: "/u /s ""{app}\driver\UnityCaptureFilter32.dll"""; RunOnceId: "UnregKranthiDS32"; Flags: runhidden waituntilterminated
