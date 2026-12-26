; ตัวติดตั้ง Windows (Inno Setup 6) — ติดตั้งเฉพาะผู้ใช้ ไม่ต้องเป็นผู้ดูแลระบบ
;   iscc /DVersion=1.4.0 packaging\windows.iss
#ifndef Version
  #error ต้องระบุ /DVersion=x.y.z
#endif

[Setup]
AppId={{6B1F6B52-3C0E-4B52-9C53-6C1B0F0C7A41}
AppName=CCTV Desktop
AppVersion={#Version}
AppPublisher=Goragod Wiriya
AppPublisherURL=https://github.com/goragodwiriya/cctv-desktop
DefaultDirName={localappdata}\Programs\CCTV Desktop
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=cctv-desktop-{#Version}-setup
SetupIconFile=..\build\windows\app\assets\icon.ico
UninstallDisplayIcon={app}\assets\icon.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; อัปเกรด: ล้างไฟล์โปรแกรมเดิมก่อน กันไลบรารีคนละรุ่นปนกัน (ค่าตั้งและภาพอยู่คนละโฟลเดอร์ ไม่ถูกแตะ)
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\cctv_desktop"

[Files]
Source: "..\build\windows\app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\CCTV Desktop"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\bin\cctv-desktop.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"; AppUserModelID: "Goragod.CCTVDesktop"
Name: "{autodesktop}\CCTV Desktop"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\bin\cctv-desktop.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"; AppUserModelID: "Goragod.CCTVDesktop"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\bin\cctv-desktop.pyw"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,CCTV Desktop}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
procedure StopApp;
var
  Py, Bin: String;
  Code: Integer;
begin
  Py := ExpandConstant('{app}\python\pythonw.exe');
  Bin := ExpandConstant('{app}\bin\');
  if FileExists(Py) then begin
    Exec(Py, '"' + Bin + 'cctv-desktop.pyw" --quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Exec(Py, '"' + Bin + 'cctv-engine.pyw" --stop', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Sleep(1500);
    { อีกครั้ง: engine ที่เพิ่งถูกเปิดหรือกำลังเริ่มใหม่อาจยังไม่พร้อมรับคำสั่งรอบแรก }
    Exec(Py, '"' + Bin + 'cctv-engine.pyw" --stop', '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopApp;
  Result := '';
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usUninstall then begin
    StopApp;
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'CCTV Desktop Engine');
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\cctv-desktop');
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\AppUserModelId\Goragod.CCTVDesktop');
  end;
end;
