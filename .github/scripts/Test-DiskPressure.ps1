$ErrorActionPreference = 'Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'A disposable GitHub-hosted VM is required' }

$code = 'C:\MinhDuc'
$data = 'C:\ProgramData\MinhDuc'
$clinicEnv = Join-Path $data 'clinic.env'
$runnerPython = Join-Path $env:pythonLocation 'python.exe'
$appPython = Join-Path $code '.venv\Scripts\python.exe'
$fixture = Join-Path $env:RUNNER_TEMP 's4b4-fixture.json'
$image = Join-Path $env:RUNNER_TEMP 's4b4-data.vhdx'
$report = Join-Path $env:RUNNER_TEMP 's4b4-health.txt'
$letter = 'V'
$volume = "$($letter):\"
$simulate = $false
$original = [IO.File]::ReadAllBytes($clinicEnv)
$baseline = [IO.File]::ReadAllText($clinicEnv)
$encoding = New-Object Text.UTF8Encoding($false)
$backupDir = Join-Path $data 'backups'
$module = Join-Path $code 'deploy\windows\MinhDuc.Install.psm1'
Import-Module $module -Force -DisableNameChecking

function Invoke-Checked([string]$Exe, [string[]]$Arguments, [int]$Expected = 0) {
    & $Exe @Arguments | Out-Host
    if ($LASTEXITCODE -ne $Expected) { throw "$Exe returned $LASTEXITCODE, expected $Expected" }
}

function Set-DrillConfig([string]$Config, [int]$ReserveMiB) {
    $reserveLine = '(?m)^CLINIC_MIN_FREE_MB=[^\r\n]*'
    if ($Config -notmatch $reserveLine) { throw 'Missing space reserve setting' }
    $Config = $Config -replace $reserveLine, "CLINIC_MIN_FREE_MB=$ReserveMiB"
    [IO.File]::WriteAllText($clinicEnv, $Config, $encoding)
    Restart-Service MinhDuc -ErrorAction Stop
    $origin = (Read-EnvFile -Path $clinicEnv)['CLINIC_ORIGIN']
    if (-not (Wait-Https -Origin $origin -Seconds 60 -LocalOnly)) { throw 'HTTPS did not start for disk-pressure drill' }
}

function Invoke-Diskpart([string[]]$Commands) {
    $script = Join-Path $env:RUNNER_TEMP 's4b4-diskpart.txt'
    Set-Content -LiteralPath $script -Value $Commands -Encoding ASCII
    Invoke-Checked diskpart.exe @('/s', $script)
}

function Invoke-Backup([int]$Expected = 0) {
    Push-Location $code
    try {
        Invoke-Checked $appPython @('-m','scripts.with_env', $clinicEnv, 'scripts.backup_job',
            '--key', "$data\quantri\backup.key", '--directory', $backupDir,
            '--state', "$data\backup-status.json", '--no-prune') $Expected
    } finally { Pop-Location }
}

function Get-BackupHashes {
    Get-ChildItem -LiteralPath $backupDir -File -Filter 'minhduc-*.mdbackup*' |
        Sort-Object Name | ForEach-Object { "$($_.Name) $((Get-FileHash -LiteralPath $_.FullName).Hash)" }
}

