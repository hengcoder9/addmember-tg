; Inno Setup script for TG Member Manager. Built by packaging\build.py, which passes
; /DAppVersion=... and expects the PyInstaller output in dist\TG Member Manager.

#ifndef AppVersion
  #define AppVersion "1.1.0"
#endif
#define AppName "TG Member Manager"
#define AppExe "TG Member Manager.exe"

[Setup]
; Keep this AppId for every release so new versions upgrade the old one in place.
AppId={{D5F5A893-8137-4BA7-8283-61BFD3633846}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
; Per-user install: no admin prompt, and the app can write its data folder next to the exe.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=..\dist\installer
OutputBaseFilename=TG-Member-Manager-Setup-{#AppVersion}
SetupIconFile=..\build\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; drop files from an older build so stale libraries never mix with new ones (data\ is kept)
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; "Install update" in the app runs this installer silently with /autoupdate=1: open the app again afterwards
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: IsAutoUpdate

[Code]
function IsAutoUpdate: Boolean;
begin
  Result := ExpandConstant('{param:autoupdate|0}') = '1';
end;

// The data folder holds the Telegram login, settings and daily counters. Upgrades keep it;
// on uninstall, ask whether to remove it too (the login should not be left behind by accident).
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and DirExists(ExpandConstant('{app}\data')) then
  begin
    if UninstallSilent or
       (MsgBox('Also delete your Telegram login, settings and daily counters on this computer?' + #13#10 + #13#10 +
               'Choose No to keep them for a later reinstall.', mbConfirmation, MB_YESNO) = IDYES) then
      DelTree(ExpandConstant('{app}\data'), True, True, True);
    RemoveDir(ExpandConstant('{app}'));
  end;
end;
