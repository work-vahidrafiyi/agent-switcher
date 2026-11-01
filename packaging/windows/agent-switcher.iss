#define MyAppName "Agent Switcher"
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
AppId={{A3EE8C21-3D86-4BC4-91DB-C63448254780}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=Agent Switcher contributors
DefaultDirName={localappdata}\Programs\Agent Switcher
DefaultGroupName=Agent Switcher
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\release
OutputBaseFilename=agent-switcher-setup-windows-x86_64
SetupIconFile=..\..\src\agent_switcher\gui\assets\agent-switcher.ico
UninstallDisplayIcon={app}\agent-switcher.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "..\..\dist\agent-switcher.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Agent Switcher"; Filename: "{app}\agent-switcher.exe"
Name: "{autodesktop}\Agent Switcher"; Filename: "{app}\agent-switcher.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\agent-switcher.exe"; Description: "Launch Agent Switcher"; Flags: nowait postinstall skipifsilent
