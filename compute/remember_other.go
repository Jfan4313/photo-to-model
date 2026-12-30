//go:build !windows

package main

import (
	"fmt"
	"os"
)

func single() (func(), error) { return func() {}, nil }

// Non-Windows builds are only used for isolated protocol testing.
func protect(b []byte, seal bool) ([]byte, error) {
	if os.Getenv("PHOTO_MODEL_NAS_TEST") == "" {
		return nil, fmt.Errorf("非 Windows 端未启用持久配对")
	}
	return b, nil
}
func startup(bool) error { return nil }
func offerStartup()      {}
