package main

import (
	"os"
	"path/filepath"
	"syscall"
	"unsafe"
)

func driverReady() bool {
	dll, e := syscall.LoadDLL(filepath.Join(os.Getenv("SystemRoot"), "System32", "nvcuda.dll"))
	if e != nil {
		return false
	}
	defer dll.Release()
	init, e := dll.FindProc("cuInit")
	if e != nil {
		return false
	}
	ok, _, _ := init.Call(0)
	if ok != 0 {
		return false
	}
	count, e := dll.FindProc("cuDeviceGetCount")
	if e != nil {
		return false
	}
	var n int32
	ok, _, _ = count.Call(uintptr(unsafe.Pointer(&n)))
	return ok == 0 && n > 0
}

// Read the current Windows physical memory directly, in MiB.
func physicalMemory() (int, int) {
	var state struct {
		Length, Load                                                                         uint32
		Total, Available, PageTotal, PageAvailable, VirtualTotal, VirtualAvailable, Extended uint64
	}
	state.Length = uint32(unsafe.Sizeof(state))
	api := syscall.NewLazyDLL("kernel32.dll").NewProc("GlobalMemoryStatusEx")
	ok, _, _ := api.Call(uintptr(unsafe.Pointer(&state)))
	if ok == 0 {
		return 0, 0
	}
	return int(state.Total >> 20), int(state.Available >> 20)
}
