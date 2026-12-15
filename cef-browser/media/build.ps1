param([Parameter(Mandatory)][string]$Bundle)
$ErrorActionPreference='Stop'
$version='1.0.3537.50'
$pkg="$env:RUNNER_TEMP\microsoft.web.webview2.$version.nupkg"
curl.exe --proto '=https' -fsS --retry 3 -o $pkg "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg"
if ($LASTEXITCODE) {throw 'WebView2 SDK unavailable'}
dotnet nuget verify --all $pkg
if ($LASTEXITCODE) {throw 'WebView2 SDK signature invalid'}
if ((Get-FileHash $pkg).Hash -cne '5EA526BBD728ADDA0DA4D31219267E96460494A427E4894C4E09D9F320F4B9AA'){throw 'Unexpected SDK bytes'}
$source=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'Media.cs')).ProviderPath
$src="$env:RUNNER_TEMP\wv2-$version"
[IO.Compression.ZipFile]::ExtractToDirectory($pkg,$src)
$dir=New-Item -Type Directory "$Bundle/media"
foreach($dll in @('Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll')){
    Copy-Item "$src/lib/net462/$dll" $dir
}
Copy-Item "$src/runtimes/win-x64/native/WebView2Loader.dll" $dir
Copy-Item "$src/LICENSE.txt" $dir
Push-Location $dir
try {
    & "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /codepage:65001 /platform:x64 /target:winexe /out:Media.exe /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:Microsoft.Web.WebView2.Core.dll /r:Microsoft.Web.WebView2.WinForms.dll $source
    if ($LASTEXITCODE) {throw 'Media host failed to compile'}
} finally {Pop-Location}
