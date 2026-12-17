; Inno Setup script for 李渡街道农村公路整治方案智能编制系统 (LiDu RoadPlan)
; Build with:  python build_exe.py      (runs PyInstaller, then this script)
; or manually: ISCC.exe installer\LiDuRoadPlan.iss   (after PyInstaller has produced dist\LiDuRoadPlan)

#define AppName      "李渡路政整治方案编制系统"
#define AppFullName  "李渡街道农村公路整治方案智能编制系统"
#define AppVersion   "2.1.0"
#define AppPublisher "misslsf"
#define AppExeName   "LiDuRoadPlan.exe"
#define SrcDir       "..\dist\LiDuRoadPlan"

[Setup]
AppId={{8C3E6B1A-5F2D-4C8E-9A71-3D0B6E2F4A19}
AppName={#AppFullName}
AppVersion={#AppVersion}
AppVerName={#AppFullName} V{#AppVersion}
AppPublisher={#AppPublisher}
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppFullName} 安装程序
VersionInfoProductName={#AppFullName}
VersionInfoCompany={#AppPublisher}
VersionInfoCopyright=Copyright (C) 2026 {#AppPublisher}
AppCopyright=Copyright (C) 2026 {#AppPublisher}
AppComments=开发者：{#AppPublisher}
; Per-user install by default (no administrator rights needed); the first page lets the user
; switch to "install for all users" (asks for admin) when installing into Program Files.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
DefaultDirName={autopf}\LiDuRoadPlan
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Always show the "select destination folder" page so the user decides where to install.
DisableDirPage=no
UsePreviousAppDir=yes
AppendDefaultDirName=yes
DisableWelcomePage=no
DisableReadyPage=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\installer_output
OutputBaseFilename=李渡路政整治编制系统_安装包_v{#AppVersion}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppFullName}
WizardStyle=modern
WizardSizePercent=110
WizardImageFile=wizard_large.bmp,wizard_large@2x.bmp
WizardSmallImageFile=wizard_small.bmp,wizard_small@2x.bmp
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=no

[Languages]
Name: "chs"; MessagesFile: "compiler:Default.isl,ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SrcDir}\{#AppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SrcDir}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Remove files from a previous version so stale modules never linger after an upgrade.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"; Comment: "{#AppFullName}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"; Comment: "{#AppFullName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
// V2.1：覆盖安装/升级前，先把已有的项目数据库完整复制一份（程序首次启动时还会再做一次一致性备份）。
// 安装程序本身从不删除或改写 %LOCALAPPDATA%\LiDuRoadPlan 中的项目、照片和导出文件。
procedure BackupUserData();
var
  DataDir, BakDir, Stamp: String;
begin
  DataDir := ExpandConstant('{localappdata}\LiDuRoadPlan');
  if not FileExists(DataDir + '\lidu_roadplan.db') then
    exit;
  BakDir := DataDir + '\backups';
  ForceDirectories(BakDir);
  Stamp := GetDateTimeString('yyyymmdd_hhnnss', '-', '-');
  FileCopy(DataDir + '\lidu_roadplan.db', BakDir + '\安装前自动备份_' + Stamp + '.db', False);
  if FileExists(DataDir + '\lidu_roadplan.db-wal') then
    FileCopy(DataDir + '\lidu_roadplan.db-wal', BakDir + '\安装前自动备份_' + Stamp + '.db-wal', False);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    BackupUserData();
end;

// 用户数据（项目、照片、导出的 Word）保存在 %LOCALAPPDATA%\LiDuRoadPlan，
// 卸载时默认保留，询问用户后才删除。
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\LiDuRoadPlan');
    if DirExists(DataDir) and not UninstallSilent then
    begin
      if MsgBox('是否同时删除本机保存的项目数据？' + #13#10 + #13#10 +
                '包括：所有整治项目、现场照片、价格库、已导出的 Word/PDF 文件。' + #13#10 +
                '数据位置：' + DataDir + #13#10 + #13#10 +
                '如果以后还会重新安装使用，建议选择“否”保留数据。',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;
