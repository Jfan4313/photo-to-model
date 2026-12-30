package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
)

const cudaID = "sha256:7528501cffe681684231dc487ee0c2918d560cda30da61f32894f8080cc4a8e4"
const cudaRef = "opendronemap/odm@sha256:de063a4846d1c20e3fc32ef8a67b6416b7da8934cd7cb6a02ad558686b1740b3"
const gpuPack = "efc83f466de18bedf7026846282e06a58851eba3fb1424888856550334f34b23"
const cudaProbe = `import ctypes as c,shutil
assert shutil.which('nvidia-smi')
lib=c.CDLL('libcuda.so.1')
assert lib.cuInit(0)==0
n=c.c_int()
assert lib.cuDeviceGetCount(c.byref(n))==0 and n.value>0
dev=c.c_int()
assert lib.cuDeviceGet(c.byref(dev),0)==0
ctx=c.c_void_p()
assert lib.cuDevicePrimaryCtxRetain(c.byref(ctx),dev)==0
assert lib.cuCtxSetCurrent(ctx)==0
free,total=c.c_size_t(),c.c_size_t()
assert lib.cuMemGetInfo_v2(c.byref(free),c.byref(total))==0
print('CUDA',free.value//1048576)`

type board struct {
	Name        string
	Total, Free int
}
type profile struct {
	GPU                   bool
	Feature, Depth        string
	Mesh, Octree, Threads int
}

var hardwareGPU board
var diskGB, physicalCPU int
var strategy = "auto"

func nvidia() board {
	// WSL2 exposes NVIDIA devices collectively. Budget for the least free one.
	return parseGPU(output("nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"))
}
func parseGPU(s string) board {
	var b board
	for _, line := range strings.Split(s, "\n") {
		a := strings.Split(line, ",")
		if len(a) != 3 {
			continue
		}
		total, e := strconv.Atoi(strings.TrimSpace(a[1]))
		free, f := strconv.Atoi(strings.TrimSpace(a[2]))
		if e != nil || f != nil || total <= 0 || free < 0 || free > total {
			continue
		}
		if b.Total == 0 || free < b.Free {
			b = board{strings.TrimSpace(a[0]), total, free}
		}
	}
	return b
}
func plan(ram, cpus, vram, count int, mode string) profile {
	// For 5280x3956 input. Select coarse resource tiers, do not raise concurrency with depth cost.
	p := profile{GPU: vram >= 3000 && ram >= 3584, Feature: "medium", Depth: "medium", Mesh: 280000, Octree: 10}
	big := count > 32
	if mode == "fast" {
		p.Mesh = 190000
		p.Octree = 9
		if big || ram < 4096 {
			p.Depth = "low"
		}
	} else {
		if ram >= 5500 && (p.GPU || cpus >= 6 || mode == "detail") {
			p.Feature = "high"
			p.Mesh = 480000
			p.Octree = 11
		}
		if ram >= 8192 && ((p.GPU && vram >= 5400) || mode == "detail" && (!p.GPU || vram >= 4200)) {
			p.Depth = "high"
			p.Mesh = 720000
			p.Octree = 11
		}
		if mode == "detail" && ram >= 16384 && vram >= 10240 && !big {
			p.Feature = "ultra"
			p.Mesh = 1000000
			p.Octree = 12
		}
	}
	cost := 1050
	if p.Feature == "high" {
		cost = 1480
	}
	if p.Depth == "high" {
		cost = 1950
	}
	if p.Feature == "ultra" {
		cost = 3400
	}
	p.Threads = max(1, min(12, cpus-max(1, cpus/5), ram/cost))
	if runtime.GOOS != "windows" && ram <= 2560 {
		p.Threads = min(p.Threads, 2)
	}
	return p
}
func (p profile) summary() string {
	accel := "CPU"
	if p.GPU {
		accel = "CUDA 候选"
	}
	return fmt.Sprintf("%s · %d 线程 · 特征 %s · 深度 %s · %d 万顶点", accel, p.Threads, p.Feature, p.Depth, p.Mesh/10000)
}
func (p profile) flags() []string {
	args := []string{"--max-concurrency", strconv.Itoa(p.Threads), "--feature-quality", p.Feature, "--pc-quality", p.Depth, "--mesh-size", strconv.Itoa(p.Mesh), "--mesh-octree-depth", strconv.Itoa(p.Octree)}
	if p.GPU {
		return append(args, "--feature-type", "sift")
	}
	return append(args, "--no-gpu", "--feature-type", "dspsift")
}
func loadCUDA() bool {
	if output("docker", "image", "inspect", "--format", "{{.Id}}", cudaID) == cudaID {
		return true
	}
	var cmd *exec.Cmd
	if len(gpuPack) == 64 {
		report("首次准备 CUDA 引擎，约 3.04 GiB")
		tar := filepath.Join(base, "odm-362-gpu.tar")
		if e := download("gpu", tar, gpuPack, 4<<30); e != nil {
			fmt.Println(e)
			return false
		}
		cmd = exec.Command("docker", "image", "load", "-i", tar)
	} else {
		report("从官方仓库获取指定版本的 GPU 镜像")
		cmd = exec.Command("docker", "pull", cudaRef)
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stdout
	return cmd.Run() == nil && output("docker", "image", "inspect", "--format", "{{.Id}}", cudaID) == cudaID
}
func preflight(mode string) profile {
	count := len(rows(mode))
	boardNow := nvidia()
	p := plan(mem, physicalCPU, boardNow.Free, count, strategy)
	if !p.GPU {
		return p
	}
	report("检查 Docker 的 NVIDIA 设备与 CUDA 上下文")
	if diskGB < 18 && diskGB > 0 {
		report("空间不足以准备 GPU 包，改用 CPU")
		return plan(mem, physicalCPU, 0, count, strategy)
	}
	if loadCUDA() {
		status := output("docker", "run", "--rm", "--pull=never", "--network=none", "--cap-drop=ALL", "--user", "1000:1001", "--security-opt=no-new-privileges", "--gpus", "all", "--entrypoint", "python3", cudaID, "-c", cudaProbe)
		var name string
		var available int
		fmt.Sscan(status, &name, &available)
		if name == "CUDA" && available > 0 {
			p = plan(mem, physicalCPU, min(available, boardNow.Free), count, strategy)
			if p.GPU {
				report("CUDA 上下文检测成功")
				return p
			}
		}
	}
	report("GPU 包、显存或 Docker CUDA 检测未通过，切换 CPU")
	return plan(mem, physicalCPU, 0, count, strategy)
}

type accelLog struct{ Sift, MVS string }

func (l *accelLog) read(s string) {
	switch {
	case strings.Contains(s, "Using GPU for extracting SIFT features"):
		l.Sift = "已选 GPU"
	case strings.Contains(s, "GPU SIFT extraction failed") || strings.Contains(s, "Using CPU for extracting SIFT") || strings.Contains(s, "No nvidia-smi detected"):
		l.Sift = "CPU"
	case strings.Contains(s, "DensifyPointCloud") && strings.Contains(s, "--cuda-device -1"):
		l.MVS = "已请求 CUDA"
	case strings.Contains(s, "OpenMVS failed with GPU") || strings.Contains(s, "--cuda-device -2"):
		l.MVS = "CPU"
	}
}
