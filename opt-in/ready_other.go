//go:build !windows

package main

import (
	"errors"
	"os"
)

func linked(st os.FileInfo) bool { return st.Mode()&os.ModeSymlink != 0 }
func ready(int) error            { return errors.New("Windows required") }
