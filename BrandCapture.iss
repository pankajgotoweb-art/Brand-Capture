#ifndef MyAppVersion
#define MyAppVersion "1.0.0"
#endif
#ifndef MyAppNumericVersion
#define MyAppNumericVersion "1.0.0.0"
#endif
#define MyAppName "Brand Capture"
#define MyAppPublisher "eComSARAL"
#define MyAppExeName "Brand Capture.exe"

[Setup]
AppId={{B5ACEBCB-1552-4202-B39D-CA0209A7BC3C}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
VersionInfoVersion={#MyAppNumericVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://www.ecomsaral.in
AppSupportURL=https://www.ecomsaral.in
AppUpdatesURL=https://www.ecomsaral.in
AppSupportPhone=+91 9560862028
AppContact=cs@ecomsaral.in
AppCopyright=Copyright (C) 2026 eComSARAL
DefaultDirName={localappdata}\Programs\Brand Capture
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
WizardStyle=modern
SetupIconFile=assets\app_icon.ico
WizardImageFile=assets\installer\wizard_large.bmp
WizardSmallImageFile=assets\installer\wizard_small.bmp
VersionInfoCompany=eComSARAL
VersionInfoDescription=Brand Capture Setup
VersionInfoProductName=Brand Capture
VersionInfoCopyright=Copyright (C) 2026 eComSARAL
UninstallDisplayIcon={app}\{#MyAppExeName}
OutputDir=dist\installer
OutputBaseFilename=BrandCapture_Setup
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
Uninstallable=yes

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer.%n%nBrand Capture is built and supported by eComSARAL - Your E-commerce Experts.%n%nTechnical Support: +91 9560862028%nEmail: cs@ecomsaral.in%n%nIt is recommended that you close all other applications before continuing.

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Dirs]
; User data (settings, SeleniumBase downloaded_files/chromedriver) survives uninstall and upgrades.
Name: "{localappdata}\BrandCapture"; Flags: uninsneveruninstall

[Files]
Source: "dist\app\Brand Capture\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch Brand Capture"; Flags: postinstall nowait skipifsilent
; After a silent auto-update the wizard is hidden, so relaunch the app automatically.
Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Flags: nowait; Check: WizardSilent
