param(
    [Parameter(Mandatory = $true)][string]$Source,
    [Parameter(Mandatory = $true)][string]$ArtifactDirectory
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path "$PSScriptRoot\..\..").Path
$code = 'C:\MinhDuc'
$data = 'C:\ProgramData\MinhDuc'
# This drill removes the hosted image's PostgreSQL and installs to fixed paths.
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or (Test-Path $code) -or (Test-Path $data)) {
    throw 'The upgrade matrix requires a clean GitHub-hosted Windows VM'
}
$work = Join-Path $env:RUNNER_TEMP 'minhduc-upgrade-matrix'
$probe = Join-Path $PSScriptRoot 'windows_upgrade_data.py'
$installedPython = Join-Path $code '.venv\Scripts\python.exe'
$fixture = Join-Path $work 'synthetic-fixture.json'
$installerModule = 'deploy\windows\MinhDuc.Install.psm1'
$resultFile = Join-Path $data 'capnhat\ket-qua-cap-nhat.json'

function Invoke-Checked {
    param([Parameter(Mandatory = $true)][string]$Command, [string[]]$Arguments, [int[]]$Expected = @(0))
    & $Command @Arguments | Out-Host
    if ($LASTEXITCODE -notin $Expected) { throw "$Command exit $LASTEXITCODE (expected $($Expected -join ', '))" }
    return $LASTEXITCODE
}

[string]$runnerPython = ''
if ($env:pythonLocation) {
    $runnerPython = Join-Path $env:pythonLocation 'python.exe'
} else {
    $runnerPython = Get-Command python.exe -CommandType Application -All -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty Source |
        Where-Object { $_ -notmatch '[\\/]WindowsApps[\\/]' -and (Test-Path -LiteralPath $_ -PathType Leaf) } |
        Select-Object -First 1
}
if (-not $runnerPython -or $runnerPython -match '[\\/]WindowsApps[\\/]' -or
    -not (Test-Path -LiteralPath $runnerPython -PathType Leaf)) {
    throw 'No valid runner Python found. Check actions/setup-python and pythonLocation. WindowsApps aliases are excluded.'
}
$testRequirements = Join-Path $repo 'requirements-test.lock'
try {
    [void](Invoke-Checked $runnerPython @('-m', 'pip', 'install', '-r', $testRequirements))
    [void](Invoke-Checked $runnerPython @('-c', 'import httpx, psycopg'))
} catch {
    throw "Upgrade matrix runner Python preflight failed ($runnerPython). It must install requirements-test.lock and import httpx and psycopg. $($_.Exception.Message)"
}
New-Item -ItemType Directory -Path $work | Out-Null

function Get-TaskState {
    Import-Module (Join-Path $code $installerModule) -Force -DisableNameChecking
    $tasks = @(Get-MinhDucBackupTaskSnapshot | Sort-Object Name)
    if ($tasks.Count -ne 2) { throw 'Expected two backup tasks on the matrix fixture' }
    @($tasks | ForEach-Object {
        [pscustomobject]@{ Name = $_.Name; Enabled = $_.Enabled; Signature = (Get-MinhDucBackupTaskSignature $_.Xml) }
    }) | ConvertTo-Json -Depth 3 -Compress
}

function Assert-Result([string]$Expected) {
    $result = Get-Content -LiteralPath $resultFile -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($result.status -ne $Expected) { throw "Expected $Expected, got $($result.status)" }
    if ((Get-Service MinhDuc).Status -ne 'Running') { throw 'Expected the MinhDuc service to be running' }
    if ((Get-FileHash -LiteralPath "$data\tls\ca.crt").Hash -ne $caHash) { throw 'The existing clinic CA changed' }
}

function Write-MeasurementSummary([string[]]$Lines) {
    try {
        Add-Content -Encoding UTF8 -Path $env:GITHUB_STEP_SUMMARY -Value $Lines
    } catch {
        Write-Warning "Cannot write HTTPS downtime summary: $($_.Exception.Message)"
    }
}

