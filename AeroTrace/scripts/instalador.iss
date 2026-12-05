[Setup]
AppName=AeroTrace
AppVersion=3.0.0
AppId=AeroTrace-Pesquisa-Geoespacial
DefaultDirName={localappdata}\Programs\AeroTrace
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\validacao-build\instalador
OutputBaseFilename=AeroTrace-3.0.0-Instalar-x64
Compression=lzma2/fast
SolidCompression=yes
SetupIconFile=..\assets\AeroTrace.ico
UninstallDisplayIcon={app}\AeroTrace.exe
[Languages]
Name: "br"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
[Files]
Source: "..\dist\AeroTrace\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
[Icons]
Name: "{autoprograms}\AeroTrace"; Filename: "{app}\AeroTrace.exe"
