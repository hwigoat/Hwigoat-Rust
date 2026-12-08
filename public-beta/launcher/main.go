// The small compatibility launcher preserves existing 1.2.x shortcut paths.
// CEF and its DLLs remain together in an immutable versioned directory.
package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"unsafe"

	"../servicing"
)

// This value is bound into the signed bridge's embedded launcher.
var bootstrapDeploymentID = "1.3.0"

func installedRoot() (string, error) {
	local := os.Getenv("LOCALAPPDATA")
	if !filepath.IsAbs(local) {
		return "", fmt.Errorf("LOCALAPPDATA unavailable")
	}
	base := filepath.Join(local, "Programs", "Hwigoat Rust")
	self, e := os.Executable()
	if e != nil {
		return "", e
	}
	dir := filepath.Dir(self)
	valid := false
	for _, sub := range []string{"", "0.5.3", "0.5.2", "0.5.1", "0.5.0"} {
		if strings.EqualFold(dir, filepath.Join(base, sub)) {
			valid = true
			break
		}
	}
	if !valid {
		return "", fmt.Errorf("This launcher must be installed through the official Public Beta installer")
	}
	return filepath.Join(base, "cef-engines"), nil
}

func fail(e error) {
	message, _ := syscall.UTF16PtrFromString(e.Error())
	caption, _ := syscall.UTF16PtrFromString("Hwigoat Rust 1.3.0 Public Beta")
	syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(message)), uintptr(unsafe.Pointer(caption)), 0x10)
	os.Exit(1)
}

func main() {
	root, err := installedRoot()
	// Installer health checks use isolated profile and never look up updates.
	if len(os.Args) == 2 && os.Args[1] == "--verify-launch" {
		if err == nil {
			var engine string
			_, engine, err = servicing.ActiveEngineFrom(root, bootstrapDeploymentID)
			if err == nil {
				err = checkIsolatedShell(engine)
			}
		}
		if err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		return
	}
	if err != nil {
		fail(err)
	}
	if len(os.Args) > 2 || (len(os.Args) == 2 && !strings.HasPrefix(os.Args[1], "--url=")) {
		fail(fmt.Errorf("Unsupported browser arguments"))
	}
	if err = runInstalled(root, os.Args[1:]); err != nil {
		fail(err)
	}
}
