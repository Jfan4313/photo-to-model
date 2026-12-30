//go:build !windows

package main

func driverReady() bool { return false }

func physicalMemory() (int, int) { return 0, 0 }
