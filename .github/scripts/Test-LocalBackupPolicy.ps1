param([Parameter(Mandatory = $true)][ValidateSet('Fresh','Runtime','EnableLegacy','Upgraded')] [string]$Mode)

$ErrorActionPreference = 'Stop'
Import-Module C:\MinhDuc\deploy\windows\MinhDuc.Install.psm1 -Force -DisableNameChecking
$paths = Get-MinhDucPaths
$files = @($paths.ClinicEnv, $paths.OwnerEnv)
$outside = Join-Path $env:RUNNER_TEMP 's4b2-outside'
$utf8 = New-Object Text.UTF8Encoding($false)

function Enable-Legacy($path) {
    $text = [IO.File]::ReadAllText($path)
    $text = $text.Replace("CLINIC_EXTERNAL_BACKUP=0`n", "CLINIC_EXTERNAL_BACKUP=1`n")
    $text = $text.Replace("CLINIC_BACKUP_OFFSITE_DIR=`n", "CLINIC_BACKUP_OFFSITE_DIR=$outside`n")
    $text = $text.Replace("CLINIC_REQUIRE_OFFSITE=0`n", "CLINIC_REQUIRE_OFFSITE=1`n")
    [IO.File]::WriteAllText($path, $text, $utf8)
    $config = Read-EnvFile -Path $path
    if ($config['CLINIC_EXTERNAL_BACKUP'] -ne '1' -or $config['CLINIC_REQUIRE_OFFSITE'] -ne '1' -or
        $config['CLINIC_BACKUP_OFFSITE_DIR'] -ne $outside) { throw 'Legacy fixture not enabled' }
}

if ($Mode -eq 'EnableLegacy') {
    foreach ($file in $files) { Enable-Legacy $file }
    return
}

if ($Mode -in @('Fresh', 'Upgraded')) {
    foreach ($file in $files) {
        $config = Read-EnvFile -Path $file
        if ($config['CLINIC_EXTERNAL_BACKUP'] -ne '0' -or $config['CLINIC_REQUIRE_OFFSITE'] -ne '0' -or
            -not $config.ContainsKey('CLINIC_BACKUP_OFFSITE_DIR') -or $config['CLINIC_BACKUP_OFFSITE_DIR'] -ne '') {
            throw 'Installer did not turn off both off-machine backup paths'
        }
    }
    $pattern = if ($Mode -eq 'Fresh') { 'cai-dat-*.log' } else { 'cap-nhat-*.log' }
    $log = Get-ChildItem -LiteralPath $paths.Journal -Filter $pattern | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $log -or -not (Select-String -LiteralPath $log.FullName -SimpleMatch 'Đã tắt cả hai đường sao chép ngoài máy' -Quiet)) {
        throw 'Backup policy was not logged'
    }
    return
}

New-Item -ItemType Directory -Path $outside -ErrorAction Stop | Out-Null
$previous = [IO.File]::ReadAllBytes($paths.ClinicEnv)
$report = Join-Path $env:RUNNER_TEMP 's4b2-kiem-tra.txt'
try {
    Enable-Legacy $paths.ClinicEnv
    $arguments = @('-m', 'scripts.with_env', $paths.ClinicEnv, 'scripts.backup_job',
                   '--key', $paths.BackupKey, '--state', $paths.BackupState)
    Push-Location $paths.Code
    try {
        & $paths.VenvPython @arguments --directory $paths.Backups --no-prune
        if ($LASTEXITCODE -ne 3) { throw 'Local backup must succeed with an offsite warning' }
        $status = Get-Content -LiteralPath $paths.BackupState -Raw -Encoding UTF8 | ConvertFrom-Json
        if (-not $status.offsite_blocked -or -not $status.last_success_utc) { throw 'Backup policy warning missing' }
        if (Get-ChildItem -LiteralPath $outside -Force) { throw 'Backup wrote outside the local store' }
        # KIEM_TRA is expected to return nonzero with the policy violation.
        & .\deploy\windows\KIEM_TRA.bat -KhongHoi -TepKetQua $report
        if (-not (Select-String -LiteralPath $report -SimpleMatch 'Đã chặn cấu hình sao lưu ngoài máy' -Quiet)) {
            throw 'KIEM_TRA did not report the blocked offsite configuration'
        }
        & $paths.VenvPython @arguments --directory '\\minhduc-invalid\share\backup'
        if ($LASTEXITCODE -ne 1) { throw 'UNC destination was not refused' }
        $status = Get-Content -LiteralPath $paths.BackupState -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($status.last_error -notmatch 'UNC') { throw 'UNC rejection was not reported' }
    } finally { Pop-Location }
} finally {
    [IO.File]::WriteAllBytes($paths.ClinicEnv, $previous)
}
