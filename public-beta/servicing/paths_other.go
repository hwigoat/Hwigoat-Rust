//go:build !windows

package servicing

import "io/fs"

func specialRuntimeEntry(info fs.FileInfo) bool {
	return !info.Mode().IsRegular() && !info.IsDir()
}
