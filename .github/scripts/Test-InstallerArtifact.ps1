param([Parameter(Mandatory = $true)][string]$Directory)

$ErrorActionPreference = 'Stop'
$exe = 'CaiDat_PhongKhamMinhDuc.exe'
$manifest = 'minhduc-program-files.txt'
$expected = @(Get-Content -LiteralPath (Join-Path $Directory "$exe.sha256") -Encoding ASCII)
$actual = @(foreach ($name in $exe, $manifest) {
    $digest = (Get-FileHash -LiteralPath (Join-Path $Directory $name) -Algorithm SHA256).Hash.ToLowerInvariant()
    "$digest  $name"
})
if ($expected.Count -ne 2 -or $expected[0] -cne $actual[0] -or $expected[1] -cne $actual[1]) {
    throw 'Installer EXE or program manifest SHA-256 mismatch'
}
Write-Output 'Installer EXE and program manifest SHA-256 verified.'
