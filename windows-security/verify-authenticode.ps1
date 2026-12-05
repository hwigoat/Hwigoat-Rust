#requires -Version 7.2
[CmdletBinding()]
param(
  [Parameter(Mandatory)][string]$BundleRoot,
  [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string[]]$OwnedBinary,
  [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$PublisherSubject
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'Authenticode policy must run on Windows.' }
$root = (Resolve-Path -LiteralPath $BundleRoot).Path
$rootItem = Get-Item -LiteralPath $root
if (!$rootItem.PSIsContainer -or ($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
  throw 'Select the real staged artifact directory.'
}
$prefix = $root.TrimEnd('\') + '\'
$owned = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
foreach ($part in $OwnedBinary) {
  $resolved = (Resolve-Path -LiteralPath (Join-Path $root $part)).Path
  if (!$resolved.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase) -or
      !([IO.Path]::GetExtension($resolved) -in '.exe','.dll','.msi','.msix')) { throw 'Owned binary must be inside the stage.' }
  [void]$owned.Add($resolved)
}

$items = @(Get-ChildItem -LiteralPath $root -Recurse -File | Where-Object Extension -In @('.exe','.dll','.msi','.msix'))
if (!$items.Count) { throw 'No executable artifacts to verify.' }
$unexpected = [Collections.Generic.List[string]]::new()
$report = foreach ($item in $items) {
  $relative = [IO.Path]::GetRelativePath($root,$item.FullName)
  if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
    $unexpected.Add("$relative is a reparse point.")
    continue
  }
  $sig = Get-AuthenticodeSignature -LiteralPath $item.FullName
  $claimed = if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { '' }
  if ($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate) {
    $unexpected.Add("${relative}: $($sig.Status) or missing trusted timestamp")
  }
  if ($owned.Contains($item.FullName) -and ![string]::Equals($claimed,$PublisherSubject,[StringComparison]::OrdinalIgnoreCase)) {
    $unexpected.Add("$relative has an unexpected publisher.")
  }
  [pscustomobject]@{
    Path = $relative
    Status = $sig.Status.ToString()
    Publisher = $claimed
    Timestamped = [bool]$sig.TimeStamperCertificate
    SHA256 = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
  }
}
$report | Format-Table -AutoSize | Out-Host
if ($unexpected.Count) {
  throw ('AUTHENTICODE_GATE: ' + ($unexpected -join '; '))
}
$report
