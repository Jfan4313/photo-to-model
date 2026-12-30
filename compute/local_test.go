package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestLocalSelection(t *testing.T) {
	base = t.TempDir()
	current = nil
	t.Cleanup(func() { current = nil })
	send := func(path string, body []byte, origin string, code int) {
		r := httptest.NewRequest("POST", "http://"+address+path, bytes.NewReader(body))
		r.Header.Set("X-Local", "1")
		r.Header.Set("Origin", origin)
		if current != nil {
			r.Header.Set("X-Task", current.ID)
		}
		w := httptest.NewRecorder()
		localHTTP(w, r)
		if w.Code != code {
			t.Fatalf("%s: %d: %s", path, w.Code, w.Body)
		}
	}
	origin := "http://" + address
	labels := []string{"a", "b", "c", "d", "e", "f", "g", "h"}
	data, _ := json.Marshal(selection{Name: "测试", Labels: labels, Strategy: "auto"})
	send("/begin", data, "http://example.org", 403)
	send("/begin", data, origin, 200)
	send("/start", data, origin, 409)
	send("/photo", []byte("a"), origin, 200)
	send("/photo", []byte("a"), origin, 422)
	for _, label := range labels[1:] {
		send("/photo", []byte(label), origin, 200)
	}
	send("/start", data, origin, 200)
	if current.Phase != "queued" || current.Received != 8 {
		t.Fatal(current)
	}
	send("/begin", data, origin, 409)
	send("/discard", data, origin, 409)
	if _, err := os.Stat(filepath.Join(current.directory, "images", "frame00007.JPG")); err != nil {
		t.Fatal(err)
	}
}

type mockTransport func(*http.Request) (*http.Response, error)

func (f mockTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestSelectedAlbum(t *testing.T) {
	tmp := t.TempDir()
	images := filepath.Join(tmp, "images")
	if err := os.Mkdir(images, 0700); err != nil {
		t.Fatal(err)
	}
	source := filepath.Join(tmp, "original")
	if err := os.WriteFile(source, []byte("123"), 0600); err != nil {
		t.Fatal(err)
	}
	var data []original
	var fetched []string
	for i := 0; i < 16; i++ {
		data = append(data, original{fmt.Sprint(i), checksum(source)})
	}
	old := client
	t.Cleanup(func() { client = old })
	client = &http.Client{Transport: mockTransport(func(r *http.Request) (*http.Response, error) {
		if r.Method != "GET" {
			t.Fatal("unexpected write")
		}
		dataBytes, _ := json.Marshal(data)
		if strings.HasPrefix(r.URL.Path, "/worker/albums/lt074/") {
			fetched = append(fetched, filepath.Base(r.URL.Path))
			dataBytes = []byte("123")
		}
		return &http.Response{StatusCode: 200, ContentLength: int64(len(dataBytes)), Body: io.NopCloser(bytes.NewReader(dataBytes))}, nil
	})}
	job := localJob{request: selection{Album: "lt074", Slots: []int{0, 2, 5}, Labels: []string{"0", "2", "5"}}, Count: 3}
	if err := job.prepare(tmp, images); err != nil {
		t.Fatal(err)
	}
	if strings.Join(fetched, ",") != "0,2,5" {
		t.Fatal(fetched)
	}
	job.request.Labels[0] = "wrong"
	if err := job.prepare(tmp, images); err == nil {
		t.Fatal("missing validation")
	}
}
