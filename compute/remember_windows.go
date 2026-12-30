package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"unsafe"
)

func single() (func(), error) {
	name, e := syscall.UTF16PtrFromString(filepath.Join(base, "worker.lock"))
	if e != nil {
		return nil, e
	}
	h, e := syscall.CreateFile(name, syscall.GENERIC_WRITE, 0, nil, syscall.OPEN_ALWAYS, syscall.FILE_ATTRIBUTE_NORMAL, 0)
	if e != nil {
		return nil, fmt.Errorf("请检查工作目录是否可写，或确认计算端是否已在运行：%w", e)
	}
	return func() { syscall.CloseHandle(h) }, nil
}

// DPAPI, current Windows profile only. Do not permit a credential prompt.
func protect(b []byte, seal bool) ([]byte, error) {
	if len(b) == 0 || len(b) > 16384 {
		return nil, fmt.Errorf("本机配对文件无效")
	}
	type blob struct {
		Size uint32
		Data *byte
	}
	in := blob{uint32(len(b)), &b[0]}
	var out blob
	method := "CryptUnprotectData"
	if seal {
		method = "CryptProtectData"
	}
	fn := syscall.NewLazyDLL(filepath.Join(os.Getenv("SystemRoot"), "System32", "crypt32.dll")).NewProc(method)
	ok, _, e := fn.Call(uintptr(unsafe.Pointer(&in)), 0, 0, 0, 0, 1, uintptr(unsafe.Pointer(&out)))
	runtime.KeepAlive(b)
	if ok == 0 {
		return nil, e
	}
	defer syscall.LocalFree(syscall.Handle(unsafe.Pointer(out.Data)))
	return append([]byte(nil), unsafe.Slice(out.Data, out.Size)...), nil
}
func startup(enable bool) error {
	script := "$ErrorActionPreference='Stop'; $path=Join-Path ([Environment]::GetFolderPath('Startup')) 'PhotoModel.lnk'; "
	if enable {
		script += "$link=(New-Object -ComObject WScript.Shell).CreateShortcut($path); $link.TargetPath=$env:PHOTO_MODEL_EXE; $link.WorkingDirectory=Split-Path $env:PHOTO_MODEL_EXE; $link.WindowStyle=7; $link.Save()"
	} else {
		script += "if(Test-Path -LiteralPath $path){Remove-Item -LiteralPath $path}"
	}
	exe, e := os.Executable()
	if e != nil {
		return e
	}
	cmd := exec.Command(filepath.Join(os.Getenv("SystemRoot"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", script)
	cmd.Env = append(os.Environ(), "PHOTO_MODEL_EXE="+exe)
	return cmd.Run()
}
func offerStartup() {
	fmt.Print("是否在登录 Windows 时自动启动？输入 Y 创建个人启动快捷方式，直接回车跳过。请保留程序位置：")
	var s string
	fmt.Scanln(&s)
	if strings.EqualFold(s, "Y") {
		if e := startup(true); e != nil {
			fmt.Println("未能添加自启，请手动打开计算端。")
		} else {
			fmt.Println("已设置自启。可在 shell:startup 中删除 PhotoModel 快捷方式。")
		}
	}
}
