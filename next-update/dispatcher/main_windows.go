//go:build windows

// The fixed per-user entry point is intentionally offline. It has no feed,
// update/install commands, dynamic target selection, or remote self-servicing.
package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"

	update ".."
)

var initialWorkerDigest string

func knownEntry(args []string) bool {
	if len(args) != 1 {
		return false
	}
	switch args[0] {
	case "--launch", "--update-settings-ui", "--beta-settings-ui", "--import-legacy-menu",
		"--import-cef-standalone-menu", "--import-cef-installed-menu", "--recovery-ui", "--status", "--updater-status", "--updater-status-ui":
		return true
	default:
		return false
	}
}

func run(args []string) error {
	if len(args) == 0 {
		args = []string{"--launch"}
	}
	if !knownEntry(args) {
		return errors.New("unrecognized browser entry action")
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	worker, guard, err := update.OpenPinnedWorker(filepath.Join(cache, update.FixedEntryRootName), initialWorkerDigest)
	if err != nil {
		return fmt.Errorf("the installed updater could not be verified: %w", err)
	}
	defer guard.Close()
	cmd := exec.Command(worker, args...)
	cmd.Dir = filepath.Dir(worker)
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	return cmd.Run()
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
