//go:build !windows || !cefota

package main

const cefPreviewOnly = false

func runCefPreviewMode() bool { return false }
