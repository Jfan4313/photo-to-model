package main

import (
	"crypto/rand"
	"crypto/sha256"
	"embed"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
)

//go:embed local/* engine/*.py
var app embed.FS

const address = "127.0.0.1:18489"
const maxPhoto = 64 << 20

var workerLock sync.Mutex
var localLock sync.Mutex
var current *localJob
var albumRoute = regexp.MustCompile("^albums(?:/[a-z0-9_-]{1,32}(?:/[0-9]{1,4}(?:/thumb)?)?)?$")
var outputRoute = regexp.MustCompile("^/results/([a-f0-9]{32})/(100.glb|dense.ply|report.json)$")

type selection struct {
	Name     string
	Album    string
	Slots    []int
	Labels   []string
	Strategy string
}
type localJob struct {
	ID        string
	Phase     string
	Message   string
	Count     int
	Received  int
	request   selection
	problem   string
	directory string
	hashes    map[string]bool
}
type original struct {
	Name   string `json:"name"`
	SHA256 string `json:"sha256"`
}

func serveLocal() error {
	listener, err := net.Listen("tcp4", address)
	if err != nil {
		return fmt.Errorf("本机选图端口被占用，请关闭旧计算端：%w", err)
	}
	service := http.Server{Handler: http.HandlerFunc(localHTTP), ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 5 * time.Minute}
	go service.Serve(listener)
	fmt.Println("本机选图 http://" + address + "/")
	return nil
}

func answer(w http.ResponseWriter, value any) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(value)
}
func reject(w http.ResponseWriter, status int, message string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	answer(w, fields{"error": message})
}
func localHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Content-Security-Policy", "default-src 'self'; connect-src 'self' blob:; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
	if r.Host != address || (r.Header.Get("Origin") != "" && r.Header.Get("Origin") != "http://"+address) {
		reject(w, 403, "请在本机打开选图页")
		return
	}
	path := r.URL.Path
	if r.Method == "GET" {
		switch path {
		case "/", "/local.js", "/local.css", "/preview.html", "/preview.js":
			if path == "/" {
				path = "/index.html"
			}
			data, err := app.ReadFile("local" + path)
			if err != nil {
				http.NotFound(w, r)
				return
			}
			w.Header().Set("Content-Type", map[string]string{".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css"}[filepath.Ext(path)])
			w.Write(data)
			return
		case "/history":
			entries, _ := os.ReadDir(filepath.Join(base, "local"))
			var results []fields
			for _, entry := range entries {
				if !entry.IsDir() || !regexp.MustCompile("^[a-f0-9]{32}$").MatchString(entry.Name()) {
					continue
				}
				file := filepath.Join(base, "local", entry.Name(), "complete")
				if name, err := os.ReadFile(file); err == nil {
					results = append(results, fields{"ID": entry.Name(), "Name": string(name)})
				}
			}
			answer(w, results)
			return
		case "/memory":
			answer(w, memoryReport())
			return
		case "/status":
			localLock.Lock()
			defer localLock.Unlock()
			answer(w, current)
			return
		}
		if match := outputRoute.FindStringSubmatch(path); match != nil {
			folder := filepath.Join(base, "local", match[1])
			if _, err := os.Stat(filepath.Join(folder, "complete")); err != nil {
				http.NotFound(w, r)
				return
			}
			file := filepath.Join(folder, "out", match[2])
			if match[2] == "dense.ply" {
				file = filepath.Join(folder, match[2])
			}
			http.ServeFile(w, r, file)
			return
		}
		route := strings.TrimPrefix(path, "/")
		if albumRoute.MatchString(route) && r.Header.Get("X-Local") == "1" {
			if !workerLock.TryLock() {
				reject(w, 409, "计算端正忙，请稍后重试")
				return
			}
			defer workerLock.Unlock()
			response, err := req("GET", route, nil, 0, "")
			if err != nil {
				reject(w, 503, "平台照片读取失败，请检查私网连接")
				return
			}
			defer response.Body.Close()
			w.Header().Set("Content-Type", response.Header.Get("Content-Type"))
			io.Copy(w, io.LimitReader(response.Body, maxPhoto))
			return
		}
	}
	if r.Method != "POST" || r.Header.Get("Origin") != "http://"+address || r.Header.Get("X-Local") != "1" {
		reject(w, 403, "仅接受本机选图页的操作")
		return
	}
	localLock.Lock()
	defer localLock.Unlock()
	if path == "/begin" {
		if current != nil && current.Phase != "done" && current.Phase != "failed" {
			reject(w, 409, "已有本机任务，请先完成或放弃")
			return
		}
		var request selection
		err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20)).Decode(&request)
		if err != nil || !validSelection(request) {
			reject(w, 400, "请检查项目名、照片数量或来源")
			return
		}
		id := make([]byte, 16)
		if _, err = rand.Read(id); err != nil {
			reject(w, 500, "创建任务失败")
			return
		}
		key := hex.EncodeToString(id)
		folder := filepath.Join(base, "local", key)
		if err = os.MkdirAll(filepath.Join(folder, "images"), 0700); err != nil {
			reject(w, 507, "无法创建本机目录")
			return
		}
		manifest, _ := json.Marshal(request.Labels)
		if err = os.WriteFile(filepath.Join(folder, "selection.json"), manifest, 0600); err != nil {
			reject(w, 507, "本机写入失败")
			return
		}
		current = &localJob{ID: key, Phase: "receiving", Count: len(request.Labels), request: request, directory: folder, hashes: make(map[string]bool)}
		answer(w, current)
		return
	}
	if current == nil || current.Phase != "receiving" || r.Header.Get("X-Task") != current.ID {
		reject(w, 409, "当前批次已结束，请重新选择")
		return
	}
	switch path {
	case "/photo":
		if current.request.Album != "" || current.Received >= current.Count || r.ContentLength <= 0 || r.ContentLength > maxPhoto {
			reject(w, 400, "照片大小或数量错误")
			return
		}
		if err := current.receive(r.Body, r.ContentLength); err != nil {
			reject(w, 422, err.Error())
			return
		}
	case "/start":
		if current.request.Album == "" && current.Count != current.Received {
			reject(w, 409, "照片未传完")
			return
		}
		current.Phase = "queued"
		current.Message = "等待本机计算端"
	case "/discard":
		os.RemoveAll(current.directory)
		current = nil
	default:
		reject(w, 404, "未知操作")
		return
	}
	answer(w, current)
}
func validSelection(s selection) bool {
	if len(s.Labels) < 8 || len(s.Labels) > 2000 || len(s.Name) > 240 || strings.TrimSpace(s.Name) == "" {
		return false
	}
	switch s.Strategy {
	case "auto", "fast", "normal", "detail", "ultra":
	default:
		return false
	}
	for _, label := range s.Labels {
		if len(label) > 1024 || label == "" {
			return false
		}
	}
	if s.Album == "" {
		return len(s.Slots) == 0
	}
	if !regexp.MustCompile("^[a-z0-9_-]{1,32}$").MatchString(s.Album) || len(s.Slots) != len(s.Labels) {
		return false
	}
	for i, index := range s.Slots {
		if index < 0 || index >= 2000 || (i > 0 && s.Slots[i-1] >= index) {
			return false
		}
	}
	return true
}
func (j *localJob) receive(stream io.Reader, size int64) error {
	path := filepath.Join(j.directory, "images", fmt.Sprintf("frame%05d.JPG", j.Received))
	tmp := path + ".part"
	defer os.Remove(tmp)
	file, err := os.Create(tmp)
	if err != nil {
		return err
	}
	hash := sha256.New()
	n, err := io.CopyN(io.MultiWriter(file, hash), stream, size)
	closed := file.Close()
	if err != nil || closed != nil || n != size {
		return fmt.Errorf("本机照片读取中断")
	}
	sum := hex.EncodeToString(hash.Sum(nil))
	if j.hashes[sum] {
		return fmt.Errorf("照片内容重复")
	}
	if err = os.Rename(tmp, path); err != nil {
		return err
	}
	j.hashes[sum] = true
	j.Received++
	return nil
}

