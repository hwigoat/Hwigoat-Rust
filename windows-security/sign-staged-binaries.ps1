#requires -Version 7.2
[CmdletBinding(SupportsShouldProcess)]
param(
  [Parameter(Mandatory)][string]$BundleRoot,
  [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string[]]$OwnedBinary,
  [Parameter(Mandatory)][ValidatePattern('^[0-9A-Fa-f]{40}$')][string]$CertificateThumbprint,
  [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$PublisherSubject,
  [Parameter(Mandatory)][uri]$TimestampUrl
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or $TimestampUrl.Scheme -ne 'https') { throw 'Windows and an HTTPS RFC 3161 timestamp endpoint are required.' }
$tool = Get-Command signtool.exe -ErrorAction Stop
$cert = Get-Item -LiteralPath "Cert:\CurrentUser\My\$CertificateThumbprint"
$hasCodeSigning = $false
foreach ($ext in $cert.Extensions) {
  if ($ext -is [Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension]) {
    foreach ($oid in $ext.EnhancedKeyUsages) {
      if ($oid.Value -eq '1.3.6.1.5.5.7.3.3') { $hasCodeSigning = $true }
    }
  }
}
if (!$cert.HasPrivateKey -or !$hasCodeSigning -or
    ![string]::Equals($cert.Subject,$PublisherSubject,[StringComparison]::OrdinalIgnoreCase)) {
  throw 'A configured Code Signing identity matching the expected publisher is required.'
}
$chain = [Security.Cryptography.X509Certificates.X509Chain]::new()
try {
  if (!$chain.Build($cert)) { throw 'The configured Code Signing certificate did not chain to Windows trust.' }
} finally { $chain.Dispose() }

$root = (Resolve-Path -LiteralPath $BundleRoot).Path
$rootItem = Get-Item -LiteralPath $root
if (!$rootItem.PSIsContainer -or ($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Select the real staged artifact directory.' }
$prefix = $root.TrimEnd('\') + '\'
foreach ($relative in $OwnedBinary) {
  $p = (Resolve-Path -LiteralPath (Join-Path $root $relative)).Path
  $item = Get-Item -LiteralPath $p
  if (!$p.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase) -or $item.PSIsContainer -or
      ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or !($item.Extension -in '.exe','.dll','.msi','.msix')) {
    throw 'Signing inputs must be explicit staged executable artifacts.'
  }
  $dir = $item.Directory
  while ($dir -and $dir.FullName.Length -ge $root.Length) {
    if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Reparse directory in signing path: $relative" }
    $dir = $dir.Parent
  }
  $existing = Get-AuthenticodeSignature -LiteralPath $p
  if ($existing.Status -eq 'Valid' -and ![string]::Equals($existing.SignerCertificate.Subject,$PublisherSubject,[StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to overwrite a vendor signature on $relative."
  }
  if ($PSCmdlet.ShouldProcess($relative,'Sign and verify with the configured Windows publisher')) {
    & $tool.Source sign /sha1 $CertificateThumbprint /fd SHA256 /tr $TimestampUrl.AbsoluteUri /td SHA256 /v $p
    if ($LASTEXITCODE -ne 0) { throw "SignTool signing failed: $relative" }
    & $tool.Source verify /pa /all /tw /v $p
    if ($LASTEXITCODE -ne 0) { throw "SignTool verification failed: $relative" }
  }
}
if (!$WhatIfPreference) {
  & "$PSScriptRoot/verify-authenticode.ps1" -BundleRoot $root -OwnedBinary $OwnedBinary -PublisherSubject $PublisherSubject
}
