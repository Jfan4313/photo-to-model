// Local pull worker for one specific flight. No listener, arbitrary path or remote command interface.
package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	_ "embed"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"time"
)

const host = "http://127.0.0.1:18488/worker/"
const image = "sha256:dec08da40c58f67796a77b57029dc50d01e627fa2f2704e9057d470982a4fbb5"
const pack = "479dd1f437ef757c0c0d716b805fbc24e2a3cd191e21f332de268550d528b58a"

//go:embed flight.sha256
var flight string
var client = &http.Client{Timeout: 30 * time.Minute, Transport: &http.Transport{ResponseHeaderTimeout: 30 * time.Second}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
var token, job, base string
var threads int
var mem int

type fields map[string]any

func req(method, path string, r io.Reader, n int64, digest string) (*http.Response, error) {
	q, e := http.NewRequest(method, host+path, r)
	if e != nil {
		return nil, e
	}
	q.Header.Set("X-PhotoModel-Worker", "1")
	if token != "" {
		q.Header.Set("Authorization", "Bearer "+token)
	}
	if !strings.HasPrefix(path, "albums") && job != "" {
		q.Header.Set("X-Job", job)
	}
	if digest != "" {
		q.Header.Set("X-SHA256", digest)
		q.ContentLength = n
	}
	res, e := client.Do(q)
	if e != nil {
		return nil, e
	}
	if res.StatusCode != 200 {
		res.Body.Close()
		return nil, statusError{path, res.StatusCode}
	}
	return res, nil
}
func post(path string, f fields) (map[string]string, error) {
	b, e := json.Marshal(f)
	if e != nil {
		return nil, e
	}
	res, e := req("POST", path, bytes.NewReader(b), 0, "")
	if e != nil {
		return nil, e
	}
	defer res.Body.Close()
	var result map[string]string
	if path == "poll" || path == "pair" || path == "resume" {
		e = json.NewDecoder(io.LimitReader(res.Body, 2048)).Decode(&result)
	}
	return result, e
}
func report(msg string) {
	fmt.Println(msg)
	_, _ = post("progress", fields{"message": msg})
}
func output(cmd string, args ...string) string {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	out, e := exec.CommandContext(ctx, cmd, args...).Output()
	if e != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}
func hardware() fields {
	mem = 0
	cpus := runtime.NumCPU()
	cpu := runtime.GOARCH
	gpu := "未读取"
	ram := "未读取"
	disk := "未读取"
	var free int
	if runtime.GOOS == "windows" {
		// Only constant, local read-only CIM queries. No job data reaches PowerShell.
		script := `[Console]::OutputEncoding=[Text.Encoding]::UTF8;$p=Get-CimInstance Win32_Processor | Select-Object -First 1;$g=(Get-CimInstance Win32_VideoController).Name -join ', ';$m=(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory;$a=(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory;$d=[IO.DriveInfo]::new([IO.Path]::GetPathRoot($env:LOCALAPPDATA));@{cpu=$p.Name;gpu=$g;mem=[math]::Round($m/1GB);avail=[math]::Floor($a/1024);free=[math]::Floor($d.AvailableFreeSpace/1GB)} | ConvertTo-Json -Compress`
		var hw struct {
			Cpu, Gpu         string
			Mem, Free, Avail int
		}
		if json.Unmarshal([]byte(output("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script)), &hw) == nil {
			cpu = hw.Cpu
			gpu = hw.Gpu
			ram = fmt.Sprintf("%d GiB", hw.Mem)
			free = hw.Free
			disk = fmt.Sprintf("%d GiB", hw.Free)
			if hw.Mem > 0 {
				mem = hw.Mem * 1024
				if nativeMode && hw.Avail > 0 {
					ram += fmt.Sprintf(" · 空闲 %.1f GiB", float64(hw.Avail)/1024)
					mem = min(mem, hw.Avail)
				}
			}
		}
	}
	if nativeMode {
		return nativeInfo(cpu, gpu, ram, disk, cpus, free)
	}
	reason := "请启动 Docker Desktop（Linux 容器）"
	endpoint := output("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
	if os.Getenv("DOCKER_HOST") != "" {
		endpoint = os.Getenv("DOCKER_HOST")
	}
	local := strings.HasPrefix(endpoint, "npipe:////./pipe/") || strings.HasPrefix(endpoint, "unix:///")
	var cores int
	var limit int64
	cfg := output("docker", "info", "--format", "{{.OSType}} {{.NCPU}} {{.MemTotal}}")
	var system string
	fmt.Sscan(cfg, &system, &cores, &limit)
	available := int(limit / 1048576)
	if mem > 0 {
		available = min(available, mem)
	}
	mem = min(32768, available*70/100)
	physicalCPU = min(cpus, cores)
	diskGB = free
	if runtime.GOOS != "windows" {
		physicalCPU = min(physicalCPU, 3)
		mem = min(mem, 2560)
	}
	hardwareGPU = nvidia()
	auto := plan(mem, physicalCPU, hardwareGPU.Free, 61, "auto")
	threads = auto.Threads
	ok := false
	switch {
	case !local && system != "":
		reason = "仅支持本机 Docker，上下文不是本机"
	case system != "linux":
	case mem < 2048:
		reason = "Docker 可用内存偏小，请分配至少 4 GiB"
	case runtime.GOOS == "windows" && disk != "未读取" && free < 12:
		reason = "本地可用空间低于 12 GiB"
	default:
		reason = fmt.Sprintf("Linux · %d 线程 · %.1f GiB", cores, float64(limit)/(1<<30))
		ok = true
	}
	fmt.Println(cpu, cpus, "threads", gpu, ram, disk, reason)
	detected := "未检测到可用 NVIDIA 显存"
	if hardwareGPU.Total > 0 {
		detected = fmt.Sprintf("%s · 空闲 %d / %d MiB", hardwareGPU.Name, hardwareGPU.Free, hardwareGPU.Total)
	}
	return fields{"version": "0.3", "memoryBudget": mem, "cuda": detected, "fast": plan(mem, physicalCPU, hardwareGPU.Free, 61, "fast").summary(), "auto": auto.summary(), "detail": plan(mem, physicalCPU, hardwareGPU.Free, 61, "detail").summary(), "small": plan(mem, physicalCPU, hardwareGPU.Free, 16, "detail").summary(), "cpu": cpu, "gpu": gpu, "memory": ram, "threads": cpus, "os": runtime.GOOS + " / " + runtime.GOARCH, "disk": disk, "ready": ok, "docker": reason, "limit": fmt.Sprintf("%d 线程，%d MiB", threads, mem)}
}
func checksum(path string) string {
	f, e := os.Open(path)
	if e != nil {
		return ""
	}
	defer f.Close()
	h := sha256.New()
	if _, e = io.Copy(h, f); e != nil {
		return ""
	}
	return fmt.Sprintf("%x", h.Sum(nil))
}
func download(route, path, sha string, maxbytes int64) error {
	if checksum(path) == sha {
		return nil
	}
	res, e := req("GET", route, nil, 0, "")
	if e != nil {
		return e
	}
	defer res.Body.Close()
	if res.ContentLength <= 0 || res.ContentLength > maxbytes {
		return fmt.Errorf("文件大小异常")
	}
	tmp := path + ".part"
	defer os.Remove(tmp)
	f, e := os.Create(tmp)
	if e != nil {
		return e
	}
	h := sha256.New()
	n, e := io.Copy(io.MultiWriter(f, h), io.LimitReader(res.Body, maxbytes))
	err := f.Close()
	if e != nil || err != nil || n != res.ContentLength || fmt.Sprintf("%x", h.Sum(nil)) != sha {
		return fmt.Errorf("文件未通过 SHA256 校验")
	}
	return os.Rename(tmp, path)
}
func engine(dir string, image string) ([]string, error) {
	if image != cudaID {
		if output("docker", "image", "inspect", "--format", "{{.Id}}", image) != image {
			report("首次下载 NAS 引擎包，约 648 MiB")
			tar := filepath.Join(base, "odm-362.tar.gz")
			if e := download("image", tar, pack, 900<<20); e != nil {
				return nil, e
			}
			report("校验通过，正在导入本机 Docker")
			c := exec.Command("docker", "image", "load", "-i", tar)
			c.Stdout = os.Stdout
			c.Stderr = os.Stderr
			if e := c.Run(); e != nil {
				return nil, e
			}
			if output("docker", "image", "inspect", "--format", "{{.Id}}", image) != image {
				return nil, fmt.Errorf("镜像不匹配")
			}
		}
	}
	args := []string{"run", "--rm", "--pull=never", "--network=none", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user", "1000:1001", "--pids-limit", "240", "-e", "HOME=/tmp", "-e", "OPENBLAS_NUM_THREADS=1", "-e", "MALLOC_ARENA_MAX=2", "-e", "GDAL_CACHEMAX=128"}
	// Apply exactly the two verified local compatibility fixes to temporary copies.
	for i, row := range [][3]string{
		{"/code/venv/lib/python3.12/site-packages/exifread/core/exif_header.py", "if count == 1 and field_type != FieldType.ASCII:", "if count == 1 and values and field_type != FieldType.ASCII:"},
		{"/code/opendm/mesh.py", "'--linearFit '.format(**poissonReconArgs)", "'--tempDir /tmp --linearFit '.format(**poissonReconArgs)"}} {
		s := output("docker", "run", "--rm", "--network=none", "--pull=never", "--user", "1000:1001", "--cap-drop=ALL", "--entrypoint", "cat", image, row[0])
		if strings.Count(s, row[1]) != 1 {
			return nil, fmt.Errorf("未找到预期引擎文件 %d", i)
		}
		path := filepath.Join(dir, fmt.Sprintf("fix%d.py", i))
		if e := os.WriteFile(path, []byte(strings.Replace(s, row[1], row[2], 1)+"\n"), 0600); e != nil {
			return nil, e
		}
		args = append(args, "-v", path+":"+row[0]+":ro")
	}
	return args, nil
}
func rows(mode string) [][]string {
	selected := map[int]bool{2: true, 4: true, 6: true, 8: true, 9: true, 11: true, 13: true, 14: true, 20: true, 22: true, 39: true, 44: true, 45: true, 56: true, 60: true, 61: true}
	result := [][]string{}
	for _, line := range strings.Split(flight, "\n") {
		f := strings.Fields(line)
		if len(f) != 2 {
			continue
		}
		id, _ := strconv.Atoi(strings.Split(f[1], "_")[2])
		if mode == "full" || selected[id] {
			result = append(result, f)
		}
	}
	return result
}
func compute(mode string) error {
	if mode != "trial" && mode != "full" || !regexp.MustCompile("^[a-f0-9]{24}$").MatchString(job) {
		return fmt.Errorf("未知作业")
	}
	if nativeMode {
		return nativeCompute(mode)
	}
	dir := filepath.Join(base, job)
	photos := filepath.Join(dir, "flight", "images")
	if e := os.MkdirAll(photos, 0700); e != nil {
		return e
	}
	p := preflight(mode)
	var e error
	list := rows(mode)
	for k, row := range list {
		if k%5 == 0 {
			report(fmt.Sprintf("接收并验证照片 %d / %d", k+1, len(list)))
		}
		if e = download(fmt.Sprintf("photo/%d", k), filepath.Join(photos, row[1]), row[0], 50<<20); e != nil {
			return e
		}
	}
	runDir := dir
	e = runBuild(dir, photos, p)
	if e != nil && p.GPU {
		fmt.Println(e)
		report("GPU 作业异常，单独目录用 CPU 重试一次")
		p = plan(mem, physicalCPU, 0, len(list), strategy)
		runDir = filepath.Join(dir, "retry")
		if e = os.MkdirAll(filepath.Join(runDir, "flight", "images"), 0700); e != nil {
			return e
		}
		e = runBuild(runDir, photos, p)
	}
	if e != nil {
		return e
	}
	out := filepath.Join(runDir, "flight", "odm_texturing", "odm_textured_model_geo.glb")
	fmt.Println("GLB:", out)
	h := checksum(out)
	if h == "" {
		return fmt.Errorf("未生成 GLB")
	}
	for n := 0; n < 3; n++ {
		report("模型已保存，回传 NAS")
		f, err := os.Open(out)
		if err != nil {
			return err
		}
		st, err := f.Stat()
		if err != nil {
			f.Close()
			return err
		}
		res, err := req("POST", "result", f, st.Size(), h)
		f.Close()
		if err == nil {
			res.Body.Close()
			return nil
		}
		time.Sleep(2 * time.Second)
	}
	return fmt.Errorf("模型在本机，回传失败")
}
func work() error {
	root, e := os.UserCacheDir()
	if e != nil {
		return e
	}
	base = filepath.Join(root, "PhotoModel")
	fmt.Println("照片转三维模型 · 本机计算 0.7.3 / 原生 CUDA + CPU")
	fmt.Println("本机工作目录", base)
	fmt.Println("配对后在建模任务页打开本机选图。计算期间请保持此窗口开启。")
	path, release, e := setup()
	if e != nil {
		return e
	}
	defer release()
	if e = connect(path, true); e != nil {
		return e
	}
	if runtime.GOOS == "windows" {
		if e := serveLocal(); e != nil {
			return e
		}
	}
	for {
		if executePending() {
			continue
		}
		r, e := post("poll", memoryReport())
		if e != nil {
			if s, ok := e.(statusError); ok && s.code == 401 {
				workerLock.Lock()
				e = connect(path, false)
				workerLock.Unlock()
				if e != nil {
					return e
				}
			} else {
				time.Sleep(8 * time.Second)
			}
			continue
		}
		if r["refresh"] == "1" {
			if _, e = post("hardware", hardware()); e != nil {
				fmt.Println("配置刷新暂未送达")
			}
		}
		if r["id"] != "" {
			workerLock.Lock()
			job = r["id"]
			strategy = r["strategy"]
			if strategy != "detail" && strategy != "fast" && strategy != "normal" && strategy != "ultra" {
				strategy = "auto"
			}
			done := make(chan struct{})
			finished := make(chan struct{})
			go func() {
				defer close(finished)
				for {
					select {
					case <-done:
						return
					case <-time.After(8 * time.Second):
						post("poll", memoryReport())
					}
				}
			}()
			info := hardware()
			post("hardware", info)
			if info["ready"] == true {
				e = compute(r["mode"])
			} else {
				e = fmt.Errorf("当前内存或磁盘空间不足")
			}
			close(done)
			<-finished
			if e != nil {
				post("progress", fields{"message": "本机任务失败，查看计算端窗口与 run.log", "failed": true})
				fmt.Println(e)
			} else {
				fmt.Println("完成并已回传。")
			}
			job = ""
			workerLock.Unlock()
			if runtime.GOOS != "windows" {
				return e
			}
		}
		time.Sleep(3 * time.Second)
	}
}
func main() {
	if e := work(); e != nil {
		fmt.Println("错误", e)
		if runtime.GOOS == "windows" {
			fmt.Println("按回车退出")
			fmt.Scanln()
		}
		os.Exit(1)
	}
}

func runBuild(dir, photos string, p profile) error {
	id := image
	if p.GPU {
		id = cudaID
	}
	args, e := engine(dir, id)
	if e != nil {
		return e
	}
	if p.GPU {
		args = append(args, "--gpus", "all")
	}
	count := strconv.Itoa(p.Threads)
	args = append(args, "--name", "photo-model-"+job, "--cpus", count, "--memory", strconv.Itoa(mem)+"m", "-e", "OMP_NUM_THREADS="+count, "-v", dir+":/datasets", "-v", photos+":/datasets/flight/images:ro", id, "--project-path", "/datasets", "flight")
	args = append(args, p.flags()...)
	args = append(args, "--use-3dmesh", "--orthophoto-resolution", "8", "--gltf", "--skip-report", "--skip-orthophoto")
	accText := "CPU / CPU"
	if p.GPU {
		accText = "CUDA 自检通过，等待阶段日志"
	}
	post("progress", fields{"message": "本机开始计算", "config": strings.Replace(p.summary(), "CUDA 候选", "CUDA 可用", 1), "accel": accText})
	label, _ := json.MarshalIndent(p, "", "  ")
	os.WriteFile(filepath.Join(dir, "profile.json"), label, 0600)
	log, e := os.Create(filepath.Join(dir, "run.log"))
	if e != nil {
		return e
	}
	defer log.Close()
	cmd := exec.Command("docker", args...)
	pipe, e := cmd.StdoutPipe()
	if e != nil {
		return e
	}
	cmd.Stderr = cmd.Stdout
	if e = cmd.Start(); e != nil {
		return e
	}
	acc := accelLog{"CPU", "CPU"}
	if p.GPU {
		acc = accelLog{"待确认", "待确认"}
	}
	scan := bufio.NewReader(io.TeeReader(pipe, log))
	for {
		line, err := scan.ReadString('\n')
		before := acc
		acc.read(line)
		if acc != before {
			post("progress", fields{"message": "阶段更新", "accel": acc.Sift + " / " + acc.MVS})
		}
		if strings.Contains(line, "Running ") && strings.Contains(line, "stage") {
			for _, key := range strings.Fields("dataset opensfm openmvs odm_filterpoints odm_meshing mvs_texturing odm_georeferencing odm_postprocess") {
				if strings.Contains(line, key) {
					report("本机计算 · " + key)
				}
			}
		}
		if err != nil {
			break
		}
	}
	if e = cmd.Wait(); e != nil {
		return fmt.Errorf("引擎未完成 %v，请查看 %s", e, dir)
	}

	return nil
}
