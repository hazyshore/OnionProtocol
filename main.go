package main

import "onionprotocol-desktop/internal/desktop"

// Wails v2 loads icon 3 for the window and IDI_APPLICATION (32512) for its class.
//go:generate go-winres make --in winres.json --arch amd64 --out appicon

func main() {
	desktop.Run()
}
