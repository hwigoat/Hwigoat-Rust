//go:build !windows

package main

import (
	"errors"
	"os"
	"os/exec"
)

func linked(st os.FileInfo) bool         { return st.Mode()&os.ModeSymlink != 0 }
func ready(int) error                    { return errors.New("Windows required") }
func watchNext(*exec.Cmd) error          { return errors.New("Windows only") }
func checkIdle(string) error             { return errors.New("Windows only") }
func alert(string)                       {}
func confirm(bool) bool                  { return false }
func monitor(string)                     {}
func registerReturn(string) error        { return errors.New("Windows only") }
func selectorParent(string, string) bool { return false }
