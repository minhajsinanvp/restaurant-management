; MeelMate Print for Windows: per-user installer (no admin needed). Built by build.ps1:
;   ISCC.exe /DAppVersion=1.1.0 installer.iss  ->  dist\MeelMate-Print-Setup-1.1.0.exe
; The app starts with Windows through HKCU\...\Run (set by the app after Connect, removed on
; uninstall). Settings stay in %LOCALAPPDATA%\MeelMate Print (kept on upgrade and uninstall).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6B0F2A4E-6C1B-4B8E-9D1F-3E7A2C4D5B60}
AppName=MeelMate Print
AppVersion={#AppVersion}
AppPublisher=MeelMate
AppPublisherURL=https://meelmate.in
DefaultDirName={localappdata}\Programs\MeelMate Print
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=MeelMate-Print-Setup-{#AppVersion}
SetupIconFile=build\app.ico
UninstallDisplayIcon={app}\MeelMatePrint.exe
UninstallDisplayName=MeelMate Print
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
Source: "dist\MeelMatePrint\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\MeelMate Print"; Filename: "{app}\MeelMatePrint.exe"
Name: "{userdesktop}\MeelMate Print"; Filename: "{app}\MeelMatePrint.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Put a MeelMate Print icon on the desktop"; Flags: unchecked

[Run]
Filename: "{app}\MeelMatePrint.exe"; Description: "Open MeelMate Print"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM MeelMatePrint.exe /F"; Flags: runhidden; RunOnceId: "StopApp"
Filename: "{sys}\reg.exe"; Parameters: "delete ""HKCU\Software\Microsoft\Windows\CurrentVersion\Run"" /v ""MeelMate Print"" /f"; Flags: runhidden; RunOnceId: "NoAutoStart"

[Code]
// Upgrade: stop the running app (tray + its printer agents) before files are replaced.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM MeelMatePrint.exe /F', '', SW_HIDE,
       ewWaitUntilTerminated, ResultCode);
  Result := '';
end;
