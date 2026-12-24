#requires -Version 7.2
[CmdletBinding()]
param(
  [Parameter(Mandatory)][string]$Package,
  [Parameter(Mandatory)][string]$PublicKey,
  [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{40}$')][string]$PublisherThumbprint,
  [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$PublisherSubject,
  [Parameter(Mandatory)][uri]$TimestampUrl
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if (!$IsWindows -or $TimestampUrl.Scheme -ne 'https' -or $TimestampUrl.UserInfo -or $TimestampUrl.Fragment) {
  throw 'Windows and a configured HTTPS RFC 3161 timestamp provider are required.'
}
$cache=Join-Path ([IO.Path]::GetTempPath()) ('hwigoat-manual-preflight-'+[Guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($cache)
try {
  $result=python "$PSScriptRoot/validate_manual.py" $Package $PublicKey $cache
  if ($LASTEXITCODE -ne 0 -or !$result) {throw 'Offline manual stage validation blocked.'}
  $evidence=$result | ConvertFrom-Json
  $paths=@($evidence.executable_sha256.PSObject.Properties.Name)
  $verified=@(& "$PSScriptRoot/../../windows-security/verify-authenticode.ps1" -BundleRoot $cache -OwnedBinary $paths -PublisherSubject $PublisherSubject)
  if ($verified.Count -ne $paths.Count) {throw 'Incomplete Authenticode verification.'}
  foreach($part in $paths) {
    $file=Join-Path $cache $part
    $sig=Get-AuthenticodeSignature -LiteralPath $file
    $hash=(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate -or $sig.SignerCertificate.Thumbprint -ine $PublisherThumbprint -or
        $sig.SignerCertificate.Subject -ine $PublisherSubject -or $hash -cne $evidence.executable_sha256.$part) {
      throw "Unexpected publisher or staged bytes changed: $part"
    }
  }
  $evidence.scope='Verified authenticated manual stage; no installation or release performed'
  $evidence | ConvertTo-Json -Depth 6
} finally {
  Remove-Item -LiteralPath $cache -Recurse -Force
}
