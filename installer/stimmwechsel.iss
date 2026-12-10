#ifndef AppVersion
#define AppVersion "1.0.0"
#endif

[Setup]
AppId={{B7A2C1D4-5E6F-4A8B-9C3D-2F1E0A9B8C7D}
AppName=Stimmwechsel
AppVersion={#AppVersion}
AppPublisher=Seissler Design
DefaultDirName={localappdata}\Programs\Stimmwechsel
DefaultGroupName=Stimmwechsel
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\Output
OutputBaseFilename=Stimmwechsel-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
#if FileExists(CompilerPath + "Languages\German.isl")
Name: "german"; MessagesFile: "compiler:Languages\German.isl"
#else
Name: "english"; MessagesFile: "compiler:Default.isl"
#endif

[Dirs]
Name: "C:\StimmwechselDaten"; Flags: uninsneveruninstall

[Files]
Source: "uv.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "start.vbs"; DestDir: "{app}"; Flags: ignoreversion
Source: "start.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "prepare.vbs"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autodesktop}\Stimmwechsel"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\start.vbs"""; WorkingDir: "{app}"
Name: "{autoprograms}\Stimmwechsel"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\start.vbs"""; WorkingDir: "{app}"

[Run]
Filename: "{sys}\wscript.exe"; Parameters: """{app}\prepare.vbs"""; StatusMsg: "Python wird bereitgestellt (etwa 1 Minute) ..."; Flags: runhidden waituntilterminated
Filename: "{sys}\wscript.exe"; Parameters: """{app}\start.vbs"""; Description: "Stimmwechsel jetzt starten (richtet sich beim ersten Start selbst ein)"; Flags: postinstall nowait skipifsilent
