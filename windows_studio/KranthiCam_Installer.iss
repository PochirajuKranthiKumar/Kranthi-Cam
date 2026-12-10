[Setup]
AppName=Kranthi Cam
AppVersion=3.5.0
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
  WizBgImage: TBitmapImage;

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

procedure ApplyFullWizardBackground();
var
  BgPath: String;
  I: Integer;
begin
  ExtractTemporaryFile('wizard_bg.bmp');
  BgPath := ExpandConstant('{tmp}\wizard_bg.bmp');

  if WizBgImage = nil then
  begin
    WizBgImage := TBitmapImage.Create(WizardForm);
    WizBgImage.Parent := WizardForm;
    WizBgImage.Align := alClient;
    WizBgImage.Stretch := True;
    WizBgImage.SendToBack();
  end;
  WizBgImage.Bitmap.LoadFromFile(BgPath);
  WizBgImage.SendToBack();

  WizardForm.Color := $24110A;
  WizardForm.Font.Name := 'Segoe UI';
  WizardForm.Font.Color := clWhite;

  WizardForm.OuterNotebook.Color := $24110A;
  WizardForm.OuterNotebook.ParentBackground := False;
  WizardForm.InnerNotebook.Color := $24110A;
  WizardForm.InnerNotebook.ParentBackground := False;

  for I := 0 to WizardForm.OuterNotebook.PageCount - 1 do
  begin
    WizardForm.OuterNotebook.Pages[I].Color := $24110A;
    WizardForm.OuterNotebook.Pages[I].ParentBackground := False;
  end;
  for I := 0 to WizardForm.InnerNotebook.PageCount - 1 do
  begin
    WizardForm.InnerNotebook.Pages[I].Color := $24110A;
    WizardForm.InnerNotebook.Pages[I].ParentBackground := False;
  end;

  WizardForm.WelcomePage.Color := $24110A;
  WizardForm.WelcomePage.ParentBackground := False;
  WizardForm.FinishedPage.Color := $24110A;
  WizardForm.FinishedPage.ParentBackground := False;

  WizardForm.WelcomeLabel1.Font.Color := clWhite;
  WizardForm.WelcomeLabel1.Font.Size := 22;
  WizardForm.WelcomeLabel2.Font.Color := $F8EBD8;
  WizardForm.FinishedHeadingLabel.Font.Color := clWhite;
  WizardForm.FinishedHeadingLabel.Font.Size := 22;
  WizardForm.FinishedLabel.Font.Color := $F8EBD8;
  WizardForm.PageNameLabel.Font.Color := clWhite;
  WizardForm.PageDescriptionLabel.Font.Color := $F8EBD8;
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
