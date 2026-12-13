//go:build windows

package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"syscall"
)

func linked(st os.FileInfo) bool {
	data, ok := st.Sys().(*syscall.Win32FileAttributeData)
	return !ok || data.FileAttributes&0x400 != 0
}
func ready(pid int) error {
	script := fmt.Sprintf(`$ErrorActionPreference='Stop'
 $p=Get-Process -Id %d
 $until=[DateTime]::UtcNow.AddSeconds(50)
 do {
  $p.Refresh()
  if($p.HasExited){exit 2}
  if($p.MainWindowHandle -ne [IntPtr]::Zero -and $p.MainWindowTitle -ceq 'Hwigoat The Next 1.3.0 | Public Beta' -and $p.Responding){ exit 0 }
  Start-Sleep -Milliseconds 200
 } while([DateTime]::UtcNow -lt $until)
 exit 3`, pid)
	c := exec.Command("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script)
	hideUpgradeProcess(c)
	if c.Run() != nil {
		return errors.New("beta window did not become ready")
	}
	return nil
}
