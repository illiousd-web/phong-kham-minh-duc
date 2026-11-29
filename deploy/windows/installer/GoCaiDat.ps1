$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'MinhDuc.Install.psm1') -Force -DisableNameChecking
$paths = Get-MinhDucPaths
$names = Get-MinhDucNames
$log = Join-Path $paths.Journal ('go-cai-dat-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.log')
$lock = $null

try {
    New-Item -ItemType Directory -Path $paths.Journal -Force | Out-Null
    Start-Transcript -LiteralPath $log | Out-Null
    $lock = Open-MinhDucServiceStartModeLock $paths.MaintenanceLockBase
    if (Test-Path -LiteralPath $paths.ServiceStartModePending) {
        throw 'Phần mềm đang ở trạng thái bảo trì. Hãy chạy KIEM_TRA.bat hoặc liên hệ người hỗ trợ trước khi gỡ.'
    }

    # Chỉ dừng công việc của Minh Đức, cho phiên sao lưu đang chạy hoàn thành.
    $backupTasks = @(Get-MinhDucBackupTaskSnapshot)
    Suspend-MinhDucBackupTasks -WaitForIdle
    $service = Get-Service -Name $names.Service -ErrorAction SilentlyContinue
    if ($service) {
        if ($service.Status -ne 'Stopped') {
            Stop-Service -InputObject $service -NoWait
            $service.WaitForStatus('Stopped', (Get-MinhDucServiceStopWait))
        }
        Wait-MinhDucVenvPythonExit -Venv $paths.Venv -ClinicEnv $paths.ClinicEnv
        & sc.exe delete $names.Service
        if ($LASTEXITCODE) { throw ('Chưa gỡ được dịch vụ Minh Đức, mã ' + $LASTEXITCODE) }
    }
    $tasks = @($backupTasks | ForEach-Object { $_.Name }) + @($names.StartupRecoveryTask)
    foreach ($name in $tasks) {
        if (Get-MinhDucScheduledTask -Name $name) {
            Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false
        }
    }
    $firewallNames = @($names.FirewallWeb, $names.FirewallPg)
    Get-NetFirewallRule -Group $names.FirewallGrp -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -in $firewallNames } | Remove-NetFirewallRule
    $share = Get-SmbShare -Name $names.Share -ErrorAction SilentlyContinue
    if ($share -and $share.Path -eq $paths.Share) { $share | Remove-SmbShare -Force }

    # Chỉ xóa các tệp chương trình đúng với gói cài. Không xóa đệ quy thư mục mã hoặc dữ liệu.
    $manifest = Join-Path $PSScriptRoot 'minhduc-program-files.txt'
    $directories = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($line in Get-Content -LiteralPath $manifest -Encoding UTF8) {
        $hash, $relative = $line -split ' ', 2
        $item = Get-Item -LiteralPath $paths.Code -Force -ErrorAction SilentlyContinue
        foreach ($part in $relative.Split('/')) {
            if (-not $item -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                $item = $null
                break
            }
            $item = Get-Item -LiteralPath (Join-Path $item.FullName $part) -Force -ErrorAction SilentlyContinue
        }
        if ($item -is [IO.FileInfo] -and -not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -and
            (Get-FileHash -LiteralPath $item.FullName).Hash -eq $hash) {
            Remove-Item -LiteralPath $item.FullName -Force
            for ($parent = $item.Directory; $parent.FullName -ne $paths.Code; $parent = $parent.Parent) {
                $null = $directories.Add($parent.FullName)
            }
        }
    }
    foreach ($dir in $directories | Sort-Object Length -Descending) {
        if (-not (Get-ChildItem -LiteralPath $dir -Force | Select-Object -First 1)) {
            [IO.Directory]::Delete($dir, $false)
        }
    }
    foreach ($folder in 'CommonDesktopDirectory', 'CommonPrograms') {
        $link = Join-Path ([Environment]::GetFolderPath($folder)) $names.Shortcut
        if (Test-Path -LiteralPath $link) { Remove-Item -LiteralPath $link -Force }
    }
    Write-Host 'Đã gỡ chương trình và lối tắt. Dữ liệu, sao lưu và PostgreSQL được giữ lại.'
    exit 0
} catch {
    Write-Host ('Gỡ chương trình chưa hoàn tất: ' + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    if ($lock) { $lock.Dispose() }
    if (Test-Path -LiteralPath $log) { Stop-Transcript | Out-Null }
}
