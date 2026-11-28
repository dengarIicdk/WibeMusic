; WibeMusic desktop installer. Built by build-installer.ps1 (passes /DStageDir, /DRoot and /DAppVersion).
#define AppName "WibeMusic"
; build-installer.ps1 passes /DAppVersion from the root VERSION file
#ifndef AppVersion
  #define AppVersion "0.4.3"
#endif

[Setup]
AppId={{6F1B8D2A-3C4E-4A9B-8E7D-2B5C9A0F1E34}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=WibeMusic
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputBaseFilename=WibeMusic-Setup
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline
UninstallDisplayIcon={app}\python\python.exe
SetupIconFile=wibemusic.ico
; the app may be running while the installer replaces it: ask it to close instead of failing on a busy file
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать значок на рабочем столе"; GroupDescription: "Дополнительно:"
Name: "autostart"; Description: "Запускать WibeMusic при входе в Windows"; GroupDescription: "Дополнительно:"

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; A click starts the desktop shell: it has its own window (no stray browser tabs), starts the services itself and
; opens the app in that window. The browser variant stays as a second entry for a machine where the shell fails.
Name: "{group}\{#AppName}"; Filename: "{app}\shell\win-unpacked\{#AppName}.exe"; WorkingDir: "{app}\shell\win-unpacked"
Name: "{group}\{#AppName} в браузере"; Filename: "{app}\python\python.exe"; Parameters: """{app}\launcher.py"""; WorkingDir: "{app}"
Name: "{group}\Остановить {#AppName}"; Filename: "{app}\python\python.exe"; Parameters: """{app}\launcher.py"" --stop"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\shell\win-unpacked\{#AppName}.exe"; WorkingDir: "{app}\shell\win-unpacked"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "WibeMusic"; ValueData: """{app}\shell\win-unpacked\WibeMusic.exe"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\shell\win-unpacked\{#AppName}.exe"; Description: "Запустить {#AppName}"; Flags: nowait postinstall skipifsilent
; «С телефона» works without a manual firewall dialog: TCP 8080 (веб-интерфейс) и UDP 8099 (телефон находит
; сервер сам, без ввода адреса) — только для частных сетей (Private profile)
Filename: "netsh"; Parameters: "advfirewall firewall add rule name=""WibeMusic Hub"" dir=in action=allow protocol=TCP localport=8080 profile=private"; Flags: runhidden
Filename: "netsh"; Parameters: "advfirewall firewall add rule name=""WibeMusic Discovery"" dir=in action=allow protocol=UDP localport=8099 profile=private"; Flags: runhidden

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: """{app}\launcher.py"" --stop"; Flags: runhidden; RunOnceId: "StopWibeMusic"
Filename: "netsh"; Parameters: "advfirewall firewall delete rule name=""WibeMusic Hub"""; Flags: runhidden; RunOnceId: "DeleteFirewallRule"
Filename: "netsh"; Parameters: "advfirewall firewall delete rule name=""WibeMusic Discovery"""; Flags: runhidden; RunOnceId: "DeleteDiscoveryFirewallRule"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\hub\.venv"

[Code]
var
  RemoveData: Boolean;

{ The app holds its own files: stop the services before the installer replaces them. }
procedure StopServices();
var
  ResultCode: Integer;
begin
  if FileExists(ExpandConstant('{app}\python\python.exe')) then
    Exec(ExpandConstant('{app}\python\python.exe'),
         '"' + ExpandConstant('{app}\launcher.py') + '" --stop',
         ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

{ Деинсталлятор не знает констант профиля (userprofile, localappdata): ExpandConstant падает на них с
  ошибкой Unknown constant — проверено на Inno 6, стадия usUninstall. Пути берём из окружения: GetEnv
  в деинсталляторе работает. }
function ProfileDir(): String;
begin
  Result := GetEnv('USERPROFILE');
  if Result = '' then Result := ExpandConstant('{sd}' + #92 + 'Users' + #92 + 'Default');
end;

function DataDir(): String;
begin
  Result := GetEnv('LOCALAPPDATA');
  if Result = '' then Result := ProfileDir() + #92 + 'AppData' + #92 + 'Local';
end;

function MusicDir(): String;
begin
  Result := ProfileDir() + #92 + 'Music' + #92 + 'WibeMusic';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopServices();
  Result := '';
end;

{ Music, databases and settings are not the installer's files: ask once, default «Нет». }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    StopServices();
    if MsgBox('Удалить также музыку, базы и настройки?' + #13#10 +
              'Музыка: ' + MusicDir() + #13#10 +
              'Данные: ' + DataDir() + #92 + 'WibeMusic' + #13#10#13#10 +
              '«Нет» — файлы останутся, и после установки всё вернётся.',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      RemoveData := True;
  end;
  if (CurUninstallStep = usPostUninstall) and RemoveData then
  begin
    DelTree(MusicDir(), True, True, True);
    DelTree(DataDir() + #92 + 'WibeMusic', True, True, True);
  end;
end;
