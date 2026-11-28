# Dùng đúng dịch vụ và CSDL giả lập vừa cài trên Windows CI.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:OS -ne 'Windows_NT' -or -not $env:RUNNER_TEMP) {
    throw 'Chỉ diễn tập mất điện trên Windows CI giả lập.'
}
Import-Module C:\MinhDuc\deploy\windows\MinhDuc.Install.psm1 -Force -DisableNameChecking
$paths = Get-MinhDucPaths
$names = Get-MinhDucNames
$origin = (Read-EnvFile -Path $paths.ClinicEnv)['CLINIC_ORIGIN']
$alert = Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) 'CANH BAO DU LIEU - Phong kham Minh Duc.txt'
$journal = Join-Path $paths.Journal 'kiem-tra-sau-mat-dien.log'
$fixture = Join-Path $PSScriptRoot 'windows_power_loss.py'
$worker = $null

function Invoke-R1([string]$Step) {
    & $paths.VenvPython $fixture $Step --alert $alert
    if ($LASTEXITCODE -ne 0) { throw "Ca thử mất điện thất bại ở bước $Step." }
}

function Get-Descendants($Parent, $Processes) {
    foreach ($child in $Processes | Where-Object {
        $_.ParentProcessId -eq $Parent.ProcessId -and $_.CreationDate -ge $Parent.CreationDate
    }) {
        $child
        Get-Descendants $child $Processes
    }
}

function Invoke-StartupTask {
    $lines = if (Test-Path -LiteralPath $journal) { @(Get-Content -LiteralPath $journal -Encoding UTF8).Count } else { 0 }
    Start-ScheduledTask -TaskName $names.StartupRecoveryTask -TaskPath '\'
    $deadline = (Get-Date).AddSeconds(75)
    do {
        Start-Sleep -Milliseconds 250
        $task = Get-MinhDucScheduledTask -Name $names.StartupRecoveryTask
        $count = if (Test-Path -LiteralPath $journal) { @(Get-Content -LiteralPath $journal -Encoding UTF8).Count } else { 0 }
        if ($task.State -eq 'Ready' -and $count -gt $lines) {
            $info = Get-ScheduledTaskInfo -TaskName $names.StartupRecoveryTask -TaskPath '\'
            if ($info.LastTaskResult -ne 0) { throw "Tác vụ bật máy trả mã $($info.LastTaskResult)." }
            return
        }
    } while ((Get-Date) -lt $deadline)
    throw 'Tác vụ bật máy chưa ghi thêm kết quả kiểm tra dữ liệu.'
}

function Start-ClinicServices {
    foreach ($name in $names.PgService, $names.Service) {
        $service = Get-Service -Name $name
        if ($service.Status -eq 'StopPending') {
            $service.WaitForStatus('Stopped', (Get-MinhDucServiceStopWait))
        }
        Start-Service -Name $name -ErrorAction Stop
    }
    if (-not (Wait-Https -Origin $origin -Seconds 120 -LocalOnly)) { throw 'HTTPS chưa chạy lại sau diễn tập.' }
}

try {
    Invoke-R1 'prepare'
    $worker = Start-Process -FilePath $paths.VenvPython -ArgumentList @('"' + $fixture + '"', 'write') -PassThru
    Invoke-R1 'waiting'

    $processes = @(Get-CimInstance Win32_Process)
    $pgService = Get-CimInstance Win32_Service -Filter "Name='$($names.PgService)'"
    $webService = Get-CimInstance Win32_Service -Filter "Name='$($names.Service)'"
    $engine = [int](Get-Content -LiteralPath (Join-Path $paths.PgData 'postmaster.pid') -TotalCount 1)
    $pgWrapper = $processes | Where-Object ProcessId -eq $pgService.ProcessId
    $webWrapper = $processes | Where-Object ProcessId -eq $webService.ProcessId
    $pgChildren = @(Get-Descendants $pgWrapper $processes | Where-Object Name -eq 'postgres.exe')
    $webChildren = @(Get-Descendants $webWrapper $processes | Where-Object Name -eq 'python.exe')
    if ($engine -notin $pgChildren.ProcessId -or -not $webChildren.Count) {
        throw 'Chưa xác định được PostgreSQL hoặc tiến trình Python của dịch vụ Minh Đức.'
    }
    $others = @(@($pgChildren.ProcessId) + $pgService.ProcessId + $webService.ProcessId + @($webChildren.ProcessId) |
        Where-Object { $_ -ne $engine } | Sort-Object -Unique)
    $postmaster = Get-Process -Id $engine
    $otherProcesses = @(Get-Process -Id $others -ErrorAction SilentlyContinue)
    $targets = @($postmaster) + $otherProcesses
    # Giữ handle của từng tiến trình gốc. PID có thể được cấp cho tiến trình mới.
    foreach ($target in $targets) { $null = $target.Handle }
    # Dừng cứng tiến trình; không gửi lệnh dừng dịch vụ và không cho PostgreSQL checkpoint.
    Stop-Process -InputObject $postmaster -Force
    Stop-Process -InputObject $otherProcesses -Force -ErrorAction SilentlyContinue
    $stopping = [Diagnostics.Stopwatch]::StartNew()
    foreach ($target in $targets) {
        $remaining = [math]::Max(0, 5000 - $stopping.ElapsedMilliseconds)
        if (-not $target.WaitForExit($remaining)) {
            throw "Tiến trình $($target.ProcessName) PID $($target.Id) chưa thoát sau khi dừng cứng."
        }
    }

    Start-ClinicServices
    $newEngine = [int](Get-Content -LiteralPath (Join-Path $paths.PgData 'postmaster.pid') -TotalCount 1)
    if ($newEngine -eq $engine) { throw 'PostgreSQL vẫn dùng tiến trình cũ.' }
    Invoke-R1 'verify-transactions'
    Invoke-StartupTask
    Invoke-R1 'normal'

    Invoke-R1 'mismatch'
    Invoke-StartupTask
    Invoke-R1 'abnormal'

    Invoke-R1 'clear'
    Invoke-StartupTask
    Invoke-R1 'normal'
} finally {
    if ($worker -and -not $worker.HasExited) { $worker.Kill(); $worker.WaitForExit() }
    Start-ClinicServices
    Invoke-R1 'cleanup'
}
