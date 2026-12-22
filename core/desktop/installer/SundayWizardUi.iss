// user:「进度条做成界面的一部分」「最开始不显示 0，显示版本号」
// This is a view of the native Inno wizard, never an installation supervisor.
// No subprocess parses logs, copies application files, or invents progress.
const
  InkReady = 1;
  InkWorking = 2;
  InkFinished = 3;
  InkPrimary = 1;
  InkDirectory = 2;
  InkDetails = 3;
  InkCancel = 4;
  InkOptions = 5;
  InkMinimize = 6;
  InkBMClick = $00F5;

function InkAttach(Owner: HWND; OnAction: LongWord): Boolean;
  external 'InkAttach@files:SundayInkUi.dll stdcall setuponly delayload';
function InkShow(Page, Percent, Flags: Integer; Version, Dir, Title, Status, Primary: String): Boolean;
  external 'InkShow@files:SundayInkUi.dll stdcall setuponly delayload';
procedure InkHide();
  external 'InkHide@files:SundayInkUi.dll stdcall setuponly delayload';
procedure InkDetach();
  external 'InkDetach@files:SundayInkUi.dll stdcall setuponly delayload';

var
  InkAttached, InkAvailable, InkOnScreen, InkWantOptions, InkIsUpdate, InkLastValid: Boolean;
  InkLastPage, InkPercent, InkThemeOverride: Integer;
  InkLastStatus, InkVersion: String;

function InkHasSwitch(const Value: String): Boolean;
var I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Value) = 0 then begin Result := True; Exit; end;
end;

procedure SundayHideSurface;
begin
  if not InkOnScreen then Exit;
  InkOnScreen := False;
  InkLastValid := False;
  InkHide();
end;

function InkPathIsInstalled: Boolean;
var D: String;
begin
  D := AddBackslash(WizardForm.DirEdit.Text);
  Result := (InAppUpdateTarget <> '') or (ExpandConstant('{param:AUTORESTART|0}') = '1') or
    FileExists(D + AppMainExe) or FileExists(D + LegacyMainExe);
end;

procedure SundayDrawSurface(Page: Integer; Percent: Integer; const StatusOverride: String);
var
  Flags: Integer;
  Title, Status, Primary: String;
begin
  if not InkAvailable then Exit;
  Flags := InkThemeOverride;
  if InkIsUpdate then Flags := Flags or 1;
  case Page of
    InkReady: begin
      if InkIsUpdate then begin
        Title := '准备更新'; Status := '将更新已有安装'; Primary := '开始更新';
      end else begin
        Title := '准备安装'; Status := 'Windows · 64 位'; Primary := '开始安装';
      end;
      if (InAppUpdateTarget = '') and not InkIsUpdate then Flags := Flags or 2;
      // Native SelectTasks still owns defaults, dependencies and command-line selections.
      Flags := Flags or 8;
    end;
    InkWorking: begin
      if InkIsUpdate then Title := '正在更新' else Title := '正在安装';
      Primary := '';
      Status := StatusOverride;
      if Status = '' then
        if Percent < 0 then Status := '正在准备程序文件' else Status := '正在写入程序文件';
      if ExpandConstant('{log}') <> '' then Flags := Flags or 4;
    end;
    InkFinished: begin
      if InkIsUpdate then Title := '更新完成' else Title := '安装完成';
      Status := 'sunday 已准备就绪。';
      if WizardForm.RunList.Items.Count > 0 then Primary := '打开 sunday'
      else Primary := '完成';
    end;
  end;
  try
    if InkShow(Page, Percent, Flags, InkVersion, WizardForm.DirEdit.Text,
               Title, Status, Primary) then begin
      InkOnScreen := True;
      InkLastPage := Page;
      InkPercent := Percent;
      InkLastStatus := StatusOverride;
      InkLastValid := True;
      Exit;
    end;
  except
    Log('Sunday presentation unavailable: ' + GetExceptionMessage);
  end;
  // A display failure must never strand the user or change file replacement.
  try InkHide(); except Log('Sunday presentation fallback: ' + GetExceptionMessage); end;
  InkOnScreen := False; InkAvailable := False;
end;

procedure InkAction(Action: Integer);
var
  LogPath: String;
  Code: Integer;