function Invoke-Measured([string]$Name, [scriptblock]$Update) {
    $samples = Join-Path $work $Name
    $monitor = $null
    $ready = $false
    $measurement = 'không đo được'
    try {
        try {
            New-Item -ItemType Directory -Path $samples | Out-Null
            # The runner Python stays available across application venv replacement.
            $monitorArgs = '"{0}" measure "{1}"' -f $probe, $samples
            $monitor = Start-Process -FilePath $runnerPython -ArgumentList $monitorArgs `
                -RedirectStandardError (Join-Path $samples 'monitor-error.txt') -NoNewWindow -PassThru
            $deadline = [DateTime]::UtcNow.AddSeconds(30)
            while (-not (Test-Path -LiteralPath (Join-Path $samples 'ready'))) {
                if ($monitor.HasExited -or [DateTime]::UtcNow -ge $deadline) { throw 'No initial HTTPS sample' }
                Start-Sleep -Milliseconds 250
            }
            $ready = $true
        } catch {
            Write-Warning "HTTPS monitor startup ($Name): $($_.Exception.Message)"
        }

        & $Update
    } finally {
        try {
            if ($monitor) {
                New-Item -ItemType File -Path (Join-Path $samples 'stop') | Out-Null
                if ($ready) {
                    if (-not $monitor.WaitForExit(15000)) { throw 'Timed out waiting for monitor exit' }
                    $exitCode = $monitor.ExitCode
                    if ($null -ne $exitCode -and $exitCode -ne 0) { throw "Monitor exited with code $exitCode" }
                    # Windows PowerShell can leave ExitCode blank after WaitForExit.
                    $secondsFile = Join-Path $samples 'seconds'
                    if (-not (Test-Path -LiteralPath $secondsFile -PathType Leaf)) {
                        throw 'Monitor stopped without writing the downtime result. See monitor stderr.'
                    }
                    $seconds = (Get-Content -LiteralPath $secondsFile -Raw).Trim()
                    if ($seconds -notmatch '^[0-9]+\.[0-9]{2}$') { throw 'Invalid downtime result' }
                    $measurement = "$seconds s"
                }
            }
        } catch {
            Write-Warning "HTTPS monitor result ($Name): $($_.Exception.Message)"
        } finally {
            try {
                if ($monitor -and -not $monitor.HasExited) {
                    Stop-Process -Id $monitor.Id -Force
                    if (-not $monitor.WaitForExit(5000)) { Write-Warning "HTTPS monitor cleanup timed out ($Name)" }
                }
                $monitorError = Join-Path $samples 'monitor-error.txt'
                if ($monitor -and (Test-Path -LiteralPath $monitorError)) {
                    Get-Content -LiteralPath $monitorError -Tail 20 | Out-Host
                }
            } catch {
                Write-Warning "HTTPS monitor cleanup ($Name): $($_.Exception.Message)"
            }
        }
        Write-Output "HTTPS downtime (${Name}): $measurement"
        Write-MeasurementSummary "| $Source | $Name | $measurement |"
    }
}

try {
    Set-TimeZone -Id 'SE Asia Standard Time'
    $env:MINHDUC_ADMIN_USER = 'quantri.ci'
    $env:MINHDUC_ADMIN_NAME = 'Quan tri CI gia lap'
    $env:MINHDUC_ADMIN_PASSWORD = [guid]::NewGuid().ToString('N') + 'Ci!9x'
    Write-Output ('::add-mask::' + $env:MINHDUC_ADMIN_PASSWORD)

    # Match the fresh-install environment in windows-install-e2e.
    Get-Service -Name 'postgresql*' -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-Service $_.Name -Force -ErrorAction SilentlyContinue
        sc.exe delete $_.Name | Out-Null
    }
    Get-ChildItem 'C:\Program Files\PostgreSQL' -Directory -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item 'HKLM:\SOFTWARE\PostgreSQL' -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall' |
        Where-Object { $_.PSChildName -like 'PostgreSQL*' } |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

    $old = Join-Path $work 'source'
    [void](Invoke-Checked git @('-C', $repo, 'worktree', 'add', '--detach', $old, $Source))
    Push-Location $old
    try {
        $exit = Invoke-Checked cmd.exe @('/c', 'call deploy\windows\CAI_DAT.bat -KhongHoi -ChapNhanIPDong -PageFile Giu') @(0, 40)
    } finally {
        Pop-Location
    }
    if ($exit -eq 40) {
        [void](Invoke-Checked $runnerPython @((Join-Path $PSScriptRoot 'windows_e2e.py'), 'fresh-install-report'))
    }
    $oldCode = (Get-FileHash -LiteralPath (Join-Path $code 'app\main.py')).Hash
    $oldModule = (Get-FileHash -LiteralPath (Join-Path $code $installerModule)).Hash
    $caHash = (Get-FileHash -LiteralPath "$data\tls\ca.crt").Hash
    if ($oldCode -ne (Get-FileHash -LiteralPath (Join-Path $old 'app\main.py')).Hash -or
        $oldModule -ne (Get-FileHash -LiteralPath (Join-Path $old $installerModule)).Hash) {
        throw 'Source installation does not match the pinned commit'
    }
    $tasks = Get-TaskState
    [void](Invoke-Checked $runnerPython @($probe, 'seed-upgrade', $fixture))

    Push-Location $code
    try {
        foreach ($i in 1..2) {
            [void](Invoke-Checked $installedPython @('-m', 'scripts.with_env', "$data\clinic.env",
                'scripts.backup_job', '--key', "$data\quantri\backup.key", '--directory', "$data\backups",
                '--state', "$data\backup-status.json"))
        }
    } finally {
        Pop-Location
    }

    $fault = Join-Path $work 'fault'
    $zip = Join-Path $work 'fault.zip'
    [void](Invoke-Checked git @('-C', $repo, 'worktree', 'add', '--detach', $fault, 'HEAD'))
    Add-Content -Encoding UTF8 -LiteralPath (Join-Path $fault 'schema.postgresql.sql') -Value (
        "`nCREATE TABLE IF NOT EXISTS ci_s4b3_after_migration(id integer);")
    Add-Content -Encoding UTF8 -LiteralPath (Join-Path $fault 'app\main.py') -Value (
        "`nraise RuntimeError('CI S4b3: deliberate service start failure after migration')")
    [void](Invoke-Checked git @('-C', $fault, 'add', 'schema.postgresql.sql', 'app/main.py'))
    [void](Invoke-Checked git @('-C', $fault, '-c', 'user.name=ci', '-c', 'user.email=ci@example.invalid',
        'commit', '-qm', 'S4b3 post-migration fault fixture'))
    [void](Invoke-Checked git @('-C', $fault, 'archive', '--format=zip', '--prefix=phong-kham-minh-duc-main/',
        '-o', $zip, 'HEAD'))

    Write-MeasurementSummary @(
        '### S-4b-3: HTTPS downtime (informational)',
        '| Source | Scenario | Observed downtime |',
        '| --- | --- | --- |'
    )
    Invoke-Measured 'Post-migration rollback' {
        $bat = Join-Path $code 'deploy\windows\CAP_NHAT.bat'
        [void](Invoke-Checked cmd.exe @('/c', ('call "{0}" -KhongHoi -TepZip "{1}"' -f $bat, $zip)) @(50))
    }
    Assert-Result 'da_quay_ve'
    if ((Get-FileHash -LiteralPath (Join-Path $code 'app\main.py')).Hash -ne $oldCode -or
        (Get-FileHash -LiteralPath (Join-Path $code $installerModule)).Hash -ne $oldModule) { throw 'Old service code was not restored' }
    if ((Get-TaskState) -cne $tasks) { throw 'Backup schedules or their enabled state were not restored' }
    [void](Invoke-Checked $runnerPython @($probe, 'verify-migration-rollback', $fixture))
    [void](Invoke-Checked $runnerPython @($probe, 'compare', $fixture))

    Invoke-Measured 'EXE upgrade' {
        $exe = Join-Path $ArtifactDirectory 'CaiDat_PhongKhamMinhDuc.exe'
        $log = Join-Path $work 'exe-upgrade.log'
        $exeArgs = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="{0}"' -f $log
        $process = Start-Process -FilePath $exe -ArgumentList $exeArgs -Wait -PassThru
        if ($process.ExitCode -ne 0) { throw "Upgrade EXE exit $($process.ExitCode)" }
    }
    Assert-Result 'thanh_cong'
    # Compare Git blobs: the checkout may use CRLF where the packaged archive uses LF.
    foreach ($file in 'app/main.py', 'deploy/windows/MinhDuc.Install.psm1') {
        $expected = & git -C $repo rev-parse "HEAD:$file"
        if ($LASTEXITCODE) { throw "Cannot read HEAD:$file" }
        $deployed = & git -C $repo hash-object "--path=$file" (Join-Path $code $file)
        if ($LASTEXITCODE -or $deployed -cne $expected) { throw "EXE did not deploy $file from HEAD" }
    }
    [void](Invoke-Checked $runnerPython @($probe, 'compare-upgraded', $fixture))
} finally {
    Remove-Item -LiteralPath $fixture -Force -ErrorAction SilentlyContinue
}
