[CmdletBinding()]
param([string]$InterruptIn = '', [switch]$AfterDataChange, [ValidateSet('CapNhat.ps1','GiaHanChungChi.ps1')][string]$SourceScript = 'CapNhat.ps1')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

$windows = Join-Path $PSScriptRoot '../deploy/windows'
$tokens = $null
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile((Join-Path $windows 'MinhDuc.Install.psm1'), [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
foreach ($name in @('Set-RecoveryServiceStartMode', 'Open-MinhDucServiceStartModeLock', 'Get-MinhDucServiceStartModeMarkerFile',
                    'Write-MinhDucServiceStartModeMarker', 'Restore-MinhDucServiceStartMode', 'Resume-MinhDucServiceStartMode',
                    'Read-MinhDucServiceStartModeMarker', 'Restore-MinhDucServiceStartup',
                    'Invoke-WithMinhDucServiceStartupDisabled', 'Disable-MinhDucServiceStartup', 'Invoke-HealthReport',
                    'Enter-MinhDucMaintenanceWindow', 'Suspend-MinhDucMaintenanceWindow', 'Set-MinhDucUpdatePhase')) {
    $definition = $ast.Find({ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name }, $true)
    Invoke-Expression $definition.Extent.Text
}

function Get-MinhDucNames { return @{ Service = 'MinhDuc'; BackupTask = 'daily'; FirewallMaintenance = 'fake HTTPS rule'; StartupRecoveryTask = 'boot-recovery' } }
function Get-MinhDucBackupTaskSnapshot {
    foreach ($name in $fixture.Tasks.Keys) { @{ Name = $name; Enabled = $fixture.Tasks[$name] } }
}
function Get-MinhDucScheduledTask {
    param($Name)
    if ($Name -eq 'boot-recovery') {
        if ($null -ne $fixture.BootTaskEnabled) { return @{ Settings = @{ Enabled = $fixture.BootTaskEnabled } } }
        return
    }
    return @{ Settings = @{ Enabled = $fixture.Tasks[$Name] } }
}
function Enable-ScheduledTask {
    param($TaskName, $TaskPath, $ErrorAction)
    if ($fixture.FailTasks) { throw 'Bật lịch lỗi giả lập.' }
    $fixture.Tasks[$TaskName] = $true
}
function Enable-MinhDucMaintenanceFirewall { param($Paths) $fixture.Firewall = $true }
function Suspend-MinhDucBackupTasks {
    param([switch]$WaitForIdle)
    foreach ($name in @($fixture.Tasks.Keys)) { $fixture.Tasks[$name] = $false }
}
function Disable-ScheduledTask { param($TaskName, $TaskPath, $ErrorAction) $fixture.Tasks[$TaskName] = $false }
function Remove-MinhDucMaintenanceFirewall {
    param($Name)
    if ($Name -ne 'fake HTTPS rule' -or -not $fixture.Tasks.daily -or $fixture.Tasks['daily - Chay bu']) {
        throw 'Đã gỡ quy tắc khác hoặc gỡ trước khi trả lịch.'
    }
    if ($fixture.FailFirewall) { throw 'Gỡ tường lửa lỗi giả lập.' }
    if ($fixture.RequireStartupLast -and (Get-Service).StartType -ne 'Disabled') { throw 'Đã trả khởi động trước khi gỡ tường lửa.' }
    $fixture.Firewall = $false
}
$fixture = @{ BootTaskEnabled = $true; IgnoreScmChange = $false; FailTasks = $false; FailFirewall = $false; RequireStartupLast = $false; RecoveryInProgress = $false }

function Get-MinhDucPaths {
    param($Code, $Data)
    @{
        Data = $Data
        Journal = $Data
        ServiceStartModePending = Join-Path $Data 'service-startmode-pending.json'
        MaintenanceLockBase = Join-Path $Data 'service-startmode-pending.json'
        VenvPython = Join-Path $Data 'python.exe'
        ClinicEnv = Join-Path $Data 'clinic.env'
        BackupState = Join-Path $Data 'backup-status.json'
    }
}
function Get-MinhDucDelayedAutoStart($Name) {
    return ((Get-Content -LiteralPath $fixture.ScmFile -Raw | ConvertFrom-Json).Delayed)
}
function Get-CimInstance {
    param($ClassName, $Filter, $ErrorAction)
    if ($ClassName -ne 'Win32_Service' -or $Filter -ne "Name='MinhDuc'") { throw 'Truy vấn nhầm dịch vụ.' }
    $state = Get-Content -LiteralPath $fixture.ScmFile -Raw | ConvertFrom-Json
    return @{ StartMode = $state.Mode }
}
function Invoke-CimMethod {
    param($InputObject, $MethodName, $Arguments, $ErrorAction)
    if ($fixture.ContainsKey('BootModeChanges')) { $fixture.BootModeChanges.Add($Arguments.StartMode) }
    if ($MethodName -ne 'ChangeStartMode') { throw 'Sai phương thức SCM.' }
    $state = Get-Content -LiteralPath $fixture.ScmFile -Raw | ConvertFrom-Json
    if ($Arguments.StartMode -eq 'Disabled') {
        $marker = Get-Content -LiteralPath $fixture.Paths.ServiceStartModePending -Raw | ConvertFrom-Json
        $original = if ($state.Mode -eq 'Auto' -or $fixture.RecoveryInProgress) { 'Automatic' } else { 'Manual' }
        if ($marker.Service -ne 'MinhDuc' -or $marker.StartMode -ne $original -or $marker.DelayedAutoStart -ne $state.Delayed -or
            $marker.Script -ne $SourceScript -or -not $marker.CreatedAt) { throw 'Chưa ghi đủ dấu trước khi khóa dịch vụ.' }
        $state.Mode = 'Disabled'
        # Mô phỏng hệ thống làm mất cờ khi đổi chế độ, để kiểm đường trả lại cờ.
        $state.Delayed = $false
    } elseif (-not $fixture.IgnoreScmChange) {
        $state.Mode = if ($Arguments.StartMode -eq 'Automatic') { 'Auto' } else { $Arguments.StartMode }
    }
    $state | ConvertTo-Json | Set-Content -LiteralPath $fixture.ScmFile -Encoding UTF8
    return @{ ReturnValue = 0 }
}
function Invoke-Native {
    param($FilePath, $Arguments, [switch]$Quiet)
    if ($FilePath -ne 'sc.exe' -or ($Arguments -join ' ') -ne 'config MinhDuc start= delayed-auto') { throw 'Sai lệnh trả cờ khởi động trễ.' }
    @{ Mode = 'Auto'; Delayed = $true } | ConvertTo-Json | Set-Content -LiteralPath $fixture.ScmFile -Encoding UTF8
    return @{ Ok = $true }
}
function Get-Service {
    param($Name, $ErrorAction)
    $mode = (Get-Content -LiteralPath $fixture.ScmFile -Raw | ConvertFrom-Json).Mode
    return @{ StartType = $(if ($mode -eq 'Auto') { 'Automatic' } else { $mode }) }
}
function Get-WindowsFacts { param($Paths) return @{} }
function Invoke-Python {
    param($Paths, $Arguments, $OkCodes, [switch]$Quiet)
    if ($Arguments[1] -eq 'scripts.check_startup_data') {
        if ($Arguments[2] -ne '--data-dir' -or $Arguments[3] -ne $fixture.Paths.Data) { throw 'Đường dẫn kiểm tra dữ liệu không đúng.' }
        $fixture.BootDataChecks++
        return @{ Code = 0; Ok = $true }
    }
    $output = $Arguments[[array]::IndexOf($Arguments, '--output') + 1]
    Set-Content -LiteralPath $output -Encoding UTF8 -Value @('[ĐẠT] Mục sẵn có', '', 'Tổng: 1/1 mục ĐẠT.')
    return @{ Code = 0 }
}
function Write-Dat($Text) { Write-Host $Text }
function Read-EnvFile {
    param($Path)
    if ($Path -ne $fixture.Paths.ClinicEnv) { throw 'Đọc nhầm cấu hình HTTPS.' }
    return @{ CLINIC_ORIGIN = 'https://127.0.0.1:8443' }
}
function Start-Service {
    [CmdletBinding()]
    param($Name)
    if ($Name -ne 'MinhDuc' -or (Get-Service).StartType -ne 'Automatic' -or
        (Test-Path -LiteralPath $fixture.Paths.ServiceStartModePending) -or $fixture.Firewall -or
        -not $fixture.Tasks.daily -or $fixture.Tasks['daily - Chay bu']) { throw 'Khởi động trước khi trả đủ bảo trì.' }
    $fixture.BootStartAttempts++
    if ($fixture.BootStartAttempts -le $fixture.BootStartFailures) { throw 'Start-Service lỗi giả lập.' }
    $fixture.ServiceStarts = 1
}
function Start-Sleep {
    param([int]$Seconds)
    $fixture.BootSleeps.Add($Seconds)
    $fixture.BootClock.Elapsed += [timespan]::FromSeconds($Seconds)
    if ($fixture.BootReleaseAfter -eq $fixture.BootSleeps.Count) { $fixture.BootLock.Dispose() }
    if ($fixture.BootClearPendingAfter -eq $fixture.BootSleeps.Count) {
        Remove-Item -LiteralPath $fixture.Paths.ServiceStartModePending
    }
}
function Reset-BootFixture {
    $fixture.BootClock = [pscustomobject]@{ Elapsed = [timespan]::Zero }
    $fixture.BootSleeps = New-Object 'System.Collections.Generic.List[int]'
    $fixture.BootStartAttempts = 0
    $fixture.BootDataChecks = 0
    $fixture.BootModeChanges = New-Object 'System.Collections.Generic.List[string]'
    $fixture.BootStartFailures = 0
    $fixture.BootHttpsFailures = 0
    $fixture.BootProbes = New-Object 'System.Collections.Generic.List[int]'
    $fixture.BootReleaseAfter = 0
    $fixture.BootClearPendingAfter = 0
    $fixture.ServiceStarts = 0
    $fixture.HttpsChecks = 0
    $fixture.HttpsOk = $true
}
function Wait-Https {
    param($Origin, $Seconds, [switch]$LocalOnly)
    if (-not $LocalOnly -or $Origin -ne 'https://127.0.0.1:8443' -or $fixture.ServiceStarts -ne 1) {
        throw 'Chưa khởi động dịch vụ hoặc không kiểm HTTPS nội bộ.'
    }
    try { $unexpectedLock = Open-MinhDucServiceStartModeLock $fixture.Paths.MaintenanceLockBase }
    catch { if ($_.Exception.Data['MinhDucExit'] -ne 52) { throw } }
    if (Get-Variable unexpectedLock -ErrorAction SilentlyContinue) {
        $unexpectedLock.Dispose()
        throw 'Đã nhả khóa bảo trì trước khi kiểm HTTPS.'
    }
    $fixture.HttpsChecks++
    $fixture.BootProbes.Add($Seconds)
    if (-not $fixture.HttpsOk -or $fixture.HttpsChecks -le $fixture.BootHttpsFailures) {
        $fixture.BootClock.Elapsed += [timespan]::FromSeconds($Seconds)
        return $false
    }
    return $true
}

if ($InterruptIn) {
    $fixture.Paths = Get-MinhDucPaths -Data $InterruptIn
    $fixture.ScmFile = Join-Path $InterruptIn 'scm.json'
    if ($AfterDataChange) {
        $fixture.Tasks = @{ daily = $true; 'daily - Chay bu' = $false }
        $window = Enter-MinhDucMaintenanceWindow -Name MinhDuc -Paths $fixture.Paths -ScriptName 'CapNhat.ps1' -GuardHttps
        Suspend-MinhDucMaintenanceWindow -Window $window
        Set-MinhDucUpdatePhase -Window $window -Phase da_doi_du_lieu
        [Diagnostics.Process]::GetCurrentProcess().Kill()
    }
    Invoke-WithMinhDucServiceStartupDisabled -Name MinhDuc -Paths $fixture.Paths -ScriptName $SourceScript -Action {
        [Diagnostics.Process]::GetCurrentProcess().Kill()
    }
    throw 'Tiến trình chưa bị ngắt.'
}

$root = Join-Path ([IO.Path]::GetTempPath()) ('minhduc-startmode-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $root | Out-Null
if (-not $env:TEMP) { $env:TEMP = [IO.Path]::GetTempPath() }
$fixture.Paths = Get-MinhDucPaths -Data $root
$fixture.ScmFile = Join-Path $root 'scm.json'
$pending = $fixture.Paths.ServiceStartModePending
$report = Join-Path $root 'report.txt'
$entry = Join-Path $root 'KiemTra.ps1'
$source = Get-Content -LiteralPath (Join-Path $windows 'KiemTra.ps1') -Raw -Encoding UTF8
Set-Content -LiteralPath $entry -Value ($source -replace '(?m)^Import-Module .*$', '') -Encoding UTF8
$null = New-Item -ItemType File -Path $fixture.Paths.ClinicEnv, $fixture.Paths.VenvPython

function Run-Check {
    & $entry -KhongHoi -ThuMucMa $root -ThuMucDuLieu $root -TepKetQua $report
    $script:CheckExit = $LASTEXITCODE
    $script:CheckReport = Get-Content -LiteralPath $report -Raw -Encoding UTF8
}

try {
    $engine = (Get-Process -Id $PID).Path
    foreach ($scenario in @(
        @{ Mode = 'Auto'; Delayed = $true; Script = 'CapNhat.ps1'; Legacy = $false },
        @{ Mode = 'Manual'; Delayed = $false; Script = 'GiaHanChungChi.ps1'; Legacy = $true }
    )) {
        @{ Mode = $scenario.Mode; Delayed = $scenario.Delayed } | ConvertTo-Json | Set-Content -LiteralPath $fixture.ScmFile -Encoding UTF8
        # Child dies inside the guard, so PowerShell cannot execute finally.
        $worker = Start-Process -FilePath $engine -ArgumentList @('-NoProfile', '-File', ('"' + $PSCommandPath + '"'),
            '-InterruptIn', ('"' + $root + '"'), '-SourceScript', $scenario.Script) -PassThru
        if (-not $worker.WaitForExit(15000)) { $worker.Kill(); throw 'Tiến trình kiểm thử chưa thoát.' }
        if ($worker.ExitCode -eq 0 -or -not (Test-Path -LiteralPath $pending) -or (Get-Service).StartType -ne 'Disabled') {
            throw 'Chưa mô phỏng được tiến trình bị ngắt khi dịch vụ đang Disabled.'
        }
        if ($scenario.Legacy) {
            $legacy = Get-Content -LiteralPath $pending -Raw | ConvertFrom-Json
            $legacy.PSObject.Properties.Remove('Phase')
            Write-MinhDucServiceStartModeMarker $pending $legacy -Replace
            if ((Read-MinhDucServiceStartModeMarker MinhDuc $fixture.Paths).Phase -ne 'chua_doi_du_lieu') {
                throw 'Dấu gia hạn cũ phải được nhận là chưa đổi dữ liệu.'
            }
        }
        Run-Check
        $state = Get-Content -LiteralPath $fixture.ScmFile -Raw | ConvertFrom-Json
        $log = Get-Content -LiteralPath (Join-Path $root 'service-startmode.log') -Raw -Encoding UTF8
        if ($script:CheckExit -ne 0 -or $state.Mode -ne $scenario.Mode -or $state.Delayed -ne $scenario.Delayed -or
            (Test-Path -LiteralPath $pending) -or $script:CheckReport -notmatch '\[ĐẠT\] Dịch vụ web không bị vô hiệu hóa' -or
            $script:CheckReport -notmatch 'Tổng: 2/2 mục ĐẠT' -or $log -notmatch "KiemTra\.ps1.*$([regex]::Escape($scenario.Script))") {
            throw 'Lần chạy sau chưa trả đủ chế độ gốc, ghi nhật ký và xóa tệp đánh dấu.'
        }
    }

    @{ Mode = 'Disabled'; Delayed = $false } | ConvertTo-Json | Set-Content -LiteralPath $fixture.ScmFile -Encoding UTF8
    $before = Get-FileHash -LiteralPath $fixture.ScmFile
    Run-Check
    if ($script:CheckExit -ne 1 -or $script:CheckReport -notmatch '\[KHÔNG ĐẠT\] Dịch vụ web không bị vô hiệu hóa.*người hỗ trợ' -or
        $script:CheckReport -notmatch 'Tổng: 1/2 mục ĐẠT' -or (Get-FileHash -LiteralPath $fixture.ScmFile).Hash -ne $before.Hash -or
        (Test-Path -LiteralPath $pending)) { throw 'KIEM_TRA không báo đúng hoặc đã sửa Disabled khi thiếu dấu.' }

    Invoke-WithMinhDucServiceStartupDisabled -Name MinhDuc -Paths $fixture.Paths -ScriptName 'CapNhat.ps1' -AllowAlreadyDisabled -Action {
        param($config)
        if ($config.StartMode -ne 'Disabled' -or (Test-Path -LiteralPath $pending)) { throw 'Quay về đã sửa chế độ Disabled có sẵn.' }
    }
    if ((Get-FileHash -LiteralPath $fixture.ScmFile).Hash -ne $before.Hash -or (Test-Path -LiteralPath $pending)) {
        throw 'Quay về đã ghi dấu hoặc sửa chế độ Disabled có sẵn.'
    }

    foreach ($invalid in @('{', '{"Service":"MinhDuc","StartMode":"Automatic"}',
        '{"Service":"Khac","StartMode":"Manual","DelayedAutoStart":false,"CreatedAt":"19/11/2026 00:00:00 UTC+7","Script":"CapNhat.ps1"}')) {
        Set-Content -LiteralPath $pending -Value $invalid -Encoding UTF8
        $markerHash = (Get-FileHash -LiteralPath $pending).Hash
        Run-Check
        if ($script:CheckExit -ne 1 -or $script:CheckReport -notmatch '\[KHÔNG ĐẠT\].*hỏng hoặc thiếu thông tin' -or
            (Get-FileHash -LiteralPath $fixture.ScmFile).Hash -ne $before.Hash -or
            (Get-FileHash -LiteralPath $pending).Hash -ne $markerHash) { throw 'KIEM_TRA đã sửa dịch vụ hoặc dấu không hợp lệ.' }
    }

    $legacy = [ordered]@{
        Service = 'MinhDuc'; StartMode = 'Manual'; DelayedAutoStart = $false; CreatedAt = '19/11/2026 00:00:00 UTC+7'
    }
    foreach ($legacyScript in @('CapNhat.ps1', '', 'Khac.ps1')) {
        if ($legacyScript) { $legacy.Script = $legacyScript } else { $legacy.Remove('Script') }
        Write-MinhDucServiceStartModeMarker $pending $legacy -Replace
        $markerHash = (Get-FileHash -LiteralPath $pending).Hash
        $expectedError = 'hỏng hoặc thiếu thông tin'
        if ($legacyScript -eq 'CapNhat.ps1') {
            if ((Read-MinhDucServiceStartModeMarker MinhDuc $fixture.Paths).Phase -ne 'da_doi_du_lieu') {
                throw 'Dấu cập nhật cũ phải được nhận là đã đổi dữ liệu.'
            }
            $expectedError = 'Cập nhật bị ngắt sau khi đã thay dữ liệu'
        }
        Run-Check
        if ($script:CheckExit -ne 1 -or $script:CheckReport -notmatch ("\[KHÔNG ĐẠT\].*" + $expectedError) -or
            (Get-FileHash -LiteralPath $fixture.ScmFile).Hash -ne $before.Hash -or
            (Get-FileHash -LiteralPath $pending).Hash -ne $markerHash) { throw "KIEM_TRA đã mở khóa với dấu cũ ($legacyScript)." }
    }
    $legacy.Script = 'CapNhat.ps1'
    $legacy.Status = 'da_quay_ve'
    $legacy.TaskEnabled = @{ daily = $true }
    $legacy.FirewallRule = 'fake HTTPS rule'
    Write-MinhDucServiceStartModeMarker $pending $legacy -Replace
    $markerHash = (Get-FileHash -LiteralPath $pending).Hash
    Run-Check
    if ($script:CheckExit -ne 1 -or $script:CheckReport -notmatch 'Cập nhật bị ngắt sau khi đã thay dữ liệu' -or
        (Get-FileHash -LiteralPath $fixture.ScmFile).Hash -ne $before.Hash -or
        (Get-FileHash -LiteralPath $pending).Hash -ne $markerHash) { throw 'Dấu cập nhật thiếu Phase đã được mở tự động.' }

    Set-Content -LiteralPath $pending -Value '{"Service":"MinhDuc","StartMode":"Manual","DelayedAutoStart":false,"CreatedAt":"19/11/2026 00:00:00 UTC+7","Script":"CapNhat.ps1","Phase":"chua_doi_du_lieu"}' -Encoding UTF8
    $fixture.IgnoreScmChange = $true
    Run-Check
    if ($script:CheckExit -ne 1 -or $script:CheckReport -notmatch 'Kiểm lại chế độ khởi động.*chưa đạt' -or
        -not (Test-Path -LiteralPath $pending)) { throw 'Đã xóa dấu dù đọc lại chế độ chưa đúng.' }
    Remove-Item -LiteralPath $fixture.Paths.ClinicEnv, $fixture.Paths.VenvPython
    $fixture.IgnoreScmChange = $false
    $fixture.Tasks = @{ daily = $false; 'daily - Chay bu' = $false }
    $fixture.Firewall = $true
    $marker = [ordered]@{
        Service = 'MinhDuc'; StartMode = 'Automatic'; DelayedAutoStart = $true
        CreatedAt = '19/11/2026 00:00:00 UTC+7'; Script = 'CapNhat.ps1'
        Phase = 'chua_doi_du_lieu'; Status = 'quay_ve_that_bai'; TaskEnabled = @{ daily = $true; 'daily - Chay bu' = $false }; FirewallRule = 'fake HTTPS rule'
    }
    Write-MinhDucServiceStartModeMarker $pending $marker -Replace
    $markerHash = (Get-FileHash -LiteralPath $pending).Hash
    Run-Check
    if ($script:CheckExit -ne 1 -or $script:CheckReport -notmatch '\[KHÔNG ĐẠT\].*quay_ve_that_bai.*người hỗ trợ' -or
        (Get-FileHash -LiteralPath $pending).Hash -ne $markerHash -or (Get-FileHash -LiteralPath $fixture.ScmFile).Hash -ne $before.Hash -or
        $fixture.Tasks.Values -contains $true -or -not $fixture.Firewall) { throw 'KIEM_TRA đã mở cửa sổ quay về lỗi hoặc bỏ qua vì thiếu Python/config.' }

    $marker.Status = 'dang_bao_tri'
    Write-MinhDucServiceStartModeMarker $pending $marker -Replace
    # Directory at the log path triggers a real write failure after the marker is cleared.
    $logPath = Join-Path $root 'service-startmode.log'
    Remove-Item -LiteralPath $logPath
    New-Item -ItemType Directory -Path $logPath | Out-Null
    Run-Check
    $state = Get-Content -LiteralPath $fixture.ScmFile -Raw | ConvertFrom-Json
    if ($script:CheckExit -ne 2 -or $script:CheckReport -notmatch '\[ĐẠT\] Dịch vụ web.*Đã trả' -or
        $state.Mode -ne 'Auto' -or -not $state.Delayed -or -not $fixture.Tasks.daily -or $fixture.Tasks['daily - Chay bu'] -or
        $fixture.Firewall -or (Test-Path -LiteralPath $pending)) { throw 'Chưa trả đủ bảo trì, hoặc lỗi ghi nhật ký làm kẹt tệp đánh dấu.' }
    $fixture.Tasks = @{ daily = $false; 'daily - Chay bu' = $false }
    $fixture.Firewall = $true
    @{ Mode = 'Auto'; Delayed = $true } | ConvertTo-Json | Set-Content -LiteralPath $fixture.ScmFile -Encoding UTF8
    $worker = Start-Process -FilePath $engine -ArgumentList @('-NoProfile', '-File', ('"' + $PSCommandPath + '"'),
        '-InterruptIn', ('"' + $root + '"'), '-AfterDataChange') -PassThru
    if (-not $worker.WaitForExit(15000)) { $worker.Kill(); throw 'Tiến trình kiểm thử chưa thoát.' }
    $marker = Read-MinhDucServiceStartModeMarker MinhDuc $fixture.Paths
    if ($worker.ExitCode -eq 0 -or $marker.Phase -ne 'da_doi_du_lieu' -or $marker.Status -ne 'dang_bao_tri' -or
        (Get-Service).StartType -ne 'Disabled') { throw 'Thiếu dấu gián đoạn sau khi đã đổi dữ liệu.' }
    $markerHash = (Get-FileHash -LiteralPath $pending).Hash
    $scmHash = (Get-FileHash -LiteralPath $fixture.ScmFile).Hash
    Run-Check
    if ($script:CheckExit -ne 1 -or $script:CheckReport -notmatch '\[KHÔNG ĐẠT\].*Cập nhật bị ngắt sau khi đã thay dữ liệu.*KHÔNG dùng phần mềm.*người hỗ trợ' -or
        (Get-FileHash -LiteralPath $pending).Hash -ne $markerHash -or (Get-FileHash -LiteralPath $fixture.ScmFile).Hash -ne $scmHash -or
        $fixture.Tasks.Values -contains $true -or -not $fixture.Firewall) { throw 'KIEM_TRA đã đổi cấu hình khi dữ liệu chưa được xác nhận.' }

    # Gián đoạn ngay sau khi SCM đã chuyển Manual trong Start-Service.
    @{ Mode = 'Manual'; Delayed = $true } | ConvertTo-Json | Set-Content -LiteralPath $fixture.ScmFile -Encoding UTF8
    $fixture.RecoveryInProgress = $true
    Run-Check
    $fixture.RecoveryInProgress = $false
    if ($script:CheckExit -ne 1 -or (Get-Service).StartType -ne 'Disabled' -or
        (Get-FileHash -LiteralPath $pending).Hash -ne $markerHash -or $fixture.Tasks.Values -contains $true -or -not $fixture.Firewall) {
        throw 'KIEM_TRA không khóa lại được Manual sau gián đoạn khi bật web.'
    }
    $scmHash = (Get-FileHash -LiteralPath $fixture.ScmFile).Hash

    $window = @{ Name = 'MinhDuc'; Paths = $fixture.Paths; FirewallReady = $true }
    Set-MinhDucUpdatePhase -Window $window -Phase da_chot
    $markerHash = (Get-FileHash -LiteralPath $pending).Hash
    $fixture.RequireStartupLast = $true
    foreach ($fault in 'FailTasks', 'FailFirewall') {
        $fixture[$fault] = $true
        Run-Check
        $expected = if ($fault -eq 'FailTasks') { 'lịch sao lưu' } else { 'tường lửa' }
        if ($script:CheckExit -ne 1 -or $script:CheckReport -notmatch $expected -or
            (Get-FileHash -LiteralPath $pending).Hash -ne $markerHash -or (Get-FileHash -LiteralPath $fixture.ScmFile).Hash -ne $scmHash -or
            -not $fixture.Firewall -or $fixture.Tasks.daily -ne ($fault -eq 'FailFirewall') -or $fixture.Tasks['daily - Chay bu']) {
            throw "Lỗi $fault không được phép trả startup hoặc xóa dấu."
        }
        $fixture[$fault] = $false
    }
    Run-Check
    if ($script:CheckExit -ne 2 -or (Get-Service).StartType -ne 'Automatic' -or -not (Get-MinhDucDelayedAutoStart MinhDuc) -or
        $fixture.Firewall -or -not $fixture.Tasks.daily -or $fixture.Tasks['daily - Chay bu'] -or
        (Test-Path -LiteralPath $pending)) { throw 'KIEM_TRA chưa trả đủ cấu hình sau khi đã chốt.' }
    $null = New-Item -ItemType File -Path $fixture.Paths.ClinicEnv, $fixture.Paths.VenvPython
    foreach ($enabled in @($true, $false, $null)) {
        $fixture.BootTaskEnabled = $enabled
        Run-Check
        $expectedExit = if ($enabled) { 0 } else { 1 }
        $taskLine = if ($enabled) { '\[ĐẠT\] Lịch tự gỡ bảo trì' } elseif ($null -eq $enabled) { 'Thiếu lịch tự gỡ bảo trì' } else { 'Lịch tự gỡ bảo trì .* đang tắt' }
        if ($script:CheckExit -ne $expectedExit -or $script:CheckReport -notmatch $taskLine) { throw 'KIEM_TRA báo sai trạng thái tác vụ tự gỡ bảo trì.' }
    }

    $bootEntry = Join-Path $root 'TuGoBaoTri.ps1'
    $bootSource = Get-Content -LiteralPath (Join-Path $windows 'TuGoBaoTri.ps1') -Raw -Encoding UTF8
    $bootSource = $bootSource.Replace('$clock = [Diagnostics.Stopwatch]::StartNew()', '$clock = $fixture.BootClock')
    $bootSource = $bootSource.Replace("[Environment]::GetFolderPath('CommonDesktopDirectory')", '$fixture.Paths.Data')
    Set-Content -LiteralPath $bootEntry -Value ($bootSource -replace '(?m)^    Import-Module .*$', '') -Encoding UTF8
    $bootLog = Join-Path $root 'nhatky/tu-go-bao-tri.log'
    New-Item -ItemType Directory -Path (Split-Path $bootLog) | Out-Null
    $fixture.RequireStartupLast = $false
    foreach ($boot in @(
        @{ Phase = ''; Status = '-'; Exit = 0; Message = 'Không có tệp đánh dấu' },
        @{ Phase = 'chua_doi_du_lieu'; Status = 'dang_bao_tri'; Restore = $true; Exit = 0; Message = 'HTTPS nội bộ đạt' },
        @{ Phase = 'da_chot'; Status = 'dang_bao_tri'; Restore = $true; Exit = 0; Message = 'HTTPS nội bộ đạt' },
        @{ Phase = 'da_doi_du_lieu'; Status = 'dang_bao_tri'; Exit = 1; Message = 'Cập nhật bị ngắt sau khi đã thay dữ liệu' },
        @{ Phase = 'da_doi_du_lieu'; Status = 'da_quay_ve'; Exit = 1; Message = 'Cập nhật bị ngắt sau khi đã thay dữ liệu' },
        @{ Phase = 'chua_doi_du_lieu'; Status = 'quay_ve_that_bai'; Exit = 1; Message = 'Quay về bản cũ chưa đạt' },
        @{ Phase = 'chua_doi_du_lieu'; Status = 'dang_bao_tri'; Busy = $true; Exit = 52; Message = 'Đang có bảo trì khác' },
        @{ Phase = 'da_chot'; Status = 'dang_bao_tri'; Restore = $true; FailHttps = $true; Exit = 1; Message = 'HTTPS nội bộ chưa đạt' }
    )) {
        if (Test-Path -LiteralPath $pending) { Remove-Item -LiteralPath $pending -Force }
        $fixture.Tasks = @{ daily = $false; 'daily - Chay bu' = $false }
        $fixture.Firewall = $true
        Reset-BootFixture
        if ($boot['FailHttps']) {
            # Cấu hình đã được trả muộn. Lần kiểm HTTPS còn thời gian, nhưng hết thời gian để chờ lần kế tiếp.
            $fixture.BootClock.Elapsed = [timespan]::FromSeconds(470)
            $fixture.HttpsOk = $false
        }
        @{ Mode = 'Disabled'; Delayed = $false } | ConvertTo-Json | Set-Content -LiteralPath $fixture.ScmFile -Encoding UTF8
        $scmHash = (Get-FileHash -LiteralPath $fixture.ScmFile).Hash
        if ($boot.Phase) {
            $marker.Phase = $boot.Phase
            $marker.Status = $boot.Status
            Write-MinhDucServiceStartModeMarker $pending $marker
            $markerHash = (Get-FileHash -LiteralPath $pending).Hash
        }
        $busyLock = if ($boot['Busy']) { Open-MinhDucServiceStartModeLock $fixture.Paths.MaintenanceLockBase }
        try { & $bootEntry -ThuMucMa $root -ThuMucDuLieu $root }
        finally { if ($busyLock) { $busyLock.Dispose() } }
        $bootExit = $LASTEXITCODE
        $logLine = Get-Content -LiteralPath $bootLog -Encoding UTF8 -Tail 1
        $phaseLog = if ($boot.Phase -and -not $boot['Busy']) { $boot.Phase } else { '-' }
        $statusLog = if ($boot['Busy']) { '-' } else { $boot.Status }
        if ($bootExit -ne $boot.Exit -or $logLine -notlike "[[]*UTC+7] Phase=$phaseLog Status=$statusLog Mã=$($boot.Exit) *$($boot.Message)*") {
            throw "Sai kết quả tự gỡ ở $($boot.Phase)/$($boot.Status) (mã $bootExit): $logLine"
        }
        $expectedChecks = if ($boot.Exit -eq 0) { 1 } else { 0 }
        if ($fixture.BootDataChecks -ne $expectedChecks) { throw 'Gọi kiểm tra dữ liệu sai trạng thái bảo trì.' }
        $expectedCalls = if ($boot['Restore']) { 1 } else { 0 }
        if ($fixture.BootStartAttempts -ne $expectedCalls) { throw 'Số lần gọi Start-Service không khớp ca kiểm cũ.' }
        $expectedSleeps = if ($boot['Busy']) { '60,60,60,60,60' } else { '' }
        if (($fixture.BootSleeps -join ',') -ne $expectedSleeps) { throw 'Số lần hoặc thời gian chờ lấy khóa không đúng.' }
        if ($boot['Restore']) {
            if ($fixture.ServiceStarts -ne 1 -or $fixture.HttpsChecks -ne 1 -or (Test-Path -LiteralPath $pending) -or
                (Get-Service).StartType -ne 'Automatic' -or -not (Get-MinhDucDelayedAutoStart MinhDuc) -or
                $fixture.Firewall -or -not $fixture.Tasks.daily -or $fixture.Tasks['daily - Chay bu']) {
                throw "Tự gỡ chưa trả đủ bảo trì hoặc kiểm HTTPS ở $($boot.Phase)."
            }
        } elseif ($fixture.ServiceStarts -ne 0 -or $fixture.HttpsChecks -ne 0 -or
            (Get-FileHash -LiteralPath $fixture.ScmFile).Hash -ne $scmHash -or -not $fixture.Firewall -or $fixture.Tasks.Values -contains $true -or
            $(if ($boot.Phase) { (Get-FileHash -LiteralPath $pending).Hash -ne $markerHash } else { Test-Path -LiteralPath $pending })) {
            throw "Tự gỡ đã đổi dịch vụ, lịch, tường lửa hoặc dấu ở $($boot.Phase)/$($boot.Status)."
        }
    }
    foreach ($retryCase in @(
        @{ StartFailures = 2; HttpsFailures = 0; ReleaseAfter = 0; Attempts = 3; Probes = '120'; Exit = 0; Sleeps = '120,120'; Codes = '1,1,0' },
        @{ StartFailures = 4; HttpsFailures = 0; ReleaseAfter = 0; Attempts = 4; Probes = ''; Exit = 1; Sleeps = '120,120,120'; Codes = '1,1,1,1' },
        @{ StartFailures = 0; HttpsFailures = 0; ReleaseAfter = 2; Attempts = 1; Probes = '120'; Exit = 0; Sleeps = '60,60'; Codes = '52,52,0' },
        @{ StartFailures = 0; HttpsFailures = 2; ReleaseAfter = 0; Attempts = 3; Probes = '120,120,120'; Exit = 0; Sleeps = '120,120'; Codes = '1,1,0' },
        @{ StartFailures = 0; HttpsFailures = 4; ReleaseAfter = 2; Attempts = 3; Probes = '120,120,97'; Exit = 1; Sleeps = '60,60,120,120'; Codes = '52,52,1,1,1' }
    )) {
        Reset-BootFixture
        $fixture.BootStartFailures = $retryCase.StartFailures
        $fixture.BootHttpsFailures = $retryCase.HttpsFailures
        $fixture.BootReleaseAfter = $retryCase.ReleaseAfter
        $fixture.Tasks = @{ daily = $false; 'daily - Chay bu' = $false }
        $fixture.Firewall = $true
        @{ Mode = 'Disabled'; Delayed = $false } | ConvertTo-Json | Set-Content -LiteralPath $fixture.ScmFile -Encoding UTF8
        $marker.Phase = 'chua_doi_du_lieu'
        $marker.Status = 'dang_bao_tri'
        Write-MinhDucServiceStartModeMarker $pending $marker
        Remove-Item -LiteralPath $bootLog
        $fixture.BootLock = if ($retryCase.ReleaseAfter) { Open-MinhDucServiceStartModeLock $fixture.Paths.MaintenanceLockBase }
        try { & $bootEntry -ThuMucMa $root -ThuMucDuLieu $root }
        finally { if ($fixture.BootLock) { $fixture.BootLock.Dispose() } }
        $bootExit = $LASTEXITCODE
        $lines = @(Get-Content -LiteralPath $bootLog -Encoding UTF8)
        $codes = @($lines | ForEach-Object {
            if ($_ -notmatch '\[.*UTC\+7\] Phase=\S+ Status=\S+ Mã=(\d+) Lần ') { throw "Thiếu thông tin lần thử: $_" }
            $Matches[1]
        })
        if ($bootExit -ne $retryCase.Exit -or $fixture.BootStartAttempts -ne $retryCase.Attempts -or
            ($fixture.BootProbes -join ',') -ne $retryCase.Probes -or ($fixture.BootSleeps -join ',') -ne $retryCase.Sleeps -or
            $fixture.BootClock.Elapsed.TotalMinutes -gt 12 -or ($fixture.BootModeChanges -join ',') -ne 'Automatic' -or
            ($codes -join ',') -ne $retryCase.Codes -or (Test-Path -LiteralPath $pending) -or
            (Get-Service).StartType -ne 'Automatic' -or -not (Get-MinhDucDelayedAutoStart MinhDuc) -or
            $fixture.Firewall -or -not $fixture.Tasks.daily -or $fixture.Tasks['daily - Chay bu']) {
            throw "Sai hành vi thử lại tự gỡ bảo trì ở ca $($retryCase.Codes)."
        }
    }
    # Mô phỏng tác vụ khác chen vào sau khi bước gỡ bảo trì của lần bật máy đã xong.
    function Resume-MinhDucServiceStartMode {
        param($Paths, $ScriptName, [switch]$AtStartup, $RecoveryInfo, $AfterRestore)
        if ($fixture.BootDataBusy -eq 'Pending') {
            Write-MinhDucServiceStartModeMarker $Paths.ServiceStartModePending $marker
        }
    }
    $dataLog = Join-Path $root 'nhatky/kiem-tra-sau-mat-dien.log'
    $dataStatus = Join-Path $root 'kiem-tra-sau-mat-dien.json'
    $dataAlert = Join-Path $root 'CANH BAO DU LIEU - Phong kham Minh Duc.txt'
    $busyMessage = 'Chưa kiểm tra được dữ liệu sau khi bật máy vì đang có bảo trì khác. Khi bảo trì xong, khởi động lại máy chủ hoặc gọi người hỗ trợ.'
    foreach ($case in @(
        @{ Busy = 'Lock'; Release = 0; Elapsed = 0; Sleeps = '5,5' },
        @{ Busy = 'Pending'; Release = 0; Elapsed = 0; Sleeps = '5,5' },
        @{ Busy = 'Lock'; Release = 0; Elapsed = 717; Sleeps = '' },
        @{ Busy = 'Lock'; Release = 1; Elapsed = 0; Sleeps = '5' },
        @{ Busy = 'Pending'; Release = 1; Elapsed = 0; Sleeps = '5' }
    )) {
        Reset-BootFixture
        Remove-Item -LiteralPath $dataLog, $dataStatus, $dataAlert, $pending -ErrorAction SilentlyContinue
        $fixture.BootDataBusy = $case.Busy
        $fixture.BootClock.Elapsed = [timespan]::FromSeconds($case.Elapsed)
        $fixture.BootLock = $null
        if ($case.Busy -eq 'Lock') {
            $fixture.BootLock = Open-MinhDucServiceStartModeLock $fixture.Paths.MaintenanceLockBase
            $fixture.BootReleaseAfter = $case.Release
        } else {
            $fixture.BootClearPendingAfter = $case.Release
        }
        try {
            if (-not $case.Release) { Set-Content -LiteralPath $dataStatus -Value '{}' -Encoding UTF8 }
            & $bootEntry -ThuMucMa $root -ThuMucDuLieu $root
            if ($LASTEXITCODE -ne 0 -or ($fixture.BootSleeps -join ',') -ne $case.Sleeps -or
                $fixture.BootClock.Elapsed.TotalSeconds -gt 720) {
                throw "Thử lại kiểm tra dữ liệu sai ngân sách thời gian ở ca $($case.Busy)."
            }
            if ($case.Release) {
                if ($fixture.BootDataChecks -ne 1 -or (Test-Path -LiteralPath $dataLog) -or
                    (Test-Path -LiteralPath $dataStatus) -or (Test-Path -LiteralPath $dataAlert)) {
                    throw "Chưa kiểm tra lại sau khi hết bận ở ca $($case.Busy)."
                }
            } else {
                $status = Get-Content -LiteralPath $dataStatus -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($fixture.BootDataChecks -ne 0 -or ($status.warnings -join '') -cne $busyMessage -or
                    -not (Get-Content -LiteralPath $dataLog -Encoding UTF8 -Tail 1).EndsWith($busyMessage) -or
                    (Get-Content -LiteralPath $dataAlert -Encoding UTF8) -cne $busyMessage) {
                    throw "Thiếu cảnh báo khi kiểm tra dữ liệu vẫn bận ở ca $($case.Busy)."
                }
            }
        } finally {
            if ($fixture.BootLock) { $fixture.BootLock.Dispose() }
        }
    }
    Write-Output 'PASS: startup data check retries a busy lock or pending marker and warns when still busy'
    Write-Output 'PASS: service startup recovery; data change holds maintenance; committed release retries tasks then firewall then startup'
} finally { Remove-Item -LiteralPath $root -Recurse -Force }
