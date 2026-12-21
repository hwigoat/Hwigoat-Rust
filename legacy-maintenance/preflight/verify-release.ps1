#requires -Version 7.2
[CmdletBinding()]
param(
  [Parameter(Mandatory)][string]$Stage,
  [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{40}$')][string]$PublisherThumbprint,
  [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$PublisherSubject,
  [Parameter(Mandatory)][uri]$TimestampUrl,
  [switch]$CheckLocalPublisher,
  [string]$HistoricalReference,
  [switch]$FixedEntry
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if (!$IsWindows -or $TimestampUrl.Scheme -ne 'https' -or $TimestampUrl.UserInfo -or $TimestampUrl.Fragment) {
  throw 'Windows and a configured HTTPS RFC 3161 timestamp provider are required.'
}
if ($CheckLocalPublisher) {
  # Result is a boolean capability check on the specifically identified
  # identity. It does not export, use or print any private key.
  $cert=Get-Item -LiteralPath "Cert:\CurrentUser\My\$PublisherThumbprint"
  if ($cert.Thumbprint -ine $PublisherThumbprint -or $cert.Subject -ine $PublisherSubject -or
      !$cert.HasPrivateKey -or $cert.NotBefore -gt [DateTime]::Now -or $cert.NotAfter -le [DateTime]::Now) {
    throw 'Expected Code Signing identity is not currently provisioned for this Windows user.'
  }
  $eku=@($cert.Extensions | Where-Object { $_ -is [Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension] } |
    ForEach-Object { $_.EnhancedKeyUsages } | Where-Object Value -eq '1.3.6.1.5.5.7.3.3')
  if ($eku.Count -eq 0) { throw 'The specific expected identity lacks the Code Signing EKU.' }
  Get-Command signtool.exe -ErrorAction Stop | Out-Null
}
$cache=Join-Path ([IO.Path]::GetTempPath()) ('hwigoat-private-preflight-'+[Guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($cache)
try {
  $layout=@()
  if ($HistoricalReference) { $layout=@('--historical-reference',$HistoricalReference) }
  if ($FixedEntry) { $layout+= '--fixed-entry' }
  $result=python "$PSScriptRoot/validate_stage.py" stage $Stage $cache @layout
  if ($LASTEXITCODE -ne 0 -or !$result) { throw 'Offline signed-stage validation blocked.' }
  $evidence=$result | ConvertFrom-Json
  $paths=@($evidence.executable_sha256.PSObject.Properties.Name)
  # Existing project verifier checks Windows trust, timestamp and subject.
  $verified=@(& "$PSScriptRoot/../../windows-security/verify-authenticode.ps1" -BundleRoot $cache -OwnedBinary $paths -PublisherSubject $PublisherSubject)
  if ($verified.Count -ne $paths.Count) { throw 'Incomplete Authenticode verification.' }
  foreach($part in $paths) {
    $file=Join-Path $cache $part
    $sig=Get-AuthenticodeSignature -LiteralPath $file
    $hash=(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate -or $sig.SignerCertificate.Thumbprint -ine $PublisherThumbprint -or
        $sig.SignerCertificate.Subject -ine $PublisherSubject -or $hash -cne $evidence.executable_sha256.$part) {
      throw "Unexpected publisher or staged bytes changed: $part"
    }
  }
  $evidence | ConvertTo-Json -Depth 6
} finally {
  Remove-Item -LiteralPath $cache -Recurse -Force
}