func (j *localJob) progress(message string) {
	localLock.Lock()
	defer localLock.Unlock()
	j.Message = message
	fmt.Println(message)
}
func (j *localJob) prepare(engine, images string) error {
	for _, file := range []string{"sfm.py", "dense.py", "mesh.py", "local_input.py", "local_run.py"} {
		data, err := app.ReadFile("engine/" + file)
		if err != nil {
			return err
		}
		if err = os.WriteFile(filepath.Join(engine, file), data, 0600); err != nil {
			return err
		}
	}
	if j.request.Album == "" {
		return nil
	}
	route := "albums/" + j.request.Album
	response, err := req("GET", route, nil, 0, "")
	if err != nil {
		return err
	}
	defer response.Body.Close()
	var photos []original
	if err = json.NewDecoder(io.LimitReader(response.Body, 4<<20)).Decode(&photos); err != nil {
		return err
	}
	for i, index := range j.request.Slots {
		if index >= len(photos) || photos[index].Name != j.request.Labels[i] {
			return fmt.Errorf("平台照片清单已变化，请重新选择")
		}
		j.progress(fmt.Sprintf("下载所选照片 %d / %d", i+1, j.Count))
		path := filepath.Join(images, fmt.Sprintf("frame%05d.JPG", i))
		if err = download(route+"/"+strconv.Itoa(index), path, photos[index].SHA256, maxPhoto); err != nil {
			return err
		}
	}
	return nil
}

func executePending() bool {
	localLock.Lock()
	if current == nil || current.Phase != "queued" {
		localLock.Unlock()
		return false
	}
	j := current
	j.Phase = "running"
	localLock.Unlock()
	workerLock.Lock()
	defer workerLock.Unlock()
	// Keep the paired connection alive during work without sending photo data or local paths.
	stop := make(chan struct{})
	stopped := make(chan struct{})
	go func() {
		defer close(stopped)
		ticker := time.NewTicker(8 * time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-stop:
				return
			case <-ticker.C:
				post("heartbeat", memoryReport())
			}
		}
	}()
	defer func() { close(stop); <-stopped }()
	strategy = j.request.Strategy
	info := hardware()
	var err error
	if info["ready"] != true {
		err = fmt.Errorf("请检查本机内存和磁盘空间")
	} else {
		err = runNative(j.directory, filepath.Join(j.directory, "images"), "full", j)
	}
	if err == nil {
		for _, name := range []string{"out/100.glb", "out/report.json", "dense.ply"} {
			if stat, e := os.Stat(filepath.Join(j.directory, name)); e != nil || stat.Size() == 0 {
				err = fmt.Errorf("成果文件不完整")
				break
			}
		}
	}
	if err == nil {
		err = os.WriteFile(filepath.Join(j.directory, "complete"), []byte(j.request.Name), 0600)
	}
	localLock.Lock()
	defer localLock.Unlock()
	if err != nil {
		j.Phase = "failed"
		j.Message = err.Error()
		if j.problem != "" {
			j.Message = j.problem
		}
	} else {
		j.Phase = "done"
	}
	return true
}
