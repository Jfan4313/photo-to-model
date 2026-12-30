package main

import (
	"strings"
	"testing"
)

func TestFlight(t *testing.T) {
	if flight == "" {
		if len(rows("full")) != 0 {
			t.Fatal("unexpected photos")
		}
		return
	}
	if len(rows("trial")) != 16 || len(rows("full")) != 61 {
		t.Fatal("size")
	}

	if strings.Split(rows("trial")[0][1], "_")[2] != "0002" {
		t.Fatal("first frame")
	}
}
func TestOnlyApprovedTask(t *testing.T) {
	job = "invalid"
	if compute("trial") == nil {
		t.Fatal("invalid job accepted")
	}
	job = strings.Repeat("a", 24)
	if compute("other") == nil {
		t.Fatal("invalid mode accepted")
	}
}

func TestPlan(t *testing.T) {
	for _, q := range []struct {
		ram, cpu, free, count int
		mode, depth           string
		gpu                   bool
	}{
		{2560, 16, 0, 61, "auto", "medium", false}, {11300, 12, 7140, 61, "auto", "high", true},
		{11300, 12, 1200, 61, "auto", "medium", false}, {11300, 10, 6900, 61, "fast", "low", true},
		{6000, 6, 8192, 61, "detail", "medium", true}, {20000, 24, 12000, 16, "detail", "high", true},
	} {
		p := plan(q.ram, q.cpu, q.free, q.count, q.mode)
		if p.Depth != q.depth || p.GPU != q.gpu || p.Threads < 1 || p.Threads > q.cpu || p.Threads > 12 {
			t.Fatal(p)
		}
		flags := strings.Join(p.flags(), " ")
		if strings.Contains(flags, "--no-gpu") == q.gpu || strings.Contains(flags, "--feature-type sift") != q.gpu {
			t.Fatal(flags)
		}
	}
	if parseGPU("RTX 3060 Ti, 8192, 7340\n").Free != 7340 || parseGPU("unknown").Total != 0 {
		t.Fatal("VRAM")
	}
	var l accelLog
	l.read("Using GPU for extracting SIFT features")
	l.read("DensifyPointCloud --cuda-device -1")
	if l.Sift != "已选 GPU" || l.MVS != "已请求 CUDA" {
		t.Fatal(l)
	}
	l.read("GPU SIFT extraction failed")
	l.read("OpenMVS failed with GPU")
	if l.Sift != "CPU" || l.MVS != "CPU" {
		t.Fatal(l)
	}
}

func TestNative(t *testing.T) {
	for _, c := range []struct {
		ram, free, expected int
		policy              string
		gpu                 bool
	}{
		{8192, 0, 1, "auto", false}, {32768, 9000, 4, "ultra", true}, {16384, 6000, 3, "auto", true}, {4096, 2048, 1, "ultra", false}, {16384, 7500, 0, "fast", true}} {
		l, threads, g, _ := nativePlan(c.ram, 12, c.free, c.policy, true)
		if l != c.expected || g != c.gpu || threads < 1 || threads > 12 {
			t.Fatal(c, l, threads, g)
		}
	}
}
