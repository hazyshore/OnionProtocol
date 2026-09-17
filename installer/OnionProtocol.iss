#define MyAppName "OnionProtocol"
#define MyAppVersion "2.3.3 Alpha"
#define MyAppPublisher "朦胧の彼岸"
#define MyAppExeName "OnionProtocol.exe"
#define MyDistDir "..\dist\v2-nuitka\main.dist"

[Setup]
AppId={{9f0a18d0-96ac-4ac6-8bd4-8f836f3e0244}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
UsePreviousAppDir=no
DisableDirPage=no
DisableProgramGroupPage=yes
OutputDir=..\installer
OutputBaseFilename=OnionProtocol_Setup 2.3.3-alpha
SetupIconFile=..\icon.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#MyDistDir}\*"; DestDir: "{app}"; Excludes: "OnionProtocol_config.json,OnionProtocol_config.json.*,main.dist.rar"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\third_party\7zip\*"; DestDir: "{app}\tools\7-Zip"; Flags: ignoreversion recursesubdirs createallsubdirs
#ifexist "..\third_party\winrar\WinRAR.exe"
Source: "..\third_party\winrar\*"; DestDir: "{app}\tools\WinRAR"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
#ifexist "..\third_party\monotorrent\OnionProtocol.MonoTorrentHost.exe"
Source: "..\third_party\monotorrent\*"; DestDir: "{app}\tools\monotorrent"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
#ifexist "..\third_party\plugin_metadata\OnionProtocol.PluginMetadataHost.exe"
Source: "..\third_party\plugin_metadata\*"; DestDir: "{app}\tools\plugin_metadata"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
