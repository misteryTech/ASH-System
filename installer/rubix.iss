; Rubix System installer (Inno Setup 6). Built by installer\build_installer.py,
; which passes /DAppVersion, /DBuildDir and /DOutputDir.

#define AppName "Rubix System"
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8F3C2A51-6B7E-4D2F-9A41-2C7E5B1D9F30}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir={#OutputDir}
OutputBaseFilename=Rubix System Setup {#AppVersion}
SetupIconFile={#BuildDir}\app\rubix.ico
UninstallDisplayIcon={app}\rubix.ico
UninstallDisplayName={#AppName}
VersionInfoVersion={#AppVersion}
Compression=lzma2/max
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
MinVersion=10.0
CloseApplications=no
SetupLogging=yes

[Files]
Source: "{#BuildDir}\app\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
Name: "{commonappdata}\{#AppName}"
Name: "{commonappdata}\{#AppName}\media"
Name: "{commonappdata}\{#AppName}\logs"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I ""{app}\rubix_open.py"" login"; WorkingDir: "{app}"; IconFilename: "{app}\rubix.ico"; Comment: "Open {#AppName}"
Name: "{group}\Queue Display"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I ""{app}\rubix_open.py"" queue"; WorkingDir: "{app}"; IconFilename: "{app}\rubix.ico"; Comment: "Open the queue display board"
Name: "{group}\Customer Shop"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I ""{app}\rubix_open.py"" shop"; WorkingDir: "{app}"; IconFilename: "{app}\rubix.ico"; Comment: "Open the public Shop page"
Name: "{group}\Data and Logs Folder"; Filename: "{commonappdata}\{#AppName}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I ""{app}\rubix_open.py"" login"; WorkingDir: "{app}"; IconFilename: "{app}\rubix.ico"; Comment: "Open {#AppName}"

[Run]
Filename: "{code:LoginUrl}"; Description: "Open {#AppName} now"; Flags: postinstall shellexec nowait skipifsilent; Check: SetupSucceeded

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: "-I ""{app}\rubix_setup.py"" uninstall --data ""{commonappdata}\{#AppName}"""; WorkingDir: "{app}"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveServer"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Messages]
FinishedLabel=Setup has installed [name] on your computer. It runs in the background and starts by itself with Windows.%n%nOpen it from the desktop shortcut or the Start menu.

[Code]
var
  DbPage, SitePage, AdminPage: TInputQueryWizardPage;
  IsUpgrade, SetupOK: Boolean;
  SetupMessage: String;

function DataDir(): String;
begin
  Result := ExpandConstant('{commonappdata}\{#AppName}');
end;

{ SERVER_PORT from an existing .env, else the port typed in the wizard. }
function ServerPort(): String;
var
  Lines: TArrayOfString;
  I: Integer;
  S: String;
begin
  Result := '';
  if IsUpgrade and LoadStringsFromFile(DataDir() + '\.env', Lines) then
    for I := 0 to GetArrayLength(Lines) - 1 do
    begin
      S := Trim(Lines[I]);
      if Pos('SERVER_PORT=', S) = 1 then
      begin
        S := Copy(S, 13, Length(S));
        StringChangeEx(S, '"', '', True);
        Result := Trim(S);
      end;
    end;
  if Result = '' then
    Result := Trim(SitePage.Values[1]);
  if Result = '' then
    Result := '8080';
end;

function LoginUrl(Param: String): String;
begin
  Result := 'http://127.0.0.1:' + ServerPort() + '/login/';
end;

function SetupSucceeded(): Boolean;
begin
  Result := SetupOK;
end;

procedure InitializeWizard();
begin
  IsUpgrade := FileExists(DataDir() + '\.env');

  DbPage := CreateInputQueryPage(wpSelectDir, 'Database',
    'Connect to MySQL or MariaDB',
    'Enter the login of the MySQL or MariaDB server on this computer. The database is created if it does not exist yet.');
  DbPage.Add('Server address:', False);
  DbPage.Add('Port:', False);
  DbPage.Add('User name:', False);
  DbPage.Add('Password:', True);
  DbPage.Add('Database name:', False);
  DbPage.Values[0] := '127.0.0.1';
  DbPage.Values[1] := '3306';
  DbPage.Values[2] := 'root';
  DbPage.Values[4] := 'rubix_system';

  SitePage := CreateInputQueryPage(DbPage.ID, 'Store',
    'Store name and network',
    'Customers'' phones open the Shop at this computer''s network address and the web port.');
  SitePage.Add('Store name (you can change it later):', False);
  SitePage.Add('Web port:', False);
  SitePage.Add('Staff PC addresses, comma separated (optional; this computer always has full access):', False);
  SitePage.Values[1] := '8080';

  AdminPage := CreateInputQueryPage(SitePage.ID, 'Administrator',
    'Create the first Administrator account',
    'Use it to log in, then add the other users from Users. Password: at least 8 characters, not only numbers.');
  AdminPage.Add('User name:', False);
  AdminPage.Add('Email:', False);
  AdminPage.Add('Password:', True);
  AdminPage.Add('Confirm password:', True);
  AdminPage.Values[0] := 'admin';
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := IsUpgrade and ((PageID = DbPage.ID) or (PageID = SitePage.ID) or (PageID = AdminPage.ID));
end;

function IsNumber(S: String; Lo, Hi: Integer): Boolean;
var
  N: Integer;
begin
  N := StrToIntDef(Trim(S), -1);
  Result := (N >= Lo) and (N <= Hi);
end;

function OnlyDigits(S: String): Boolean;
var
  I: Integer;
begin
  Result := Length(S) > 0;
  for I := 1 to Length(S) do
    if (S[I] < '0') or (S[I] > '9') then
      Result := False;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = DbPage.ID then
  begin
    if (Trim(DbPage.Values[0]) = '') or (Trim(DbPage.Values[2]) = '') or (Trim(DbPage.Values[4]) = '') then
    begin
      MsgBox('Enter the server address, user name and database name.', mbError, MB_OK);
      Result := False;
    end
    else if not IsNumber(DbPage.Values[1], 1, 65535) then
    begin
      MsgBox('The database port must be a number, like 3306.', mbError, MB_OK);
      Result := False;
    end;
  end
  else if CurPageID = SitePage.ID then
  begin
    if not IsNumber(SitePage.Values[1], 1, 65535) then
    begin
      MsgBox('The web port must be a number from 1 to 65535, like 8080.', mbError, MB_OK);
      Result := False;
    end;
  end
  else if CurPageID = AdminPage.ID then
  begin
    if (Trim(AdminPage.Values[0]) = '') or (Pos(' ', Trim(AdminPage.Values[0])) > 0) then
    begin
      MsgBox('Enter a user name without spaces.', mbError, MB_OK);
      Result := False;
    end
    else if (Pos('@', AdminPage.Values[1]) < 2) or (Pos('.', AdminPage.Values[1]) = 0) then
    begin
      MsgBox('Enter a valid email address.', mbError, MB_OK);
      Result := False;
    end
    else if (Length(AdminPage.Values[2]) < 8) or OnlyDigits(AdminPage.Values[2]) then
    begin
      MsgBox('The password needs at least 8 characters and must not be only numbers.', mbError, MB_OK);
      Result := False;
    end
    else if AdminPage.Values[2] <> AdminPage.Values[3] then
    begin
      MsgBox('The two passwords are not the same.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  RC: Integer;
begin
  { Stop a running server so its files can be replaced. }
  Exec(ExpandConstant('{sys}\schtasks.exe'), '/End /TN "Rubix System Server"', '', SW_HIDE, ewWaitUntilTerminated, RC);
  Sleep(1500);
  Result := '';
end;

procedure WriteConfig(FileName: String);
var
  Lines: TArrayOfString;
begin
  SetArrayLength(Lines, 12);
  Lines[0] := 'db_host=' + Trim(DbPage.Values[0]);
  Lines[1] := 'db_port=' + Trim(DbPage.Values[1]);
  Lines[2] := 'db_user=' + Trim(DbPage.Values[2]);
  Lines[3] := 'db_password=' + DbPage.Values[3];
  Lines[4] := 'db_name=' + Trim(DbPage.Values[4]);
  Lines[5] := 'store_name=' + Trim(SitePage.Values[0]);
  Lines[6] := 'server_port=' + Trim(SitePage.Values[1]);
  Lines[7] := 'staff_ips=' + Trim(SitePage.Values[2]);
  Lines[8] := 'admin_username=' + Trim(AdminPage.Values[0]);
  Lines[9] := 'admin_email=' + Trim(AdminPage.Values[1]);
  Lines[10] := 'admin_password=' + AdminPage.Values[2];
  Lines[11] := '';
  SaveStringsToUTF8File(FileName, Lines, False);
end;

function RunSetup(): Boolean;
var
  Params, ResultFile, ConfigFile: String;
  Lines: TArrayOfString;
  RC, I: Integer;
begin
  ResultFile := ExpandConstant('{tmp}\setup-result.txt');
  ConfigFile := ExpandConstant('{tmp}\setup-config.txt');
  DeleteFile(ResultFile);
  if IsUpgrade then
  begin
    WizardForm.StatusLabel.Caption := 'Updating the database and restarting the server...';
    Params := 'upgrade';
  end
  else
  begin
    WizardForm.StatusLabel.Caption := 'Creating the database and starting the server...';
    WriteConfig(ConfigFile);
    Params := 'install --config "' + ConfigFile + '"';
  end;
  Params := '-I "' + ExpandConstant('{app}\rubix_setup.py') + '" ' + Params +
            ' --data "' + DataDir() + '" --result "' + ResultFile + '"';
  Exec(ExpandConstant('{app}\python\python.exe'), Params, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, RC);
  DeleteFile(ConfigFile);

  SetupMessage := 'The setup step did not finish. Log files: ' + DataDir() + '\logs';
  Result := False;
  if LoadStringsFromFile(ResultFile, Lines) and (GetArrayLength(Lines) > 0) then
  begin
    Result := Trim(Lines[0]) = 'OK';
    SetupMessage := '';
    for I := 1 to GetArrayLength(Lines) - 1 do
      SetupMessage := Trim(SetupMessage + ' ' + Lines[I]);
  end;
end;

{ After a failed first-time setup: let the user fix the database login or web port and try again. }
function AskRetry(): Boolean;
var
  Form: TSetupForm;
  Info: TNewStaticText;
  Edits: array[0..5] of TEdit;
  Labels: array[0..5] of String;
  OkButton, CancelButton: TNewButton;
  I, Y: Integer;
begin
  Labels[0] := 'Database server address:';
  Labels[1] := 'Database port:';
  Labels[2] := 'Database user name:';
  Labels[3] := 'Database password:';
  Labels[4] := 'Database name:';
  Labels[5] := 'Web port:';
  Form := CreateCustomForm(ScaleX(420), ScaleY(470), False, True);
  try
    Form.Caption := 'Rubix System setup';
    Info := TNewStaticText.Create(Form);
    Info.Parent := Form;
    Info.Left := ScaleX(16);
    Info.Top := ScaleY(12);
    Info.Width := Form.ClientWidth - ScaleX(32);
    Info.Height := ScaleY(70);
    Info.AutoSize := False;
    Info.WordWrap := True;
    Info.Font.Color := clRed;
    Info.Caption := SetupMessage;
    Y := ScaleY(88);
    for I := 0 to 5 do
    begin
      Info := TNewStaticText.Create(Form);
      Info.Parent := Form;
      Info.Left := ScaleX(16);
      Info.Top := Y;
      Info.Caption := Labels[I];
      Edits[I] := TEdit.Create(Form);
      Edits[I].Parent := Form;
      Edits[I].Left := ScaleX(16);
      Edits[I].Top := Y + ScaleY(16);
      Edits[I].Width := Form.ClientWidth - ScaleX(32);
      if I = 3 then
        Edits[I].PasswordChar := '*';
      Y := Y + ScaleY(50);
    end;
    for I := 0 to 4 do
      Edits[I].Text := DbPage.Values[I];
    Edits[5].Text := SitePage.Values[1];

    OkButton := TNewButton.Create(Form);
    OkButton.Parent := Form;
    OkButton.Caption := 'Try again';
    OkButton.ModalResult := mrOk;
    OkButton.Default := True;
    OkButton.Width := ScaleX(100);
    OkButton.Top := Form.ClientHeight - ScaleY(40);
    OkButton.Left := Form.ClientWidth - ScaleX(224);
    CancelButton := TNewButton.Create(Form);
    CancelButton.Parent := Form;
    CancelButton.Caption := 'Stop';
    CancelButton.ModalResult := mrCancel;
    CancelButton.Cancel := True;
    CancelButton.Width := ScaleX(100);
    CancelButton.Top := OkButton.Top;
    CancelButton.Left := Form.ClientWidth - ScaleX(116);

    Result := Form.ShowModal() = mrOk;
    if Result then
    begin
      for I := 0 to 4 do
        DbPage.Values[I] := Edits[I].Text;
      SitePage.Values[1] := Edits[5].Text;
    end;
  finally
    Form.Free();
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    SetupOK := RunSetup();
    while (not SetupOK) and (not IsUpgrade) and AskRetry() do
      SetupOK := RunSetup();
    if SetupOK then
    begin
      if SetupMessage <> '' then
        MsgBox(SetupMessage, mbInformation, MB_OK);
    end
    else
      MsgBox('Rubix System was copied but is not running yet:' + #13#10#13#10 + SetupMessage + #13#10#13#10 +
             'Fix the problem, then run this installer again.', mbError, MB_OK);
  end;
end;
