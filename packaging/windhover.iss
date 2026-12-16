; The installer (v0.74.0, docs/installer.md). Built by tools\build_installer.bat:
;   ISCC /DGenDir=<folder with defines.iss and entries.iss> /DDistDir=<PyInstaller's folder>
;        /DOutDir=<output folder> packaging\windhover.iss
; Per user, no admin rights: %LOCALAPPDATA%\Programs\<AppName>. The userdata folder
; (%LOCALAPPDATA%\<AppName>) is never part of the install: it is kept on uninstall unless
; the user chooses to delete it (a silent uninstall always keeps it).

#include AddBackslash(GenDir) + "defines.iss"

[Setup]
AppId={{02AFA9D0-2C58-4D40-9375-44E55F60ED7F}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=The {#AppName} contributors
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
DefaultDirName={localappdata}\Programs\{#AppName}
; always the app's own folder (review D-2: a chosen folder was deleted whole on uninstall);
; /DIR= on the command line still works (the round trip)
UsePreviousAppDir=no
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename={#AppName}-{#AppVersion}-setup
SetupIconFile=..\src\windhover\ui\assets\windhover.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; the wizard's pictures in the Gold theme, one per display scaling (100 % to 200 %) at the exact
; size Inno Setup 6.6+ uses, so it picks one and never scales (v0.79.25); made by
; tools\logo\installer_images.py, never edited by hand
WizardImageFile=images\wizard-202x386.png,images\wizard-269x515.png,images\wizard-336x643.png,images\wizard-403x772.png,images\wizard-430x824.png
WizardSmallImageFile=images\wizard-small-58.png,images\wizard-small-77.png,images\wizard-small-97.png,images\wizard-small-116.png,images\wizard-small-124.png
CloseApplications=no
RestartApplications=no
SetupLogging=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; an upgrade replaces the program's files completely (nothing of an older version stays)
Type: filesandordirs; Name: "{app}\_internal"
; the browser extension's folder (1.0.1.13): replaced whole, Chrome keeps its path
Type: filesandordirs; Name: "{app}\browser-extension"

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppName}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent
; after an update started from the app (/UPDATE=1): the app starts again
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: IsUpdate

[UninstallDelete]
; only the app's own bundle folder, for anything left in it; Inno removes the files it
; installed itself and the folder when it is empty, never other files (review D-2)
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\browser-extension"

[Code]
function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

function DataDir: String;
begin
  Result := ExpandConstant('{localappdata}\{#AppName}');
end;

function ContainsPath(const Data, Folder: String): Boolean;
begin
  Result := (Folder <> '') and (Pos(Lowercase(RemoveBackslash(Folder)), Lowercase(Data)) > 0);
end;

procedure RemoveValueIfOurs(const Key, Name, AppDir, DataDir: String);
var
  Data: String;
begin
  if RegQueryStringValue(HKCU, Key, Name, Data) then
    if ContainsPath(Data, AppDir) or ContainsPath(Data, DataDir) then
    begin
      if RegDeleteValue(HKCU, Key, Name) then
        Log('Removed HKCU\' + Key + '\' + Name)
      else
        Log('Could not remove HKCU\' + Key + '\' + Name);
    end
    else
      Log('Kept HKCU\' + Key + '\' + Name + ' (not ours: ' + Data + ')');
end;

procedure RemoveKeyIfOurs(const Key, AppDir, DataDir: String);
var
  Data: String;
begin
  if RegQueryStringValue(HKCU, Key, '', Data) then
    if ContainsPath(Data, AppDir) or ContainsPath(Data, DataDir) then
    begin
      RegDeleteKeyIncludingSubkeys(HKCU, Key);
      Log('Removed HKCU\' + Key);
    end;
end;

#include AddBackslash(GenDir) + "entries.iss"

{ The browser extension's native host (Exe --browser-host, started by Chrome or Edge, not
  by the app) ends by itself when the named stop event is set (1.0.1.40, the audit of
  2026-12-16, finding 4; src/windhover/browser/stop.py), and one started while it is set
  ends at once. Setup and the uninstaller set it before closing the app and hold it until
  they end (Windows closes the handle with the process), so no host can start from the
  files being replaced or removed. The name follows local_pipe.SERVER_NAME:
  <AppName>-<user as Python's getpass.getuser() finds it>. }
function CreateEventW(Attributes: Cardinal; ManualReset, InitialState: BOOL;
  Name: String): THandle; external 'CreateEventW@kernel32.dll stdcall';
function SetEvent(Event: THandle): BOOL; external 'SetEvent@kernel32.dll stdcall';

var
  BrowserHostsStop: THandle;

function PipeUser: String;
begin
  Result := GetEnv('LOGNAME');
  if Result = '' then Result := GetEnv('USER');
  if Result = '' then Result := GetEnv('LNAME');
  if Result = '' then Result := GetEnv('USERNAME');
end;

procedure StopBrowserHosts;
begin
  if BrowserHostsStop = 0 then
    BrowserHostsStop := CreateEventW(0, True, True,
      'Local\{#AppName}-' + PipeUser + '-browser-host-stop');
  if BrowserHostsStop <> 0 then
  begin
    SetEvent(BrowserHostsStop);
    Log('Browser extension hosts asked to end (held until the end of Setup).');
  end
  else
    Log('The browser hosts'' stop event could not be made.');
end;

{ Closes a running copy of Exe cleanly (Exe --quit: the app's own quit, which ends its
  keyboard helper and PoB worker; since 1.0.1.40 also the browser extension's hosts, and a
  browser host that doesn't end by itself is ended: only that, never the app), then asks
  before ending anything from the program folder that didn't close. Silent: never ends
  anything (the default answer is No). }
function CloseApp(const Exe: String): Boolean;
var
  Code: Integer;
begin
  Result := True;
  StopBrowserHosts;
  if not FileExists(Exe) then
    Exit;
  if not Exec(Exe, '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code) then
    Code := 1;
  if Code = 0 then
    Exit;
  Log('The app or one of its helpers did not close within 20 s.');
  if SuppressibleMsgBox('{#AppName} (or one of its helpers) is ' +
      'still running and did not close.' + #13#10#13#10 + 'End it now? Unsaved changes of ' +
      'the last seconds may be lost. No cancels.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2,
      IDNO) <> IDYES then
  begin
    Result := False;
    Exit;
  end;
  if not Exec(Exe, '--end-all', '', SW_HIDE, ewWaitUntilTerminated, Code) then
    Code := 1;
  Result := Code = 0;
  if not Result then
    SuppressibleMsgBox('{#AppName} could not be ended. Quit it from the tray icon and try ' +
      'again.', mbError, MB_OK, IDOK);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not CloseApp(ExpandConstant('{app}\{#AppExe}')) then
    Result := '{#AppName} is still running. Quit it from the tray icon and run Setup again.';
end;

function InitializeUninstall: Boolean;
begin
  Result := CloseApp(ExpandConstant('{app}\{#AppExe}'));
  if not Result then
    Log('Uninstall cancelled: the app is still running.');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Labels: TArrayOfString;
begin
  if CurUninstallStep = usUninstall then
    RemoveAppEntries(ExpandConstant('{app}'), DataDir)
  else if (CurUninstallStep = usPostUninstall) and DirExists(DataDir) then
  begin
    if UninstallSilent then
    begin
      Log('Silent uninstall: userdata kept in ' + DataDir);
      Exit;
    end;
    SetArrayLength(Labels, 2);
    Labels[0] := 'Keep my data';
    Labels[1] := 'Delete my data';
    if TaskDialogMsgBox('Keep your {#AppName} data?',
        'Your runs, loot, settings and caches are in ' + DataDir + '. If you keep them, ' +
        'a later install picks them up again.', mbConfirmation, MB_YESNO, Labels, 0) = IDNO then
    begin
      if DelTree(DataDir, True, True, True) then
        Log('Userdata deleted: ' + DataDir)
      else
        Log('Userdata could not be deleted completely: ' + DataDir);
    end
    else
      Log('Userdata kept: ' + DataDir);
  end;
end;
