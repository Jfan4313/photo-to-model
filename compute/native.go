package main

import (
	"archive/zip"
	"bufio"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"
)

var nativeMode = true

func nativePlan(ram, cpu, free int, choice string, full bool) (int, int, bool, string) {
	gpu := free >= 3100 && ram >= 6000
	cap := 1
	if ram >= 8000 {
		cap = 2
	}
	if ram >= 14000 {
		cap = 3
	}
	if ram >= 24000 {
		cap = 4
	}
	if gpu && free < 5000 {
		cap = min(cap, 2)
	}
	if gpu && free < 8000 {
		cap = min(cap, 3)
	}
	level := min(2, cap)
	if gpu && cpu >= 8 && free >= 6000 {
		level = min(3, cap)
	}
	if cpu < 6 {
		level = min(1, cap)
	}
	if k, ok := map[string]int{"fast": 0, "normal": 1, "detail": 2, "ultra": 4}[choice]; ok {
		level = min(k, cap)
	}
	if full && ram < 10000 {
		level = min(level, 1)
	}
	threads := max(1, min(12, cpu-max(1, cpu/5), ram/((level+1)*550)))
	backend := "CPU"
	if gpu {
		backend = "CUDA 候选"
	}
	label := fmt.Sprintf("%s · %s · %d 线程 · 特征 %d px", []string{"快速", "标准", "高清", "精细", "超精细"}[level], backend, threads, []int{1280, 1760, 2200, 2720, 3400}[level])
	return level, threads, gpu, label
}
func memoryReport() fields {
	total, available := physicalMemory()
	report := fields{}
	if total > 0 {
		report["totalMiB"] = total
		report["availableMiB"] = available
	}
	return report
}
func nativeInfo(cpu, gpu, ram, disk string, cpus, free int) fields {
	physicalCPU = cpus
	diskGB = free
	if runtime.GOOS == "linux" {
		mem = 8192
		physicalCPU = min(5, cpus)
		ram = "8 GiB 规划值（NAS 测试）"
	}
	snapshot := memoryReport()
	if total, ok := snapshot["totalMiB"].(int); ok {
		mem = snapshot["availableMiB"].(int)
		ram = fmt.Sprintf("%d MiB · 可用 %d MiB", total, mem)
	}
	b := nvidia()
	msg := "无可用 NVIDIA 显存读数 · 使用 CPU"
	if b.Total > 0 {
		msg = fmt.Sprintf("%s · 空闲 %d / %d MiB", b.Name, b.Free, b.Total)
	}
	ready := mem >= 4096 && (disk == "未读取" || free >= 8)
	status := "原生 COLMAP 4.2.1"
	if !ready {
		status = "内存需 4 GiB，用户盘需余 8 GiB"
	}
	info := fields{"version": "0.7", "build": "0.7.3", "memoryBudget": mem, "cuda": msg, "cpu": cpu, "gpu": gpu, "memory": ram, "threads": cpus, "os": runtime.GOOS + " / " + runtime.GOARCH, "disk": disk, "ready": ready, "docker": status, "limit": "按任务重新评估"}
	for key, value := range snapshot {
		info[key] = value
	}
	for _, k := range []string{"auto", "fast", "normal", "detail", "ultra"} {
		_, _, _, info[k] = nativePlan(mem, physicalCPU, b.Free, k, true)
		_, _, _, info[k+"16"] = nativePlan(mem, physicalCPU, b.Free, k, false)
	}
	return info
}

