# Compatibility entry point for the read-only native UIA snapshot.
# No managed LegacyIAccessiblePattern wrapper exists on this runner.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
python (Join-Path $PSScriptRoot 'uia_126_snapshot.py') $env:TEST_HWND
if ($LASTEXITCODE -ne 0) { throw 'Native UI Automation snapshot failed' }
