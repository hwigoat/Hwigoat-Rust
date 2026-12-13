# Cross-run comparison only. Never unpack a different build as the control.
param([Parameter(Mandatory)][string]$Destination)
if ($env:GITHUB_ACTIONS -ne 'true') { throw 'CI only' }
$ProgressPreference='SilentlyContinue'
$ErrorActionPreference = 'Stop'
$info = gh api "repos/$env:GITHUB_REPOSITORY/actions/artifacts/16639935963" | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $info.expired -or $info.workflow_run.id -ne 49026760196 -or $info.workflow_run.head_sha -cne 'e23e5b152ab07aed0c76199b58460a1c3c0c78f4' -or $info.digest -cne 'sha256:b3668367956f78b47d2707208c6ac934b2b92115b1f2ed1b3cfd10b6f222bb9f') { throw 'Wrong or expired source artifact' }
$zip = Join-Path $env:RUNNER_TEMP 'pinned-work.zip'
Invoke-WebRequest "https://api.github.com/repos/$env:GITHUB_REPOSITORY/actions/artifacts/16639935963/zip" -Headers @{Authorization="Bearer $env:GH_TOKEN";Accept="application/vnd.github+json"} -OutFile $zip
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ine 'b3668367956f78b47d2707208c6ac934b2b92115b1f2ed1b3cfd10b6f222bb9f') { throw 'Download checksum mismatch' }
Expand-Archive -LiteralPath $zip -DestinationPath $Destination
