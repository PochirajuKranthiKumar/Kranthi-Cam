[Setup]
AppName=Kranthi Cam
AppVersion=3.6.0
AppPublisher=Kranthi Cam Studio
DefaultDirName={autopf}\Kranthi Cam
DefaultGroupName=Kranthi Cam
OutputDir=Output
OutputBaseFilename=KranthiCam_Setup
Compression=lzma
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
SetupIconFile=assets\kranthi_cam.ico
WizardImageFile=assets\wizard_bg.bmp
WizardSmallImageFile=assets\wizard_small.bmp
WizardStyle=modern

[Files]
Source: "dist\KranthiCam\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "driver\KranthiCamSource.dll"; DestDir: "{app}\driver"; Flags: ignoreversion
Source: "driver\KranthiCamVCamHost.dll"; DestDir: "{app}\driver"; Flags: ignoreversion
Source: "driver\UnityCaptureFilter64.dll"; DestDir: "{app}\driver"; Flags: ignoreversion
Source: "driver\UnityCaptureFilter32.dll"; DestDir: "{app}\driver"; Flags: ignoreversion
Source: "driver\register_kranthi_cam_driver.bat"; DestDir: "{app}\driver"; Flags: ignoreversion

[Icons]
Name: "{group}\Kranthi Cam"; Filename: "{app}\KranthiCam.exe"
Name: "{group}\Uninstall Kranthi Cam"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Kranthi Cam"; Filename: "{app}\KranthiCam.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Run]
Filename: "regsvr32.exe"; Parameters: "/s ""{app}\driver\KranthiCamSource.dll"""; Flags: runhidden waituntilterminated
Filename: "regsvr32.exe"; Parameters: "/s ""{app}\driver\UnityCaptureFilter64.dll"""; Flags: runhidden waituntilterminated; Check: IsWin64
Filename: "regsvr32.exe"; Parameters: "/s ""{app}\driver\UnityCaptureFilter32.dll"""; Flags: runhidden waituntilterminated
Filename: "{app}\KranthiCam.exe"; Description: "Launch Kranthi Cam"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "regsvr32.exe"; Parameters: "/u /s ""{app}\driver\KranthiCamSource.dll"""; Flags: runhidden waituntilterminated
Filename: "regsvr32.exe"; Parameters: "/u /s ""{app}\driver\UnityCaptureFilter64.dll"""; Flags: runhidden waituntilterminated; Check: IsWin64
Filename: "regsvr32.exe"; Parameters: "/u /s ""{app}\driver\UnityCaptureFilter32.dll"""; Flags: runhidden waituntilterminated

[Code]
type
  TWinRect = record
    Left: Longint;
    Top: Longint;
    Right: Longint;
    Bottom: Longint;
  end;

var
  WizBgMain: TBitmapImage;
  WizBgWelcome: TBitmapImage;
  WizBgInner: TBitmapImage;
  WizBgFinished: TBitmapImage;

function SystemParametersInfoW(
  uiAction: UINT;
  uiParam: UINT;
  var pvParam: TWinRect;
  fWinIni: UINT
): BOOL; external 'SystemParametersInfoW@user32.dll stdcall';

procedure FitWizardToScreen();
var
  WorkArea: TWinRect;
  W, H: Integer;
begin
  if SystemParametersInfoW($0030, 0, WorkArea, 0) then
  begin
    W := WorkArea.Right - WorkArea.Left;
    H := WorkArea.Bottom - WorkArea.Top;
    if (W >= 800) and (H >= 600) then
    begin
      WizardForm.AutoScroll := False;
      WizardForm.Position := poScreenCenter;
      WizardForm.SetBounds(WorkArea.Left, WorkArea.Top, W, H);
    end;
  end;
end;

procedure AttachBg(var Img: TBitmapImage; ParentCtrl: TWinControl; const BgPath: String);
begin
  if Img = nil then
  begin
    Img := TBitmapImage.Create(WizardForm);
    Img.Parent := ParentCtrl;
    Img.Align := alClient;
    Img.Stretch := True;
  end;
  Img.Bitmap.LoadFromFile(BgPath);
  Img.SendToBack();
end;

procedure ApplyFullWizardBackground();
var
  BgPath: String;
begin
  ExtractTemporaryFile('wizard_bg.bmp');
  BgPath := ExpandConstant('{tmp}\wizard_bg.bmp');

  WizardForm.Color := $24110A;
  WizardForm.Font.Name := 'Segoe UI';
  WizardForm.Font.Color := clWhite;

  WizardForm.MainPanel.Color := $24110A;
  WizardForm.WizardBitmapImage.Visible := False;
  WizardForm.WizardBitmapImage2.Visible := False;

  AttachBg(WizBgMain, WizardForm, BgPath);
  AttachBg(WizBgWelcome, WizardForm.WelcomePage, BgPath);
  AttachBg(WizBgInner, WizardForm.InnerPage, BgPath);
  AttachBg(WizBgFinished, WizardForm.FinishedPage, BgPath);

  WizardForm.WelcomeLabel1.Font.Color := clWhite;
  WizardForm.WelcomeLabel1.Font.Size := 22;
  WizardForm.WelcomeLabel1.Transparent := True;
  WizardForm.WelcomeLabel2.Font.Color := $F8EBD8;
  WizardForm.WelcomeLabel2.Transparent := True;

  WizardForm.FinishedHeadingLabel.Font.Color := clWhite;
  WizardForm.FinishedHeadingLabel.Font.Size := 22;
  WizardForm.FinishedHeadingLabel.Transparent := True;
  WizardForm.FinishedLabel.Font.Color := $F8EBD8;
  WizardForm.FinishedLabel.Transparent := True;

  WizardForm.PageNameLabel.Font.Color := clWhite;
  WizardForm.PageNameLabel.Transparent := True;
  WizardForm.PageDescriptionLabel.Font.Color := $F8EBD8;
  WizardForm.PageDescriptionLabel.Transparent := True;
end;

procedure InitializeWizard();
begin
  FitWizardToScreen();
  ApplyFullWizardBackground();
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  FitWizardToScreen();
  ApplyFullWizardBackground();
end;
