#requires -Version 7.2
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if (!(Test-Path Env:GITHUB_SHA) -or ((git rev-parse HEAD) -ne $env:GITHUB_SHA)) {throw 'Source mismatch'}
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) {throw 'MSVC not found'}
& (Join-Path $vs 'Common7/Tools/Launch-VsDevShell.ps1') -Arch amd64 -HostArch amd64 -SkipAutomaticLocation
$helper=New-Item -ItemType Directory (Join-Path $env:RUNNER_TEMP 'media-stage')
& ./cef-browser/media/build.ps1 -Bundle $helper.FullName
rustup target add x86_64-pc-windows-msvc
if ($LASTEXITCODE) {throw 'Target installation failed'}
$env:CEF_PATH=(& ./cef-browser/tools/get-pinned-sdk.ps1 -OutputDir (Join-Path $env:RUNNER_TEMP 'next-sdk'))
$env:PATH="$env:CEF_PATH;$env:PATH"
cargo test --locked --manifest-path browser-core/Cargo.toml
if ($LASTEXITCODE) {throw 'Core tests failed'}
cargo test --locked --manifest-path cef-browser/Cargo.toml --features public-beta --lib --release --target x86_64-pc-windows-msvc
if ($LASTEXITCODE) {throw 'Windows tests failed'}
$name='Hwigoat-The-Next-1.3.1-pb-Windows-x64'
$bundle=Join-Path $env:RUNNER_TEMP $name
& ./cef-browser/tools/build-windows.ps1 -OutputDir $bundle -PublicBeta
& ./cef-browser/tools/stage-cef-158108-candidate.ps1 -Bundle $bundle -LinkSdk $env:CEF_PATH
$exe=Join-Path $bundle 'HwigoatRustCef.exe'
$manifest=Join-Path $env:RUNNER_TEMP 'pb-level.xml'
& mt.exe "-inputresource:$exe;#1" "-out:$manifest"
if ($LASTEXITCODE) {throw 'No embedded manifest'}
$level=([xml](Get-Content -Raw $manifest)).SelectSingleNode("//*[local-name()='requestedExecutionLevel']")
if ($level.level -ne 'asInvoker' -or $level.uiAccess -ne 'false'){throw 'Unexpected execution level'}
if ((Get-AuthenticodeSignature (Join-Path $bundle 'HwigoatRustCef.dll')).Status -ne 'NotSigned') {throw 'Check DLL signature and release notes'}
if (!(Test-Path "$bundle/CREDITS.html") -or !(Test-Path "$bundle/LICENSE.txt")) {throw 'License notices missing'}
$env:GITHUB_SHA | Set-Content "$bundle/SOURCE.txt" -Encoding ascii
Move-Item -LiteralPath (Join-Path $helper 'media') -Destination $bundle
New-Item -ItemType Directory 'out' | Out-Null
$zip=Join-Path $env:GITHUB_WORKSPACE "out/$name.zip"
[IO.Compression.ZipFile]::CreateFromDirectory($bundle,$zip,[IO.Compression.CompressionLevel]::Fastest,$true)
$hash=(Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash.ToLowerInvariant()
"$hash  $name.zip" | Set-Content 'out/SHA256.txt' -Encoding ascii
Get-Content 'out/SHA256.txt'
