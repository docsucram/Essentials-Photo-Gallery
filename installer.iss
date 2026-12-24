; Script generated for Inno Setup 6
; Essentials Photo Gallery (PhotoGallery64) Windows x64 Installer

#define MyAppName "Essentials Photo Gallery"
#define MyAppVersion "0.44.0"
#define MyAppPublisher "Essentials Software"
#define MyAppURL "https://github.com/docsucram/Essentials-Photo-Gallery"
#define MyAppExeName "EssentialsPhotoGallery.exe"

[Setup]
; App identification
AppId={{9F84D42B-35EA-4682-A62E-2A4BF10B39F1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; Architecture: 64-bit Windows only
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=dist_installer
OutputBaseFilename=EssentialsPhotoGallery_Setup_x64
SetupIconFile=resources\icons\essentials_photo_gallery.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
AppMutex=EssentialsPhotoGallery_Mutex
CloseApplications=yes
RestartApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "openwith"; Description: "Add to Windows 'Open with' menu for image files"; GroupDescription: "Windows Integration:"; Flags: checkedonce

[InstallDelete]
; Clean out previous PyInstaller runtime and assets before installing to prevent stale packages/DLLs
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\models"
Type: filesandordirs; Name: "{app}\resources"

[Files]
; Main application binaries and dependencies from PyInstaller dist
Source: "dist\EssentialsPhotoGallery\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Application icon
Source: "resources\icons\essentials_photo_gallery.ico"; DestDir: "{app}\resources\icons"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\resources\icons\essentials_photo_gallery.ico"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\resources\icons\essentials_photo_gallery.ico"; Tasks: desktopicon

[Registry]
; App Paths registration for Windows Run dialog (Win+R -> EssentialsPhotoGallery.exe)
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\{#MyAppExeName}"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\{#MyAppExeName}"; ValueType: string; ValueName: "Path"; ValueData: "{app}"; Flags: uninsdeletekey

; Non-intrusive Windows 'Open with' & Default Apps opt-in registration (never hijacks UserChoice defaults)
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#MyAppName}"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\resources\icons\essentials_photo_gallery.ico,0"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Flags: uninsdeletekey; Tasks: openwith

; Supported image & RAW extensions for Windows 'Open with'
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".jpg"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".jpeg"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".jfif"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".png"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".bmp"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".gif"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".webp"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".tif"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".tiff"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".heic"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".heif"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".avif"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".jxl"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".jxr"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".wdp"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".hdp"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".dng"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".raf"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".cr2"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".cr3"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".crw"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".nef"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".nrw"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".arw"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".sr2"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".srf"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".orf"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".ori"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".rw2"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".rwl"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".gpr"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".mrw"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".x3f"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".3fr"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith

; ProgID + RegisteredApplications so users can optionally pick Essentials Photo Gallery in Windows Settings -> Default apps
Root: HKCU; Subkey: "Software\Classes\EssentialsPhotoGallery.Image"; ValueType: string; ValueName: ""; ValueData: "Essentials Photo Gallery Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\EssentialsPhotoGallery.Image\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\resources\icons\essentials_photo_gallery.ico,0"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\EssentialsPhotoGallery.Image\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Flags: uninsdeletekey; Tasks: openwith

Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#MyAppName}"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Fast local photo gallery, organizer, and RAW viewer"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jpg"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jpeg"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jfif"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".png"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".bmp"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".gif"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".webp"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".tif"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".tiff"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".heic"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".heif"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".avif"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jxl"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jxr"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".wdp"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".hdp"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".dng"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".raf"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".cr2"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".cr3"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".crw"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".nef"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".nrw"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".arw"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".sr2"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".srf"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".orf"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".ori"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".rw2"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".rwl"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".gpr"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mrw"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".x3f"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\EssentialsPhotoGallery\Capabilities\FileAssociations"; ValueType: string; ValueName: ".3fr"; ValueData: "EssentialsPhotoGallery.Image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "EssentialsPhotoGallery"; ValueData: "Software\EssentialsPhotoGallery\Capabilities"; Flags: uninsdeletevalue; Tasks: openwith

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
  LegacyDataDir: String;
begin
  if (CurUninstallStep = usPostUninstall) and (not UninstallSilent) then
  begin
    DataDir := ExpandConstant('{localappdata}\EssentialsPhotoGallery');
    LegacyDataDir := ExpandConstant('{localappdata}\PhotoGallery');
    if DirExists(DataDir) or DirExists(LegacyDataDir) then
    begin
      if MsgBox(
        'Do you also want to remove your local photo catalog database, cached thumbnails, and downloaded AI/OCR add-ons?' + #13#10 + #13#10 +
        'Location: ' + DataDir + #13#10 + #13#10 +
        '(Choose No if you plan to reinstall or upgrade later.)',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        if DirExists(DataDir) then
          DelTree(DataDir, True, True, True);
        if DirExists(LegacyDataDir) then
          DelTree(LegacyDataDir, True, True, True);
        RegDeleteKeyIncludingSubkeys(HKCU, 'Software\EssentialsPhotoGallery\EssentialsPhotoGallery');
        RegDeleteKeyIncludingSubkeys(HKCU, 'Software\PhotoGallery64');
      end;
    end;
  end;
end;
