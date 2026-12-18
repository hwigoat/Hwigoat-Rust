# Create an internal validation package; this script signs, publishes and installs nothing.
param(
    [Parameter(Mandatory=$true)][string] $Executable,
    [Parameter(Mandatory=$true)][string] $OutDirectory
)
$ErrorActionPreference = 'Stop'
$source = Get-Item -LiteralPath $Executable
if ($source.PSIsContainer -or $source.Name -cne 'hwigoat-rust.exe' -or $source.Length -lt 4096 -or $source.Length -gt 150MB) {
    throw 'Expected the compiled hwigoat-rust.exe application.'
}
if (Test-Path -LiteralPath $OutDirectory) {
    throw 'Choose a new output directory; existing files will not be overwritten.'
}
$null = New-Item -ItemType Directory -Path $OutDirectory
$out = (Get-Item -LiteralPath $OutDirectory).FullName
$stage = Join-Path $out 'stage'
$evidence = Join-Path $out 'evidence'
$null = New-Item -ItemType Directory -Path $stage, $evidence
$exeName = 'Hwigoat-Browser-1.3.2-Beta-x64.exe'
$exePath = Join-Path $stage $exeName
Copy-Item -LiteralPath $source.FullName -Destination $exePath
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'beta132-README-ko.txt') -Destination (Join-Path $stage 'README-ko.txt')
$exeHash = (Get-FileHash -LiteralPath $exePath -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -LiteralPath (Join-Path $stage 'SHA256SUMS.txt') -Encoding ascii -Value "$exeHash  $exeName"
$zip = Join-Path $out 'Hwigoat-Browser-1.3.2-Beta-Windows-x64.zip'
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, [System.IO.Compression.CompressionLevel]::Optimal, $false)
$signature = Get-AuthenticodeSignature -LiteralPath $exePath
@(
    "source_commit=$env:GITHUB_SHA"
    "exe_bytes=$($source.Length)"
    "exe_sha256=$exeHash"
    "zip_bytes=$((Get-Item -LiteralPath $zip).Length)"
    "zip_sha256=$((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant())"
    "authenticode=$($signature.Status)"
    "allowlist=$exeName,README-ko.txt,SHA256SUMS.txt"
    'transport=internal Windows verification only; binaries not uploaded'
) | Set-Content -LiteralPath (Join-Path $evidence 'package.txt') -Encoding utf8
