; Inno Setup Script for Dikte (Windows 10/11)
#ifndef AppVersion
  #define AppVersion "1.1.0"
#endif

[Setup]
AppId={{8F3B7E42-6D1C-4A9E-9B51-2C4E8A7F1D03}
AppName=Dikte
AppVersion={#AppVersion}
AppVerName=Dikte v{#AppVersion}
AppPublisher=Dikte
AppPublisherURL=https://github.com/roiscikk/dikte
AppSupportURL=https://github.com/roiscikk/dikte/issues
AppUpdatesURL=https://github.com/roiscikk/dikte/releases
DefaultDirName={localappdata}\Programs\Dikte
DefaultGroupName=Dikte
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Dikte_Setup_v{#AppVersion}
SetupIconFile=..\assets\dikte.ico
UninstallDisplayIcon={app}\Dikte.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startup"; Description: "Start Dikte automatically with Windows / Windows açıldığında otomatik başlat"; GroupDescription: "Startup"

[Files]
Source: "..\dist\Dikte.dist\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\config.example.json"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Dikte"; Filename: "{app}\Dikte.exe"
Name: "{group}\Uninstall Dikte"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Dikte"; Filename: "{app}\Dikte.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Dikte"; ValueData: """{app}\Dikte.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\Dikte.exe"; Description: "{cm:LaunchProgram,Dikte}"; Flags: nowait shellexec postinstall skipifsilent
; Detached launch after silent install/auto-update so CMD/PowerShell exits immediately!
Filename: "{app}\Dikte.exe"; Flags: nowait shellexec skipifnotsilent
