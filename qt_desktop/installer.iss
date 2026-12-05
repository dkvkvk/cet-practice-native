#ifndef BundleDir
  #define BundleDir "dist\CETPractice"
#endif
#ifndef InstallerOut
  #define InstallerOut "installer"
#endif
#define ProductName "素笺研习 · Verba Folio"
#define ProductVersion "3.2.0"

[Setup]
AppId={{7D267019-C64B-4C6B-ABB7-1AF8DDBFFC3E}
AppName={#ProductName}
AppVersion={#ProductVersion}
AppPublisher=Verba Folio · CET Practice Desktop
AppPublisherURL=https://github.com/dkvkvk/cet-practice-native
DefaultDirName={localappdata}\Programs\CET Practice
DefaultGroupName={#ProductName}
UninstallDisplayIcon={app}\CETPractice.exe
OutputDir={#InstallerOut}
OutputBaseFilename=CET-Practice-Setup-{#ProductVersion}-win-x64
SetupIconFile=assets\app.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
WizardImageFile=assets\setup-hero.png
WizardSmallImageFile=assets\setup-icon.png
DisableWelcomePage=no
UsePreviousAppDir=yes
DisableDirPage=auto
DirExistsWarning=no
CloseApplications=force

[Languages]
Name: "chinese"; MessagesFile: "compiler:Default.isl,ChineseLite.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{group}\英语研习室.lnk"
Type: files; Name: "{autodesktop}\英语研习室.lnk"

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\素笺研习"; Filename: "{app}\CETPractice.exe"
Name: "{autodesktop}\素笺研习"; Filename: "{app}\CETPractice.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\CETPractice.exe"; Description: "{cm:LaunchProgram,{#StringChange(ProductName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
