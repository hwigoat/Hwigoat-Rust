# Build a disposable update-agent scaffold without changing the stable workflow.
$ErrorActionPreference='Stop'
Expand-Archive -LiteralPath hwigoat-source.zip -DestinationPath patch-work
python -m pip install pillow
if ($LASTEXITCODE -ne 0) { throw 'Pillow install failed' }
foreach ($v in @('103','104','105','106','107','108','110','111','112','120','121','122','123','124','125')) {
    python "ci/prepare_$v.py" patch-work
    if ($LASTEXITCODE -ne 0) { throw "Compatibility updater generation failed: $v" }
}
python auto-patch/prepare.py patch-work cef-browser/tools/pip-test.webm
if ($LASTEXITCODE -ne 0) { throw 'Preview updater patch failed' }
# The cefota build dispatches only the preview commands; never installs this stub.
Set-Content -LiteralPath patch-work/prebuilt.exe -Encoding ascii 'UPDATE AGENT PREVIEW ONLY'
