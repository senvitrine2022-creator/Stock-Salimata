; Installateur StockSalimata (Inno Setup 6) - compilé automatiquement par GitHub Actions
; Compilation locale : iscc /DMyAppVersion=1.4.0 installer.iss   (après build_exe.bat)
#ifndef MyAppVersion
  #define MyAppVersion "1.4.0"
#endif
#define MyAppName "StockSalimata"
#define MyAppPublisher "Ya2 Prod"
#define MyAppExe "StockSalimata.exe"

[Setup]
AppId={{6A1C3F52-8D7E-4B9A-9E0F-5A2D6B7C8E14}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://senvitrine2022-creator.github.io/Stock-Salimata/
AppSupportURL=https://wa.me/221777606588
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=StockSalimata_Setup_{#MyAppVersion}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#MyAppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer une icône sur le Bureau"; GroupDescription: "Icônes :"

[Files]
Source: "dist\StockSalimata\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{group}\Désinstaller {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Lancer {#MyAppName}"; Flags: nowait postinstall skipifsilent

; Les données (base, factures, sauvegardes) ne sont JAMAIS supprimées à la désinstallation :
; %LOCALAPPDATA%\StockSalimata et Documents\StockSalimata restent en place.