// Only expand our pinned distribution. No archive paths originate from job data.
func unpack(src, to string) error {
	z, e := zip.OpenReader(src)
	if e != nil {
		return e
	}
	defer z.Close()
	for _, f := range z.File {
		if !filepath.IsLocal(f.Name) || f.Mode()&os.ModeSymlink != 0 {
			return fmt.Errorf("无效路径")
		}
		if f.FileInfo().IsDir() {
			continue
		}
		dest := filepath.Join(to, f.Name)
		if e = os.MkdirAll(filepath.Dir(dest), 0700); e != nil {
			return e
		}
		r, e := f.Open()
		if e != nil {
			return e
		}
		w, e := os.OpenFile(dest, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		if e != nil {
			r.Close()
			return e
		}
		_, e = io.Copy(w, r)
		r.Close()
		ec := w.Close()
		if e != nil {
			return e
		}
		if ec != nil {
			return ec
		}
	}
	return nil
}
func sendProduct(route, path string) error {
	sum := checksum(path)
	if sum == "" {
		return fmt.Errorf("缺少成果 %s", path)
	}
	var err error
	for attempt := 0; attempt < 3; attempt++ {
		f, e := os.Open(path)
		if e != nil {
			return e
		}
		st, e := f.Stat()
		if e != nil {
			f.Close()
			return e
		}
		res, e := req("POST", route, f, st.Size(), sum)
		f.Close()
		if e == nil {
			res.Body.Close()
			return nil
		}
		err = e
		time.Sleep(time.Second * 2)
	}
	return err
}
func nativeCompute(mode string) error {
	dir := filepath.Join(base, job)
	photos := filepath.Join(dir, "images")
	if e := os.MkdirAll(photos, 0700); e != nil {
		return e
	}
	return runNative(dir, photos, mode, nil)
}
func runNative(dir, photos, mode string, local *localJob) error {
	progress := report
	if local != nil {
		progress = local.progress
	}
	python := "python3"
	engine := os.Getenv("PHOTO_MODEL_NAS_TEST")
	gpuPath := ""
	b := nvidia()
	if runtime.GOOS == "windows" {
		progress("校验原生计算库 · 首次约 138 MiB")
		cache, e := os.MkdirTemp(base, "n-")
		if e != nil {
			return e
		}
		defer os.RemoveAll(cache)
		engine = cache
		zipFile := filepath.Join(base, "native-"+nativePack[:10]+".zip")
		if e = download("native", zipFile, nativePack, 300<<20); e != nil {
			return e
		}
		if e = unpack(zipFile, engine); e != nil {
			return e
		}
		python = filepath.Join(engine, "python.exe")
		if b.Free >= 3100 && mem >= 6000 {
			progress("校验 NVIDIA 驱动与显存 · 首次约 396 MiB")
			z := filepath.Join(base, "cuda-"+cudaPack[:10]+".zip")
			if driverReady() {
				if e = download("colmap", z, cudaPack, 600<<20); e == nil {
					e = unpack(z, engine)
				}
				if e == nil {
					gpuPath = filepath.Join(engine, "bin", "colmap.exe")
				} else {
					fmt.Println(e)
				}
			}
			if gpuPath == "" {
				progress("CUDA 驱动或引擎不可用，改用 CPU")
			}
		}
	} else if engine == "" {
		return fmt.Errorf("仅 Windows 或 NAS 验证环境")
	}
	if local == nil {
		list := rows(mode)
		for k, row := range list {
			if k%8 == 0 {
				progress(fmt.Sprintf("校验原片 %d / %d", k+1, len(list)))
			}
			file := filepath.Join(base, "originals", row[1])
			if e := os.MkdirAll(filepath.Dir(file), 0700); e != nil {
				return e
			}
			if e := download(fmt.Sprintf("photo/%d", k), file, row[0], 50<<20); e != nil {
				return e
			}
			dest := filepath.Join(photos, row[1])
			if e := os.Link(file, dest); e != nil {
				if e = download(fmt.Sprintf("photo/%d", k), dest, row[0], 50<<20); e != nil {
					return e
				}
			}
		}
	} else {
		if err := local.prepare(engine, photos); err != nil {
			return err
		}
	}
	avail := 0
	if gpuPath != "" {
		avail = nvidia().Free
	}
	level, t, gpu, label := nativePlan(mem, physicalCPU, avail, strategy, mode == "full")
	args := []string{"-Bu", filepath.Join(engine, "run.py"), "images", strconv.Itoa(t), strconv.Itoa(level)}
	if local != nil {
		args = []string{"-Bu", filepath.Join(engine, "local_run.py"), strconv.Itoa(t), strconv.Itoa(level)}
	}
	if gpu {
		args = append(args, gpuPath)
	}
	if local != nil {
		local.progress(label)
	} else {
		post("progress", fields{"message": "启动本机原生重建", "config": label, "accel": "待阶段日志"})
	}
	cmd := exec.Command(python, args...)
	cmd.Dir = dir
	cmd.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8", "OPENBLAS_NUM_THREADS=1", "OMP_NUM_THREADS="+strconv.Itoa(t), "MKL_NUM_THREADS=1", "PATH="+engine+string(os.PathListSeparator)+os.Getenv("PATH"))
	log, e := os.Create(filepath.Join(dir, "run.log"))
	if e != nil {
		return e
	}
	defer log.Close()
	r, e := cmd.StdoutPipe()
	if e != nil {
		return e
	}
	cmd.Stderr = cmd.Stdout
	if e = cmd.Start(); e != nil {
		return e
	}
	rd := bufio.NewReader(io.TeeReader(r, log))
	for {
		line, er := rd.ReadString('\n')
		s := strings.TrimSpace(line)
		if strings.HasPrefix(s, "STAGE ") {
			progress(s[6:])
		}
		if strings.HasPrefix(s, "ENGINE ") {
			if local != nil {
				local.progress(s[7:])
			} else {
				post("progress", fields{"message": "重建完成", "accel": s[7:]})
			}
		}
		if local != nil && strings.HasPrefix(s, "ERROR ") {
			local.problem = s[6:]
		}
		if er != nil {
			break
		}
	}
	if e = cmd.Wait(); e != nil {
		return fmt.Errorf("建模失败 %v，检查 %s", e, dir)
	}
	if local != nil {
		return nil
	}
	out := filepath.Join(dir, "out")
	files, e := os.ReadDir(out)
	if e != nil {
		return e
	}
	for i, f := range files {
		if f.Name() == "100.glb" {
			continue
		}
		progress(fmt.Sprintf("回传并校验成果 %d / %d", i+1, len(files)))
		if e = sendProduct("file/"+f.Name(), filepath.Join(out, f.Name())); e != nil {
			return e
		}
	}
	return sendProduct("result", filepath.Join(out, "100.glb"))
}
