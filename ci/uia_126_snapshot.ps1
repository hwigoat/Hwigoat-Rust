$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$r=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]::new([long]$env:TEST_HWND))
$items=@()
foreach($e in $r.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)) {
  try {
    if($e.Current.IsOffscreen -or $e.Current.BoundingRectangle.Width -le 0){continue}
    $type=$e.Current.ControlType.ProgrammaticName
    if($type -notin @('ControlType.Edit','ControlType.ComboBox','ControlType.Document','ControlType.Hyperlink','ControlType.Button','ControlType.Text','ControlType.TabItem','ControlType.Slider')){continue}
    $value='';$p=$null
    if($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$p)){$value=$p.Current.Value}
    if(!$value){$p=$null;if($e.TryGetCurrentPattern([System.Windows.Automation.LegacyIAccessiblePattern]::Pattern,[ref]$p)){$value=$p.Current.Value}}
    $range=$null;$p=$null
    if($e.TryGetCurrentPattern([System.Windows.Automation.RangeValuePattern]::Pattern,[ref]$p)){$range=$p.Current.Value}
    $selected=$null;$p=$null
    if($e.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern,[ref]$p)){$selected=$p.Current.IsSelected}
    $b=$e.Current.BoundingRectangle
    $items+=@{type=$type;name=$e.Current.Name;value=$value;range=$range;selected=$selected;id=$e.Current.AutomationId;enabled=$e.Current.IsEnabled;focused=$e.Current.HasKeyboardFocus;x=$b.X+$b.Width/2;y=$b.Y+$b.Height/2;width=$b.Width;height=$b.Height}
    if($items.Count -ge 1500){break}
  }catch [System.Windows.Automation.ElementNotAvailableException]{}
}
$f=[System.Windows.Automation.AutomationElement]::FocusedElement
@{title=$r.Current.Name;items=$items;focus=if($f){@{name=$f.Current.Name;type=$f.Current.ControlType.ProgrammaticName;pid=$f.Current.ProcessId}}else{$null}} | ConvertTo-Json -Depth 6 -Compress