begin
  if not InkAvailable or not InkOnScreen then Exit;
  case Action of
    InkPrimary: begin
      if (InkLastPage <> InkReady) and (InkLastPage <> InkFinished) then Exit;
      InkWantOptions := False;
      if (InkLastPage = InkFinished) and (WizardForm.RunList.Items.Count > 0) then
        WizardForm.RunList.Checked[0] := True;
      // Same buttons/validation/PrepareToInstall/Run entries as the standard wizard.
      SendMessage(WizardForm.NextButton.Handle, InkBMClick, 0, 0);
    end;
    InkDirectory: if (InkLastPage = InkReady) and (InAppUpdateTarget = '') then begin
      SendMessage(WizardForm.DirBrowseButton.Handle, InkBMClick, 0, 0);
      InkIsUpdate := InkPathIsInstalled();
      SundayDrawSurface(InkReady, -1, '');
    end;
    InkOptions: if InkLastPage = InkReady then begin
      InkWantOptions := True;
      SendMessage(WizardForm.NextButton.Handle, InkBMClick, 0, 0);
    end;
    InkDetails: if InkLastPage = InkWorking then begin
      LogPath := ExpandConstant('{log}');
      if (LogPath <> '') and FileExists(LogPath) then
        if not ExecAsOriginalUser(ExpandConstant('{sys}\notepad.exe'), AddQuotes(LogPath), '',
              SW_SHOWNORMAL, ewNoWait, Code) then
          MsgBox('安装日志：' + LogPath + #13#10 + SysErrorMessage(Code), mbInformation, MB_OK);
    end;
    InkCancel: begin
      if InkLastPage = InkFinished then begin
        if WizardForm.RunList.Items.Count > 0 then WizardForm.RunList.Checked[0] := False;
        SendMessage(WizardForm.NextButton.Handle, InkBMClick, 0, 0);
      end else
        SendMessage(WizardForm.CancelButton.Handle, InkBMClick, 0, 0);
    end;
    InkMinimize: SendMessage(WizardForm.Handle, $0112, $F020, 0);
  end;
end;

procedure SundayApplyInstallAppearance(const DisplayVersion: String);
begin
  InkVersion := DisplayVersion;
  InkPercent := -1;
  // Silent still has a progress window. Very silent, high contrast and /NOSTYLE
  // keep Inno's original behavior and do not load the renderer at all.
  if InkHasSwitch('/VERYSILENT') or InkHasSwitch('/NOSTYLE') or HighContrastActive then Exit;
  if IsDarkInstallMode <> IsWinDark then
    if IsDarkInstallMode then InkThemeOverride := 32 else InkThemeOverride := 16;
  try
    InkAttached := InkAttach(WizardForm.Handle, CreateCallback(@InkAction));
    InkAvailable := InkAttached;
  except
    Log('Using standard Inno pages: ' + GetExceptionMessage); InkAvailable := False;
  end;
end;

function SundayShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if not InkAvailable or WizardSilent then Exit;
  // The real directory page is the landing page: even a custom path makes
  // the normal trip through Inno's directory + space checks exactly once.
  Result := (PageID = wpWelcome) or (PageID = wpReady) or
    ((PageID = wpSelectTasks) and not InkWantOptions);
end;

procedure SundayShowInstallPage(PageID: Integer);
begin
  if not InkAvailable then Exit;
  if (PageID = wpSelectDir) and not WizardSilent then begin
    InkWantOptions := False; InkIsUpdate := InkPathIsInstalled();
    SundayDrawSurface(InkReady, -1, ''); Exit;
  end;
  if PageID = wpPreparing then begin
    // Inno reactivates this page after PrepareToInstall / Restart Manager if it
    // actually needs to show a blocking result. Do not cover those controls.
    if WizardForm.PreparingLabel.Visible or WizardForm.PreparingMemo.Visible or
       WizardForm.PreparingYesRadio.Visible or WizardForm.PreparingNoRadio.Visible then
      SundayHideSurface()
    else begin
      InkIsUpdate := InkPathIsInstalled();
      SundayDrawSurface(InkWorking, -1, '正在准备程序文件');
    end;
    Exit;
  end;
  if PageID = wpInstalling then begin
    InkWantOptions := False; InkIsUpdate := InkPathIsInstalled();
    InkPercent := -1; SundayDrawSurface(InkWorking, -1, WizardForm.StatusLabel.Caption); Exit;
  end;
  if (PageID = wpFinished) and not WizardSilent and
      not WizardForm.YesRadio.Visible and not WizardForm.NoRadio.Visible then begin
    SundayDrawSurface(InkFinished, 100, ''); Exit;
  end;
  // Keep the original modal, task choices, error page and reboot choices.
  SundayHideSurface();
  if (PageID = wpSelectTasks) and InkWantOptions then
    if InkIsUpdate then WizardForm.NextButton.Caption := '更新(&I)'
    else WizardForm.NextButton.Caption := '安装(&I)';
end;

procedure SundayUpdateProgress(Progress, Maximum: Integer);
var P: Integer; Status: String;
begin
  if not InkAvailable or not InkOnScreen or (InkLastPage <> InkWorking) then Exit;
  P := -1;
  if Maximum > 0 then P := Trunc(100.0 * Progress / Maximum);
  Status := WizardForm.StatusLabel.Caption;
  if InkLastValid and (P = InkPercent) and (Status = InkLastStatus) then Exit;
  SundayDrawSurface(InkWorking, P, Status);
end;

procedure SundayFinishSurface;
begin
  if not InkAttached then Exit;
  InkAvailable := False; InkAttached := False;
  InkDetach();
end;
