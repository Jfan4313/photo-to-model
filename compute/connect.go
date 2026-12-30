package main

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

type statusError struct {
	path string
	code int
}

func (e statusError) Error() string { return fmt.Sprintf("%s HTTP %d", e.path, e.code) }

var validKey = regexp.MustCompile("^[A-Za-z0-9_-]{43}$")

func saveKey(path, key string) error {
	data, e := protect([]byte(key), true)
	if e != nil {
		return e
	}
	if e = os.WriteFile(path+".tmp", data, 0600); e != nil {
		return e
	}
	return os.Rename(path+".tmp", path)
}
func restore(path string) (string, error) {
	data, e := os.ReadFile(path)
	if os.IsNotExist(e) {
		return "", nil
	}
	if e != nil {
		return "", e
	}
	b, e := protect(data, false)
	if e != nil || !validKey.Match(b) {
		return "", fmt.Errorf("无法读取此 Windows 用户的配对记录。请用 --pair 重新配对")
	}
	return string(b), nil
}
func connect(path string, first bool) error {
	key, e := restore(path)
	if first && len(os.Args) == 2 && os.Args[1] == "--pair" {
		key = ""
		e = nil
	}
	if e != nil {
		return e
	}
	info := hardware()
	route := "resume"
	if key == "" {
		if !first {
			return fmt.Errorf("没有可用的本机配对记录，请重新运行")
		}
		route = "pair"
		fmt.Print("输入同一台电脑上建模任务页的配对码：")
		var code string
		if _, e = fmt.Scanln(&code); e != nil {
			return e
		}
		info["code"] = strings.ToUpper(strings.TrimSpace(code))
		info["remember"] = true
	}
	token = key
	for {
		a, e := post(route, info)
		if e != nil {
			if s, ok := e.(statusError); ok && s.code < 500 {
				if s.code == 401 && route == "resume" {
					os.Remove(path)
					if startup(false) != nil {
						fmt.Println("请在 shell:startup 中移除 PhotoModel 快捷方式。")
					}
					return fmt.Errorf("配对已解除或私网地址不符，请在同一私网重新配对")
				}
				return e
			}
			fmt.Println("等待 NAS 私网连接，10 秒后重试。")
			time.Sleep(10 * time.Second)
			continue
		}
		if !validKey.MatchString(a["token"]) {
			return fmt.Errorf("连接响应无效")
		}
		token = a["token"]
		if route == "pair" {
			if !validKey.MatchString(a["resume"]) || saveKey(path, a["resume"]) != nil {
				fmt.Println("未保存配对，下次启动仍需输入配对码。")
			} else {
				fmt.Println("已记住本机。")
				offerStartup()
			}
		} else {
			fmt.Println("已自动连接。")
		}
		fmt.Println("请回到网页提交任务。需要更换浏览器时，退出后使用 PhotoModel-Worker.exe --pair。")
		return nil
	}
}
func setup() (string, func(), error) {
	if e := os.MkdirAll(base, 0700); e != nil {
		return "", nil, e
	}
	close, e := single()
	return filepath.Join(base, "paired.dat"), close, e
}
