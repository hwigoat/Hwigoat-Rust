//go:build !windows

package main

import "os"

// Only for exercising the portable protocol tests on development hosts.
func regular(s os.FileInfo, dir bool) bool { return s.IsDir() == dir && (dir || s.Mode().IsRegular()) }
func plain(path string, dir bool) bool {
	st, e := os.Lstat(path)
	return e == nil && regular(st, dir) && st.Mode()&os.ModeSymlink == 0
}
