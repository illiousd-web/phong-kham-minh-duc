#define AppName "Phòng khám Minh Đức"
#ifndef PayloadDir
  #error Define PayloadDir with the path produced by build_payload.py
#endif

[Setup]
AppId=MinhDuc.Clinic.Windows
AppName={#AppName}
AppVersion=0.5.0
AppPublisher=Phòng khám đa khoa Minh Đức
DefaultDirName={commonpf}\MinhDuc Installer
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableWelcomePage=no
DisableReadyPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=no
SetupMutex=Global\MinhDucClinicInstaller
SetupIconFile=..\..\..\app\static\favicon.ico
OutputBaseFilename=CaiDat_PhongKhamMinhDuc
Compression=lzma2
SolidCompression=yes
SetupLogging=yes
UninstallLogging=yes
WizardStyle=modern

[Languages]
Name: "vi"; MessagesFile: "{#PayloadDir}\Vietnamese.isl"

[Messages]
vi.ConfirmUninstall=Bạn có muốn gỡ chương trình %1 và các lối tắt trên máy này không?%n%nDữ liệu, bản sao lưu và cơ sở dữ liệu PostgreSQL sẽ được giữ lại.

[Files]
Source: "ChayCaiDat.ps1"; Flags: dontcopy
Source: "{#PayloadDir}\minhduc-payload.zip"; Flags: dontcopy solidbreak
Source: "GoCaiDat.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\MinhDuc.Install.psm1"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PayloadDir}\minhduc-program-files.txt"; DestDir: "{app}"; Flags: ignoreversion

[Code]
var
  ProgressPage: TOutputMarqueeProgressWizardPage;
  WarningMessage: String;

function PowerShellPath: String;
begin
  Result := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
end;

function JournalPath: String;
begin
  Result := 'C:\ProgramData\MinhDuc\nhatky';
end;

procedure InitializeWizard;
begin
  ProgressPage := CreateOutputMarqueeProgressPage('Đang cài đặt hoặc cập nhật',
    'Hãy đợi bộ cài hoàn thành các bước trên máy chủ.');
  ProgressPage.SetText('Đang giải nén và chạy bộ cài Phòng khám Minh Đức.',
    'Khi cửa sổ PowerShell hiện câu hỏi, hãy trả lời trong cửa sổ đó.');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Args, TempDir, LogDir: String;
  ShowMode, ExitCode: Integer;
begin
  Result := '';
  TempDir := ExpandConstant('{tmp}');
  LogDir := JournalPath;
  if not WizardSilent then
    ProgressPage.Show;
  try
    if not WizardSilent then
      ProgressPage.Animate;
    try
      ExtractTemporaryFile('ChayCaiDat.ps1');
      ExtractTemporaryFile('minhduc-payload.zip');
      Args := '-NoLogo -NoProfile -ExecutionPolicy Bypass ';
      ShowMode := SW_SHOWNORMAL;
      if WizardSilent then begin
        Args := Args + '-NonInteractive ';
        ShowMode := SW_HIDE;
      end;
      Args := Args + '-File "' + TempDir + '\ChayCaiDat.ps1"';
      if WizardSilent then begin
        Args := Args + ' -KhongHoi';
        if ExpandConstant('{param:ChapNhanIPDong|0}') = '1' then
          Args := Args + ' -ChapNhanIPDong';
      end;
      if not Exec(PowerShellPath, Args, TempDir, ShowMode, ewWaitUntilTerminated, ExitCode) then begin
        Result := 'Không mở được cửa sổ cài đặt (mã Windows ' + IntToStr(ExitCode) + ').';
      end else begin
        Log('Kết quả luồng cài/cập nhật: ' + IntToStr(ExitCode));
        case ExitCode of
          0: ;
          108, 140: WarningMessage := 'Phần mềm đã được cài đặt hoặc cập nhật và còn mục cần kiểm tra.' + #13#10 +
            'Xem báo cáo trong ' + LogDir + '.';
        else
          Result := 'Cài đặt hoặc cập nhật gặp lỗi (mã ' + IntToStr(ExitCode) + ').';
        end;
      end;
    except
      Log(GetExceptionMessage);
      Result := 'Không giải nén hoặc chạy được bộ cài.';
    end;
    if Result <> '' then
      Result := Result + #13#10 + 'Gửi nhật ký trong ' + LogDir +
        ' cho người hỗ trợ. Nhật ký bộ cài Inno Setup nằm trong %TEMP%.';
  finally
    if not WizardSilent then
      ProgressPage.Hide;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (WarningMessage <> '') and not WizardSilent then
    MsgBox(WarningMessage, mbInformation, MB_OK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ExitCode: Integer;
begin
  if CurUninstallStep <> usUninstall then
    exit;
  if not Exec(PowerShellPath,
    '-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
    ExpandConstant('{app}\GoCaiDat.ps1') + '"',
    ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ExitCode) then
    RaiseException('Không chạy được trình gỡ cài đặt (mã Windows ' + IntToStr(ExitCode) + ').');
  if ExitCode <> 0 then
    RaiseException('Gỡ chương trình chưa hoàn tất (mã ' + IntToStr(ExitCode) + '). Xem nhật ký trong ' +
      JournalPath + '. Dữ liệu, sao lưu và cơ sở dữ liệu được giữ lại.');
end;
