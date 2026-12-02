; Open this file with Inno Setup (jrsoftware.org) and press Compile. Run build.bat first.
[Setup]
AppName=Caja Verduleria
AppVersion=1.1
DefaultDirName={autopf}\Verduleria
DefaultGroupName=Verduleria
OutputDir=installer
OutputBaseFilename=Instalador_Verduleria
Compression=lzma
SolidCompression=yes
[Tasks]
Name: "autostart"; Description: "Iniciar con Windows"
[Files]
Source: "dist\Verduleria\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{autodesktop}\Caja Verduleria"; Filename: "{app}\Verduleria.exe"
Name: "{group}\Caja Verduleria"; Filename: "{app}\Verduleria.exe"
Name: "{autostartup}\Caja Verduleria"; Filename: "{app}\Verduleria.exe"; Tasks: autostart
[Run]
Filename: "{app}\Verduleria.exe"; Description: "Abrir ahora"; Flags: nowait postinstall skipifsilent
