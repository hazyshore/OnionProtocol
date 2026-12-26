#ifndef ReleaseVersion
  #define ReleaseVersion "3.0.0"
#endif
#ifndef DisplayVersion
  #define DisplayVersion "3.0.0-dev"
#endif
#ifndef StageDir
  #define StageDir "..\dist\onionprotocol-v3-native"
#endif

[Setup]
AppId={{7B0D426E-5E3B-4723-ABBA-7C66E41C66CE}
AppName=洋葱协议 V3
AppVersion={#DisplayVersion}
AppPublisher=朦胧の彼岸
DefaultDirName={localappdata}\Programs\OnionProtocol.V3
DefaultGroupName=洋葱协议 V3
OutputDir=.
OutputBaseFilename=OnionProtocol.V3.Setup-{#DisplayVersion}
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\OnionProtocol.V3.exe
VersionInfoVersion={#ReleaseVersion}
VersionInfoTextVersion={#DisplayVersion}
VersionInfoProductTextVersion={#DisplayVersion}
VersionInfoProductName=OnionProtocol V3
#ifdef DistributionID
VersionInfoDescription=OnionProtocol V3 Setup ({#DistributionID})
#endif
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
Uninstallable=not PortableUpdate
CreateUninstallRegKey=not PortableUpdate
UsePreviousAppDir=not PortableUpdate
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "{#StageDir}\notices\*"; DestDir: "{app}\notices"; Flags: ignoreversion recursesubdirs
#ifdef IncludePreviewGuide
Source: "{#StageDir}\预览说明.txt"; DestDir: "{app}"; Flags: ignoreversion
#endif
#ifdef PreviewRuntime
Source: "{#PreviewRuntime}\*"; DestDir: "{app}\unity-preview"; Flags: ignoreversion recursesubdirs
#endif
Source: "{#StageDir}\OnionProtocol.V3.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#StageDir}\tools\7zip\*"; DestDir: "{app}\tools\7zip"; Flags: ignoreversion recursesubdirs
Source: "{#StageDir}\tools\aria2\*"; DestDir: "{app}\tools\aria2"; Flags: ignoreversion recursesubdirs
Source: "{#StageDir}\tools\monotorrent\*"; DestDir: "{app}\tools\monotorrent"; Flags: ignoreversion recursesubdirs
Source: "{#StageDir}\tools\plugin_metadata\*"; DestDir: "{app}\tools\plugin_metadata"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{group}\洋葱协议 V3"; Filename: "{app}\OnionProtocol.V3.exe"; Check: not PortableUpdate
Name: "{autodesktop}\洋葱协议 V3"; Filename: "{app}\OnionProtocol.V3.exe"; Tasks: desktopicon; Check: not PortableUpdate

[Run]
Filename: "{app}\OnionProtocol.V3.exe"; Description: "{cm:LaunchProgram,洋葱协议 V3}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\OnionProtocol.V3.exe"; Flags: nowait skipifnotsilent; Check: RestartAfterUpdate

[Code]
function IsAppUpdate: Boolean;
begin
  Result := ExpandConstant('{param:OPUPDATE|0}') = '1';
end;

function PortableUpdate: Boolean;
begin
  Result := IsAppUpdate and (ExpandConstant('{param:OPPORTABLE|0}') = '1');
end;

function RestartAfterUpdate: Boolean;
begin
  Result := IsAppUpdate and (ExpandConstant('{param:OPRESTART|0}') = '1');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Target: String;
  I: Integer;
  Existing: TFileStream;
begin
  Result := '';
  if not IsAppUpdate then exit;
  Target := ExpandConstant('{app}\OnionProtocol.V3.exe');
  if not FileExists(Target) then begin
    Result := '找不到原程序，请重新安装洋葱协议 V3。';
    exit;
  end;
  for I := 1 to 100 do begin
    try
      Existing := TFileStream.Create(Target, fmOpenReadWrite or fmShareExclusive);
      Existing.Free;
      exit;
    except
      Sleep(200);
    end;
  end;
  Result := '请退出洋葱协议 V3 后重试。';
end;
