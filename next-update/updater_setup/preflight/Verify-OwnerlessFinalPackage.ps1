#requires -Version 7.2
[CmdletBinding()]
param(
 [Parameter(Mandatory)][string]$Stage,
 [Parameter(Mandatory)][string]$Zip,
 [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ExpectedZipSHA256,
 [Parameter(Mandatory)][string]$ProductPublicFile,
 [Parameter(Mandatory)][string]$PublisherSubject,
 [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{40}$')][string]$PublisherThumbprint
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if(!$IsWindows){throw 'Windows Authenticode required'}
$root=(Resolve-Path -LiteralPath $Stage).Path
$rootItem=Get-Item -LiteralPath $root -Force
if(!$rootItem.PSIsContainer -or ($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Ordinary stage required'}
$files=@('Hwigoat-Updater-Setup.exe','bundle/dispatcher.exe','bundle/worker.exe')
$actual=@(Get-ChildItem -LiteralPath $root -Recurse -Force)
foreach($item in $actual){if($item.Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Reparse point not admitted'}}
$names=@($actual|Where-Object {!$_.PSIsContainer}|ForEach-Object {[IO.Path]::GetRelativePath($root,$_.FullName).Replace('\','/')})
if($names.Count -ne $files.Count -or @(Compare-Object -ReferenceObject $files -DifferenceObject $names -CaseSensitive).Count -ne 0){throw 'Unexpected staged file inventory'}
$ProductPublicFile=(Resolve-Path -LiteralPath $ProductPublicFile).Path
$p=(Get-Content -LiteralPath $ProductPublicFile -Raw).Trim()
if($p -cnotmatch '^[A-Za-z0-9+/]{43}=
$Repo=(Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
Push-Location $Repo
try{
 & (Join-Path $Repo 'windows-security/verify-authenticode.ps1') -BundleRoot $root -OwnedBinary $files -PublisherSubject $PublisherSubject
}finally{Pop-Location}
$hash=@{}
foreach($name in $files){
 $f=Join-Path $root $name
 $sig=Get-AuthenticodeSignature -LiteralPath $f
 if($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate -or $sig.SignerCertificate.Thumbprint -ine $PublisherThumbprint){throw "Wrong final publisher: $name"}
 $item=Get-Item -LiteralPath $f
 if($item.Length -lt 1 -or $item.Length -gt 32MB){throw "Unexpected executable size: $name"}
 $hash[$name]=(Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLowerInvariant()
}
function Assert-BuildFlag([string]$file,[string[]]$pins){
 $meta=(& go version -m $file | Out-String)
 if($LASTEXITCODE){throw 'Missing build metadata'}
 $line=($meta -split '\r?\n'|Where-Object {$_ -match '^\s*build\s+-ldflags='}) -join ' '
 foreach($pin in $pins){
 if($line -notmatch ('(?:^|\s)-X\s+'+[regex]::Escape($pin)+'(?=\s|"|$)')){throw "Compiled build pin missing: $pin"}
 }
}
Assert-BuildFlag (Join-Path $root 'bundle/worker.exe') @("main.publisherKey=$p")
$workerMeta=(& go version -m (Join-Path $root 'bundle/worker.exe') | Out-String)
if($LASTEXITCODE -or $workerMeta -match 'main\.ownerPolicyKey='){throw 'Unexpected owner provisioning in independently ownerless package'}
Assert-BuildFlag (Join-Path $root 'bundle/dispatcher.exe') @("main.initialWorkerDigest=$($hash['bundle/worker.exe'])")
Assert-BuildFlag (Join-Path $root 'Hwigoat-Updater-Setup.exe') @("main.workerDigest=$($hash['bundle/worker.exe'])","main.entryDigest=$($hash['bundle/dispatcher.exe'])")
$zipItem=Get-Item -LiteralPath $Zip -Force
if($zipItem.PSIsContainer -or ($zipItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $zipItem.Length -gt 128MB){throw 'Unexpected outer ZIP'}
if((Get-FileHash -LiteralPath $Zip -Algorithm SHA256).Hash -ine $ExpectedZipSHA256){throw 'Wrong final outer ZIP digest'}
$z=[IO.Compression.ZipFile]::OpenRead($zipItem.FullName)
try{
 if($z.Entries.Count -ne $files.Count){throw 'Unexpected exact ZIP inventory'}
 $got=@($z.Entries|ForEach-Object {$_.FullName})
 if(@(Compare-Object -ReferenceObject $files -DifferenceObject $got -CaseSensitive).Count -ne 0){throw 'Unexpected ZIP member'}
 foreach($entry in $z.Entries){
  if($entry.Length -ne (Get-Item -LiteralPath (Join-Path $root $entry.FullName)).Length){throw 'ZIP member length mismatch'}
  $stream=$entry.Open()
  try{$sum=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($stream)).ToLowerInvariant()}finally{$stream.Dispose()}
  if($sum -cne $hash[$entry.FullName]){throw 'ZIP member byte mismatch'}
 }
}finally{$z.Dispose()}
[pscustomobject]@{Result='Signed ownerless package preflight passed; native final-byte verification still required';PublisherThumbprint=$PublisherThumbprint;ZipSHA256=$ExpectedZipSHA256;WorkerSHA256=$hash['bundle/worker.exe'];DispatcherSHA256=$hash['bundle/dispatcher.exe'];SetupSHA256=$hash['Hwigoat-Updater-Setup.exe'];OwnerPolicy='unprovisioned; no remote owner operations'}
){throw 'Expected original public product identity'}
$pub=[Convert]::FromBase64String($p)
if([Convert]::ToBase64String($pub) -cne $p -or [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($pub)).ToLowerInvariant() -cne '3e91ad3eb28e20a9328cd6ec6ef3b784dbdf0d20647e88452c16c7954cdd073e'){throw 'Wrong product public anchor'}
$Repo=(Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
Push-Location $Repo
try{
 go run ./next-update/updater_setup/preflight $ProductPublicFile $OwnerPublicFile $ExpectedOwnerSHA256 $InitialSignedResume
 if($LASTEXITCODE){throw 'Public trust and signed neutral initial feed rejected'}
 & (Join-Path $Repo 'windows-security/verify-authenticode.ps1') -BundleRoot $root -OwnedBinary $files -PublisherSubject $PublisherSubject
}finally{Pop-Location}
$hash=@{}
foreach($name in $files){
 $f=Join-Path $root $name
 $sig=Get-AuthenticodeSignature -LiteralPath $f
 if($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate -or $sig.SignerCertificate.Thumbprint -ine $PublisherThumbprint){throw "Wrong final publisher: $name"}
 $item=Get-Item -LiteralPath $f
 if($item.Length -lt 1 -or $item.Length -gt 32MB){throw "Unexpected executable size: $name"}
 $hash[$name]=(Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLowerInvariant()
}
function Assert-BuildFlag([string]$file,[string[]]$pins){
 $meta=(& go version -m $file | Out-String)
 if($LASTEXITCODE){throw 'Missing build metadata'}
 $line=($meta -split '\r?\n'|Where-Object {$_ -match '^\s*build\s+-ldflags='}) -join ' '
 foreach($pin in $pins){
 if($line -notmatch ('(?:^|\s)-X\s+'+[regex]::Escape($pin)+'(?=\s|"|$)')){throw "Compiled build pin missing: $pin"}
 }
}
Assert-BuildFlag (Join-Path $root 'bundle/worker.exe') @("main.publisherKey=$p","main.ownerPolicyKey=$o")
Assert-BuildFlag (Join-Path $root 'bundle/dispatcher.exe') @("main.initialWorkerDigest=$($hash['bundle/worker.exe'])")
Assert-BuildFlag (Join-Path $root 'Hwigoat-Updater-Setup.exe') @("main.workerDigest=$($hash['bundle/worker.exe'])","main.entryDigest=$($hash['bundle/dispatcher.exe'])")
$zipItem=Get-Item -LiteralPath $Zip -Force
if($zipItem.PSIsContainer -or ($zipItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $zipItem.Length -gt 128MB){throw 'Unexpected outer ZIP'}
if((Get-FileHash -LiteralPath $Zip -Algorithm SHA256).Hash -ine $ExpectedZipSHA256){throw 'Wrong final outer ZIP digest'}
$z=[IO.Compression.ZipFile]::OpenRead($zipItem.FullName)
try{
 if($z.Entries.Count -ne $files.Count){throw 'Unexpected exact ZIP inventory'}
 $got=@($z.Entries|ForEach-Object {$_.FullName})
 if(@(Compare-Object -ReferenceObject $files -DifferenceObject $got -CaseSensitive).Count -ne 0){throw 'Unexpected ZIP member'}
 foreach($entry in $z.Entries){
  if($entry.Length -ne (Get-Item -LiteralPath (Join-Path $root $entry.FullName)).Length){throw 'ZIP member length mismatch'}
  $stream=$entry.Open()
  try{$sum=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($stream)).ToLowerInvariant()}finally{$stream.Dispose()}
  if($sum -cne $hash[$entry.FullName]){throw 'ZIP member byte mismatch'}
 }
}finally{$z.Dispose()}
[pscustomobject]@{Result='Signed package preflight passed; native final-byte verification still required';PublisherThumbprint=$PublisherThumbprint;ZipSHA256=$ExpectedZipSHA256;WorkerSHA256=$hash['bundle/worker.exe'];DispatcherSHA256=$hash['bundle/dispatcher.exe'];SetupSHA256=$hash['Hwigoat-Updater-Setup.exe'];OwnerSHA256=$ExpectedOwnerSHA256}
