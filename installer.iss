[Setup]
AppName=CinemaOLED Player
AppVersion=1.1.3
AppPublisher=Arun Charak
DefaultDirName={autopf}\CinemaOLED
DefaultGroupName=CinemaOLED Player
OutputDir=Output
OutputBaseFilename=Setup_CinemaOLED
Compression=lzma2
SolidCompression=yes
ChangesAssociations=yes
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
Source: "dist\CinemaOLED\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\CinemaOLED Player"; Filename: "{app}\CinemaOLED.exe"
Name: "{autodesktop}\CinemaOLED Player"; Filename: "{app}\CinemaOLED.exe"

[Registry]
; Register CinemaOLED as a Windows Video Player (enables Stremio External Player & Default Apps detection)
Root: HKLM; Subkey: "SOFTWARE\RegisteredApplications"; ValueType: string; ValueName: "CinemaOLED Player"; ValueData: "SOFTWARE\Clients\Media\CinemaOLED\Capabilities"; Flags: uninsdeletevalue
Root: HKLM; Subkey: "SOFTWARE\Clients\Media\CinemaOLED\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "CinemaOLED Player"; Flags: uninsdeletekey
Root: HKLM; Subkey: "SOFTWARE\Clients\Media\CinemaOLED\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Hardware-accelerated Dolby Vision, HDR10+, and Dolby Atmos Bitstream Player"; Flags: uninsdeletekey
Root: HKLM; Subkey: "SOFTWARE\Clients\Media\CinemaOLED\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mkv"; ValueData: "CinemaOLED.Video"; Flags: uninsdeletekey
Root: HKLM; Subkey: "SOFTWARE\Clients\Media\CinemaOLED\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mp4"; ValueData: "CinemaOLED.Video"; Flags: uninsdeletekey
Root: HKLM; Subkey: "SOFTWARE\Clients\Media\CinemaOLED\Capabilities\FileAssociations"; ValueType: string; ValueName: ".m2ts"; ValueData: "CinemaOLED.Video"; Flags: uninsdeletekey
Root: HKLM; Subkey: "SOFTWARE\Clients\Media\CinemaOLED\Capabilities\URLAssociations"; ValueType: string; ValueName: "http"; ValueData: "CinemaOLED.Video"; Flags: uninsdeletekey
Root: HKLM; Subkey: "SOFTWARE\Clients\Media\CinemaOLED\Capabilities\URLAssociations"; ValueType: string; ValueName: "https"; ValueData: "CinemaOLED.Video"; Flags: uninsdeletekey

; ProgID for Open With & Double-Click Playback
Root: HKCR; Subkey: "CinemaOLED.Video"; ValueType: string; ValueName: ""; ValueData: "CinemaOLED Video File"; Flags: uninsdeletekey
Root: HKCR; Subkey: "CinemaOLED.Video\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\CinemaOLED.exe"" ""%1"""; Flags: uninsdeletekey
Root: HKCR; Subkey: ".mkv\OpenWithProgids"; ValueType: string; ValueName: "CinemaOLED.Video"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCR; Subkey: ".mp4\OpenWithProgids"; ValueType: string; ValueName: "CinemaOLED.Video"; ValueData: ""; Flags: uninsdeletevalue

[Run]
Filename: "{app}\CinemaOLED.exe"; Description: "Launch CinemaOLED Player"; Flags: nowait postinstall skipifsilent