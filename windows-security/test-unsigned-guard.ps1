#requires -Version 7.2
[CmdletBinding()]
param(
  [Parameter(Mandatory)][string]$BundleRoot,
  [Parameter(Mandatory)][string]$OwnedBinary
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$source = Join-Path (Resolve-Path -LiteralPath $BundleRoot) $OwnedBinary
$status = (Get-AuthenticodeSignature -LiteralPath $source).Status
if ($status -eq 'Valid') { throw 'Test expects an unsigned first-party developer executable.' }
try {
  & "$PSScriptRoot/verify-authenticode.ps1" -BundleRoot $BundleRoot -OwnedBinary @($OwnedBinary) -PublisherSubject 'CN=Hwigoat Verified Publisher'
} catch {
  if ($_.Exception.Message -notlike 'AUTHENTICODE_GATE:*' -or $_.Exception.Message -notlike ("*" + [IO.Path]::GetFileName($source) + "*")) { throw }
  Write-Output 'PASS: a missing or invalid Windows publisher signature blocks promotion.'
  return
}
throw 'FAIL: unsigned developer package passed the public-release gate.'
