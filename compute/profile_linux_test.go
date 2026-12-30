package main

import (
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

type localProgress struct{ reports []string }

func (a *localProgress) RoundTrip(r *http.Request) (*http.Response, error) {
	if r.URL.Path != "/worker/progress" {
		return nil, fmt.Errorf("unexpected route %s", r.URL.Path)
	}
	data, _ := io.ReadAll(r.Body)
	a.reports = append(a.reports, string(data))
	return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("{}"))}, nil
}

// No photos or GPU required. Verify CLI selection, container probe and stage messages.
func TestSimulatedContainer(t *testing.T) {
	dir := t.TempDir()
	old, oldMem, oldCPU, oldDisk, oldJob, oldStrategy := client, mem, physicalCPU, diskGB, job, strategy
	defer func() {
		client, mem, physicalCPU, diskGB, job, strategy = old, oldMem, oldCPU, oldDisk, oldJob, oldStrategy
	}()
	sink := &localProgress{}
	client = &http.Client{Transport: sink}
	job = strings.Repeat("b", 24)
	mem, physicalCPU, diskGB, strategy = 11468, 12, 48, "auto"
	t.Setenv("PATH", dir+":"+os.Getenv("PATH"))
	t.Setenv("LAB", dir)
	t.Setenv("GPU_ID", cudaID)
	t.Setenv("CPU_ID", image)
	for name, body := range map[string]string{
		"nvidia-smi": "echo 'Test device, 8192, 7000'",
		"docker": `case "$*" in
 "image inspect "*"$GPU_ID") echo "$GPU_ID";;
 "image inspect "*"$CPU_ID") echo "$CPU_ID";;
 *"--gpus all --entrypoint python3"*) echo "CUDA $FREE";;
 *exif_header.py) echo 'if count == 1 and field_type != FieldType.ASCII:';;
 *mesh.py) echo "'--linearFit '.format(**poissonReconArgs)";;
 *"--project-path"*) echo "$*" > "$LAB/args"
 case "$*" in *"--gpus all"*) echo 'Using GPU for extracting SIFT features'
 echo 'DensifyPointCloud --cuda-device -1';; esac;;
 *) exit 1;;
 esac`,
	} {
		if e := os.WriteFile(filepath.Join(dir, name), []byte("#!/bin/sh\n"+body), 0700); e != nil {
			t.Fatal(e)
		}
	}
	for _, test := range []struct {
		free    string
		gpu     bool
		threads int
	}{{"6800", true, 5}, {"1000", false, 7}, {"missing", false, 7}} {
		t.Setenv("FREE", test.free)
		p := preflight("full")
		if p.GPU != test.gpu || p.Threads != test.threads {
			t.Fatal(p)
		}
		if err := runBuild(dir, filepath.Join(dir, "images"), p); err != nil {
			t.Fatal(err)
		}
		data, err := os.ReadFile(filepath.Join(dir, "args"))
		if err != nil {
			t.Fatal(err)
		}
		a := string(data)
		if test.gpu {
			if !strings.Contains(a, cudaID) || !strings.Contains(a, "--gpus all") || !strings.Contains(a, "--feature-type sift") || strings.Contains(a, "--no-gpu") || !strings.Contains(sink.reports[len(sink.reports)-1], "已选 GPU / 已请求 CUDA") {
				t.Fatal(a, sink.reports)
			}
		} else if !strings.Contains(a, image) || strings.Contains(a, "--gpus") || !strings.Contains(a, "--no-gpu") {
			t.Fatal(a)
		}
	}
}
