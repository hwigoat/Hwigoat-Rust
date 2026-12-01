//go:build !windows

package main
import "os/exec"
func hideUpgradeProcess(c *exec.Cmd){}
func acquireUpgradeGate()(func(),error){return func(){},nil}
