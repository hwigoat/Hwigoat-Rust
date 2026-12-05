param(
  [Parameter(Mandatory=$true)][int]$RootProcessId,
  [ValidateRange(3, 600)][int]$Seconds = 60,
  [Parameter(Mandatory=$true)][string]$Label,
  [string]$OutFile = "hwigoat-process-tree.csv"
)
$ErrorActionPreference = "Stop"
$root = Get-Process -Id $RootProcessId
$identity = $root.StartTime
$clock = [Diagnostics.Stopwatch]::StartNew()
$rows = for ($i = 0; $i -lt $Seconds; $i++) {
  $root = Get-Process -Id $RootProcessId
  if ($root.StartTime -ne $identity) { throw "Root process identity changed" }
  $map = Get-CimInstance Win32_Process | Group-Object ParentProcessId -AsHashTable -AsString
  $seen = [Collections.Generic.HashSet[int]]::new()
  $queue = [Collections.Generic.Queue[int]]::new()
  $queue.Enqueue($RootProcessId)
  while ($queue.Count) {
    $id = $queue.Dequeue()
    if (!$seen.Add($id)) { continue }
    if ($map.ContainsKey([string]$id)) {
      foreach ($child in $map[[string]$id]) { $queue.Enqueue([int]$child.ProcessId) }
    }
  }
  $procs = Get-Process -Id @($seen) -ErrorAction SilentlyContinue
  [pscustomobject]@{
    Timestamp = [DateTimeOffset]::UtcNow.ToString("o"); Label = $Label
    ElapsedSeconds = [math]::Round($clock.Elapsed.TotalSeconds, 3)
    ProcessCount = @($procs).Count
    PrivateMiB = [math]::Round((($procs | Measure-Object -Property PrivateMemorySize64 -Sum).Sum / 1MB), 2)
    WorkingSetMiB = [math]::Round((($procs | Measure-Object -Property WorkingSet64 -Sum).Sum / 1MB), 2)
  }
  $sleepMs = (1000 * ($i + 1)) - $clock.ElapsedMilliseconds
  if ($sleepMs -gt 0) { Start-Sleep -Milliseconds $sleepMs }
}
$rows | Export-Csv -NoTypeInformation -Encoding UTF8 -Path $OutFile
