param([Parameter(Mandatory)][ValidateSet('Links', 'Uninstall')][string]$Mode)

$ErrorActionPreference = 'Stop'
$uninstallKey = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MinhDuc.Clinic.Windows_is1'
$registration = Get-ItemProperty -LiteralPath $uninstallKey -Name UninstallString
# Inno appends /LOG to the registered command when UninstallLogging is enabled.
if ($registration.UninstallString -notmatch '^"([^"]+)"(?:\s|$)') { throw 'Invalid registered uninstall command' }
$uninstaller = $Matches[1]
if (-not (Test-Path -LiteralPath $uninstaller -PathType Leaf)) { throw "Registered uninstaller is missing: $uninstaller" }
$shortcutName = 'Phòng khám Minh Đức.lnk'
$desktop = [Environment]::GetFolderPath('CommonDesktopDirectory')
$start = [Environment]::GetFolderPath('CommonPrograms')
$desktopLink = Join-Path $desktop $shortcutName
$startLink = Join-Path $start $shortcutName

if ($Mode -eq 'Links') {
    $links = @(Get-ChildItem -LiteralPath $desktop -Filter 'Ph*ng kh*m Minh *.lnk' -File)
    if ($links.Count -ne 1 -or $links[0].Name -cne $shortcutName) { throw 'Expected exactly one original Desktop link' }
    if (-not (Test-Path -LiteralPath $startLink -PathType Leaf)) { throw 'Missing Start link' }
    if ((Get-FileHash -LiteralPath $desktopLink).Hash -ne (Get-FileHash -LiteralPath $startLink).Hash) {
        throw 'The Start shortcut is not a copy of the application shortcut'
    }
    # WScript.Shell opens ANSI paths only. Read the shortcut through a temporary ASCII name.
    $copy = Join-Path $env:RUNNER_TEMP 'minhduc-shortcut.lnk'
    Copy-Item -LiteralPath $startLink -Destination $copy -Force
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($copy)
    if (-not (Test-Path -LiteralPath $shortcut.TargetPath -PathType Leaf) -or $shortcut.Arguments -notmatch '^--app=https://') {
        throw 'Shortcut does not open the clinic HTTPS application'
    }
    Write-Output 'PASS: one Desktop link and one Start link both open the HTTPS app'
    return
}

$data = 'C:\ProgramData\MinhDuc'
$code = 'C:\MinhDuc'
$py = Join-Path $code '.venv\Scripts\python.exe'
$databaseBefore = & $py .github\scripts\windows_e2e.py count | Select-Object -Last 1
if ($LASTEXITCODE -or -not $databaseBefore) { throw 'Could not read the database before uninstall' }

$keep = @("$data\clinic.env", "$data\quantri\backup.key", "$data\caidat\ui_settings.json")
$backups = @(Get-ChildItem -LiteralPath "$data\backups" -Filter '*.mdbackup' -File)
if (-not $backups.Count) { throw 'Missing real encrypted backup in the uninstall fixture' }
$keep += $backups.FullName
foreach ($dir in "$data\attachments", "$code\data", "$code\du_lieu", "$code\backups") {
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    $fixture = Join-Path $dir 'uninstall-ci-only.txt'
    Set-Content -LiteralPath $fixture -Value 'Synthetic uninstall retention fixture'
    $keep += $fixture
}
$hashes = Get-FileHash -LiteralPath $keep
$log = Join-Path $env:RUNNER_TEMP 'minhduc-uninstall.log'
Import-Module (Join-Path $PSScriptRoot '../../deploy/windows/MinhDuc.Install.psm1') -Force -DisableNameChecking
$names = Get-MinhDucNames
$firewallBefore = @(Get-NetFirewallRule -Group $names.FirewallGrp)
if ($firewallBefore.Count -ne 2 -or $names.FirewallWeb -notin $firewallBefore.DisplayName -or
    $names.FirewallPg -notin $firewallBefore.DisplayName) {
    throw 'Expected exactly the two MinhDuc installer firewall rules'
}
# A rule outside the MinhDuc group with the same display name belongs to another application.
$unrelated = 'r2b-unrelated-' + [guid]::NewGuid().ToString('N')
New-NetFirewallRule -Name $unrelated -DisplayName $names.FirewallWeb -Group 'R2b-unrelated' -Direction Inbound -Action Block -Enabled False | Out-Null
try {
    $p = Start-Process -FilePath $uninstaller -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=`"$log`"" -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "Uninstaller exit $($p.ExitCode)" }
    if (Get-NetFirewallRule -Group $names.FirewallGrp -ErrorAction SilentlyContinue) {
        throw 'Uninstaller left a MinhDuc firewall rule'
    }
    if (-not (Get-NetFirewallRule -Name $unrelated -ErrorAction SilentlyContinue)) {
        throw 'Uninstaller removed an unrelated firewall rule'
    }
} finally {
    Remove-NetFirewallRule -Name $unrelated -ErrorAction SilentlyContinue
}

foreach ($path in $uninstallKey, $desktopLink, $startLink, "$code\app\main.py") {
    if (Test-Path -LiteralPath $path) { throw "Uninstaller left a program entry or file: $path" }
}
if (Get-Service -Name MinhDuc -ErrorAction SilentlyContinue) { throw 'Uninstaller left the MinhDuc service' }
if ((Get-Service -Name 'postgresql-x64-17').Status -ne 'Running') { throw 'Uninstaller stopped PostgreSQL' }
foreach ($file in $hashes) {
    if ((Get-FileHash -LiteralPath $file.Path).Hash -ne $file.Hash) { throw "Uninstaller changed data: $($file.Path)" }
}
# The uninstaller removed scripts/install_env.py from C:\MinhDuc. Use the CI
# checkout for that helper while querying the same live PostgreSQL database.
$env:MINHDUC_CODE = $env:GITHUB_WORKSPACE
$databaseAfter = & $py .github\scripts\windows_e2e.py count | Select-Object -Last 1
if ($LASTEXITCODE -or -not $databaseAfter) { throw 'Could not read the live PostgreSQL database after uninstall' }
if ($databaseAfter -ne $databaseBefore) { throw 'Uninstaller changed the live PostgreSQL database' }
Write-Output 'PASS: uninstalled program, links and MinhDuc firewall rules; preserved other rules, PostgreSQL, data and backups'