try {
    try {
        if (Get-PSDrive -Name $letter -ErrorAction SilentlyContinue) { throw "Drive $letter is already in use" }
        Invoke-Diskpart @("create vdisk file=$([char]34)$image$([char]34) maximum=1024 type=expandable",
            "select vdisk file=$([char]34)$image$([char]34)", 'attach vdisk', 'create partition primary',
            'format fs=ntfs quick label=S4B4', "assign letter=$letter")
        if ((Get-Volume -DriveLetter $letter -ErrorAction Stop).FileSystemLabel -ne 'S4B4') {
            throw 'Dedicated VHD volume could not be verified'
        }
    } catch {
        $simulate = $true
        Write-Warning "Simulated disk pressure (reserve threshold). VHD setup failed: $($_.Exception.Message)"
        Add-Content -Path $env:GITHUB_STEP_SUMMARY -Encoding UTF8 -Value 'S-4b-4: simulated pressure. See diskpart output for VHD setup failure.'
    }

    $config = $baseline
    if (-not $simulate) {
        $sandbox = Join-Path $volume 'minhduc-test'
        New-Item -ItemType Directory -Path $sandbox, (Join-Path $sandbox 'attachments'), (Join-Path $sandbox 'logs') | Out-Null
        $tls = New-Item -ItemType Directory -Path (Join-Path $sandbox 'tls')
        Copy-Item -LiteralPath (Join-Path $data 'tls\ca.crt') -Destination $tls.FullName
        $settings = New-Item -ItemType Directory -Path (Join-Path $sandbox 'caidat')
        Copy-Item -LiteralPath (Join-Path $data 'caidat\ui_settings.json') -Destination $settings.FullName
        Invoke-Checked icacls.exe @($sandbox, '/grant', 'NT SERVICE\MinhDuc:(OI)(CI)M')
        $config = $baseline -replace '(?m)^CLINIC_DATA_DIR=[^\r\n]*', "CLINIC_DATA_DIR=$sandbox"
        $config = $config -replace '(?m)^CLINIC_UPLOAD_DIR=[^\r\n]*', "CLINIC_UPLOAD_DIR=$sandbox\attachments"
        Add-Content -Path $env:GITHUB_STEP_SUMMARY -Encoding UTF8 -Value 'S-4b-4: real disk pressure on a dedicated 1 GiB VHDX.'
    }
    Set-DrillConfig $config 256
    Invoke-Checked $runnerPython @("$PSScriptRoot\windows_upgrade_data.py", 'seed', $fixture)
    Invoke-Backup
    Invoke-Backup
    $before = @(Get-BackupHashes)
    $state = Get-Content -LiteralPath "$data\backup-status.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($state.verified_count -lt 3) { throw 'Expected at least three verified backups before pressure' }
    Invoke-Checked $runnerPython @("$PSScriptRoot\windows_disk_pressure.py", 'before', $fixture)

    if ($simulate) {
        $free = (Get-PSDrive -Name C).Free
        $reserve = [int][Math]::Ceiling($free / 1MB) + 512
        if ($reserve -gt 65536) { throw 'Free space exceeds the supported simulation reserve. See VHD failure above.' }
        Set-DrillConfig $config $reserve
    } else {
        Invoke-Checked $runnerPython @("$PSScriptRoot\windows_disk_pressure.py", 'fill', $sandbox)
    }
    Invoke-Checked $runnerPython @("$PSScriptRoot\windows_disk_pressure.py", 'full', $fixture)
    Invoke-Backup 1
    $state = Get-Content -LiteralPath "$data\backup-status.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $state.space_error -or -not $state.last_error) { throw 'Backup status did not record disk pressure' }
    $backupWarning = [string]$state.last_error
    $check = 'call "{0}\deploy\windows\KIEM_TRA.bat" -KhongHoi -TepKetQua "{1}"' -f $code, $report
    Invoke-Checked cmd.exe @('/c', $check) 1
    $health = Get-Content -LiteralPath $report -Encoding UTF8 -Raw
    if ($health -notmatch '(?m)^\[ĐẠT\s*\] Trang đăng nhập mở được qua HTTPS \(chứng chỉ hợp lệ\)\r?$') {
        throw 'KIEM_TRA did not verify the HTTPS login page'
    }
    $allowedFailures = @(
        'Sao lưu: bản mới nhất dưới 36 giờ, có từ 3 bản đã kiểm, không vượt ngân sách',
        'Ổ dữ liệu còn trống từ 20 GB'
    )
    $failures = @([regex]::Matches($health, '(?m)^\[KHÔNG ĐẠT\][ \t]+([^\r\n]+)') |
        ForEach-Object { $_.Groups[1].Value })
    $unexpected = @($failures | Where-Object { $_ -cnotin $allowedFailures })
    if ($unexpected.Count) { throw ('Unexpected KIEM_TRA failures: ' + ($unexpected -join ' | ')) }
    if ($allowedFailures[0] -cnotin $failures) { throw 'KIEM_TRA backup row should fail under pressure' }
    if (-not $health.Contains($backupWarning)) { throw 'KIEM_TRA did not report the backup pressure warning' }
    if ($health -notmatch '(?m)^Dung lượng nhật ký: tổng \d+ byte .*PostgreSQL \d+ byte') {
        throw 'KIEM_TRA did not report log usage'
    }
    if ((@(Get-BackupHashes) -join "\n") -cne ($before -join "\n")) {
        throw 'Verified backup or marker bytes changed under pressure'
    }

    if ($simulate) { Set-DrillConfig $config 256 }
    else { Remove-Item -LiteralPath (Join-Path $sandbox 's4b4-filler.bin') -Force }
    Invoke-Checked $runnerPython @("$PSScriptRoot\windows_disk_pressure.py", 'recovered', $fixture)
    Invoke-Backup
} finally {
    try {
        if ($sandbox) { Remove-Item -LiteralPath (Join-Path $sandbox 's4b4-filler.bin') -Force -ErrorAction SilentlyContinue }
        [IO.File]::WriteAllBytes($clinicEnv, $original)
        Restart-Service MinhDuc -ErrorAction Stop
    } finally {
        Remove-Item -LiteralPath $fixture -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $image) {
            Invoke-Diskpart @("select vdisk file=$([char]34)$image$([char]34)", 'detach vdisk')
            Remove-Item -LiteralPath $image -Force
        }
    }
}
