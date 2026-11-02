; ==========================================================================
;  Mangrove Height & Biomass Tool  -  Windows installer (Inno Setup 6)
;  Autonomous Pioneer
;
;  Do not run this file directly - double-click  build_installer.bat
;  Result:  installer\MangroveTool_Setup_v1.0.exe
; ==========================================================================

#define AppName      "Mangrove Height & Biomass Tool"
#define AppShortName "Mangrove Tool"
#define AppVersion   "1.0"
#define AppPublisher "Autonomous Pioneer"
#define AppExe       "MangroveTool.exe"

[Setup]
; Fixed ID: lets future versions upgrade this installation instead of duplicating it
AppId={{6F3B7C21-8E4A-4D2B-9C55-A1E2B3C4D5E6}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
VersionInfoCompany={#AppPublisher}
VersionInfoProductName={#AppName}
VersionInfoVersion={#AppVersion}.0.0

; Installs without admin rights by default (per user); the client can choose
; "all users" in a dialog if they have admin rights
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DefaultDirName={autopf}\{#AppPublisher}\{#AppShortName}
DefaultGroupName={#AppPublisher}
DisableProgramGroupPage=yes

ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

; Look
WizardStyle=modern
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardImageFile=wizard_large_100.bmp,wizard_large_200.bmp
WizardSmallImageFile=wizard_small_100.bmp,wizard_small_200.bmp

; Output
OutputDir=installer
OutputBaseFilename=MangroveTool_Setup_v{#AppVersion}
Compression=lzma2/max
SolidCompression=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
; Everything PyInstaller built (the .exe + _internal folder)
Source: "dist\MangroveTool\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppPublisher}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autoprograms}\{#AppPublisher}\User guide (README)"; Filename: "{app}\README.md"
Name: "{autoprograms}\{#AppPublisher}\Uninstall {#AppShortName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName} now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
