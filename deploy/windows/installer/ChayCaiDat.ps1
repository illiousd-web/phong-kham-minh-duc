[CmdletBinding()]
param([switch]$KhongHoi, [switch]$ChapNhanIPDong)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$code = 'C:\MinhDuc'
$data = 'C:\ProgramData\MinhDuc'
$log = $null
try {
    $source = Join-Path $PSScriptRoot 'nguon'
    Expand-Archive -LiteralPath (Join-Path $PSScriptRoot 'minhduc-payload.zip') -DestinationPath $source
    $windows = Join-Path $source 'deploy\windows'
    Import-Module (Join-Path $windows 'MinhDuc.Install.psm1') -Force -DisableNameChecking
    $paths = Get-MinhDucPaths -Code $code -Data $data
    $names = Get-MinhDucNames
    if (-not (Test-Path -LiteralPath $paths.Data)) {
        New-Item -ItemType Directory -Path $paths.Data | Out-Null
        Set-SecureAcl -Path $paths.Data -Directory
    }
    if (-not (Test-Path -LiteralPath $paths.Journal)) {
        New-Item -ItemType Directory -Path $paths.Journal | Out-Null
        Set-SecureAcl -Path $paths.Journal -Directory
    }
    $log = Join-Path $paths.Journal ('bo-cai-exe-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.log')
    $marker = Join-Path $paths.Data 'dang-cai-tu-exe'
    $service = Get-CimInstance Win32_Service -Filter ("Name='" + $names.Service + "'")
    if ($service) {
        $serviceExe = Join-Path $paths.ServiceDir ($names.Service + '.exe')
        $serviceXml = Join-Path $paths.ServiceDir ($names.Service + '.xml')
        if ($service.PathName.Trim('"') -ne $serviceExe -or -not (Test-Path -LiteralPath $serviceXml)) {
            throw 'Dịch vụ Minh Đức dùng thư mục khác. Hãy liên hệ người hỗ trợ để cập nhật.'
        }
        $config = [xml][IO.File]::ReadAllText($serviceXml)
        if ($config.service.workingdirectory -ne $paths.Code) {
            throw 'Thư mục mã của dịch vụ khác C:\MinhDuc. Hãy liên hệ người hỗ trợ để cập nhật.'
        }
    }

    # Các script hiện có đọc danh mục gốc ở đường dẫn này và tự kiểm SHA-256.
    Move-Item -LiteralPath (Join-Path $source 'reference') -Destination (Join-Path $source 'data')
    $arguments = @{ ThuMucMa = $code; ThuMucDuLieu = $data; KhongHoi = $KhongHoi; GoiExe = $true }
    if ($service -and -not (Test-Path -LiteralPath $marker)) {
        Add-Content -LiteralPath $log -Value 'Chạy CapNhat.ps1.' -Encoding UTF8
        Write-Host 'Đang cập nhật phần mềm Phòng khám Minh Đức...' -ForegroundColor Cyan
        $zip = Join-Path $PSScriptRoot 'MinhDuc-CapNhat.zip'
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::CreateFromDirectory($source, $zip)
        & (Join-Path $windows 'CapNhat.ps1') @arguments -TepZip $zip
        $result = $LASTEXITCODE
        $warning = if ($result -eq 8) { 108 } else { 0 }
    } else {
        New-Item -ItemType File -Path $marker -Force | Out-Null
        Add-Content -LiteralPath $log -Value 'Chạy CaiDat.ps1.' -Encoding UTF8
        Write-Host 'Đang cài phần mềm Phòng khám Minh Đức...' -ForegroundColor Cyan
        & (Join-Path $windows 'CaiDat.ps1') @arguments -ChapNhanIPDong:$ChapNhanIPDong
        $result = $LASTEXITCODE
        $warning = if ($result -eq 40) { 140 } else { 0 }
    }
    Add-Content -LiteralPath $log -Value "Mã kết quả của script: $result" -Encoding UTF8
    if ($result -ne 0 -and -not $warning) { exit $result }

    $desktopLink = Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) $names.Shortcut
    if (-not (Test-Path -LiteralPath $desktopLink -PathType Leaf)) {
        $origin = (Read-EnvFile -Path $paths.ClinicEnv)['CLINIC_ORIGIN']
        New-AppShortcut -Url $origin -Icon (Join-Path $paths.ServiceDir 'minhduc.ico') | Out-Null
    }
    $startLink = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) $names.Shortcut
    Copy-Item -LiteralPath $desktopLink -Destination $startLink -Force
    if (Test-Path -LiteralPath $marker) { Remove-Item -LiteralPath $marker -Force }
    exit $warning
} catch {
    $message = 'Không hoàn tất bộ cài: ' + $_.Exception.Message
    Write-Host $message -ForegroundColor Red
    if ($log) { Add-Content -LiteralPath $log -Value $message -Encoding UTF8 }
    exit 99
}
