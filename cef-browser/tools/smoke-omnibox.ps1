#requires -Version 7.2
param([Parameter(Mandatory)][string]$Executable)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$exe=(Resolve-Path -LiteralPath $Executable).Path
$root=Join-Path $env:RUNNER_TEMP ('hwigoat-omnibox-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $root | Out-Null
$server=$null
$app=$null
try {
    $hits=Join-Path $root 'hits.txt'
    $fixtureScript=Join-Path $root 'fixture.py'
    @'
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/committed":
            self.send_error(404)
            return
        with Path(sys.argv[1]).open("a") as f:
            f.write("GET /committed\n")
        body = b"<html><title>Native omnibox fixture</title>ready</html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
with HTTPServer(("127.0.0.1", 0), Handler) as http:
    print(http.server_port, flush=True)
    http.serve_forever()
'@ | Set-Content -LiteralPath $fixtureScript -Encoding utf8NoBOM
    $python=[Diagnostics.ProcessStartInfo]::new((Get-Command python.exe).Source)
    $python.UseShellExecute=$false
    $python.RedirectStandardOutput=$true
    $python.ArgumentList.Add($fixtureScript)
    $python.ArgumentList.Add($hits)
    $server=[Diagnostics.Process]::Start($python)
    $port=$server.StandardOutput.ReadLineAsync()
    if (!$port.Wait(8000) -or $port.Result -notmatch '^\d+$') { throw 'Local fixture did not start' }
    $url='http://127.0.0.1:'+$port.Result+'/committed'
    $profile=Join-Path $root 'HwigoatRust-Cef-Beta2'
    New-Item -ItemType Directory -Path $profile | Out-Null
    '{"auto_update":false}' | Set-Content -LiteralPath (Join-Path $profile 'browser.json') -Encoding utf8NoBOM
    $info=[Diagnostics.ProcessStartInfo]::new($exe)
    $info.UseShellExecute=$false
    $info.WorkingDirectory=Split-Path -Parent $exe
    $info.Environment['LOCALAPPDATA']=$root
    $app=[Diagnostics.Process]::Start($info)
    $clock=[Diagnostics.Stopwatch]::StartNew()
    while (!$app.MainWindowHandle -and $clock.Elapsed.TotalSeconds -lt 20) {
        if ($app.HasExited) { throw 'Normal sandboxed browser exited' }
        Start-Sleep -Milliseconds 150
        $app.Refresh()
    }
    $keyboard=New-Object -ComObject WScript.Shell
    if (!$app.MainWindowHandle -or !$keyboard.AppActivate($app.Id)) { throw 'Could not focus normal browser window' }
    Start-Sleep -Milliseconds 300
    $keyboard.SendKeys('^l')
    Start-Sleep -Milliseconds 200
    Set-Clipboard -Value $url
    $keyboard.SendKeys('^v')
    Start-Sleep -Milliseconds 450
    if (Test-Path -LiteralPath $hits) { throw 'Typing triggered a navigation before explicit commit' }
    $keyboard.SendKeys('{ENTER}')
    $clock.Restart()
    while (!(Test-Path -LiteralPath $hits) -and $clock.Elapsed.TotalSeconds -lt 12) { Start-Sleep -Milliseconds 125 }
    if (!(Test-Path -LiteralPath $hits)) { throw 'The committed address did not navigate' }
    Start-Sleep -Milliseconds 750
    if (@(Get-Content -LiteralPath $hits).Count -ne 1) { throw 'One Enter sent more than one top-level request' }
    Write-Output 'PASS: normal native address field did not navigate while editing and the one Enter produced one local navigation.'
    if (!$app.CloseMainWindow() -or !$app.WaitForExit(10000) -or $app.ExitCode -ne 0) {
        throw 'Normal browser did not close cleanly'
    }
} finally {
    foreach ($p in @($app,$server)) {
        if ($p) {
            if (!$p.HasExited) { $p.Kill($true); [void]$p.WaitForExit(5000) }
            $p.Dispose()
        }
    }
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
