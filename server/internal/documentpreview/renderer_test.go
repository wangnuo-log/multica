package documentpreview

import (
	"archive/zip"
	"bytes"
	"context"
	"errors"
	"image"
	"image/png"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func packageBytes(t *testing.T, files map[string][]byte) []byte {
	t.Helper()
	var body bytes.Buffer
	z := zip.NewWriter(&body)
	for name, data := range files {
		f, err := z.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = f.Write(data); err != nil {
			t.Fatal(err)
		}
	}
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	return body.Bytes()
}
func sourceBytes(t *testing.T, label string) []byte {
	return packageBytes(t, map[string][]byte{"ppt/presentation.xml": []byte("<presentation/>"), "ppt/slides/slide1.xml": []byte("<slide>" + label + "</slide>")})
}
func outputBytes(t *testing.T) []byte {
	var imageBytes bytes.Buffer
	if err := png.Encode(&imageBytes, image.NewRGBA(image.Rect(0, 0, 16, 9))); err != nil {
		t.Fatal(err)
	}
	return packageBytes(t, map[string][]byte{"slides.pdf": []byte("%PDF"), "slides_1.png": imageBytes.Bytes()})
}

func TestValidatePresentation(t *testing.T) {
	if n, err := Validate(sourceBytes(t, "ok")); n != 1 || err != nil {
		t.Fatalf("valid: %d %v", n, err)
	}
	for name, files := range map[string]map[string][]byte{
		"macro":                     {"ppt/presentation.xml": {}, "ppt/slides/slide1.xml": {}, "ppt/vbaProject.bin": {}},
		"embedded object":           {"ppt/presentation.xml": {}, "ppt/slides/slide1.xml": {}, "ppt/embeddings/object.bin": {}},
		"uppercase embedded object": {"ppt/presentation.xml": {}, "ppt/slides/slide1.xml": {}, "ppt/EMBEDDINGS/object.bin": {}},
		"external reference":        {"ppt/presentation.xml": {}, "ppt/slides/slide1.xml": {}, "ppt/_rels/presentation.xml.rels": []byte(`<Relationships><Relationship TargetMode="External" Target="https://example.invalid/data"/></Relationships>`)},
		"external linked media":     {"ppt/presentation.xml": {}, "ppt/slides/slide1.xml": {}, "ppt/slides/_rels/slide1.xml.rels": []byte(`<Relationships><Relationship Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/video" TargetMode="External" Target="https://example.invalid/video.mp4"/></Relationships>`)},
		"path escape":               {"ppt/presentation.xml": {}, "ppt/slides/slide1.xml": {}, "../outside": {}},
		"malformed relationship":    {"ppt/presentation.xml": {}, "ppt/slides/slide1.xml": {}, "ppt/_rels/presentation.xml.rels": []byte(`<broken`)},
		"missing presentation":      {"ppt/slides/slide1.xml": {}},
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := Validate(packageBytes(t, files)); !errors.Is(err, ErrUnsupported) {
				t.Fatalf("%v", err)
			}
		})
	}
	if n, err := Validate(packageBytes(t, map[string][]byte{
		"ppt/presentation.xml": {},
		"ppt/slides/slide1.xml": {},
		"ppt/slides/_rels/slide1.xml.rels": []byte(`<Relationships><Relationship Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" TargetMode="External" Target="https://multica.example.test/api/attachments/x/download#page=1"/></Relationships>`),
	})); n != 1 || err != nil {
		t.Fatalf("hyperlink citation: %d %v", n, err)
	}
	if _, err := Validate([]byte("not a presentation")); !errors.Is(err, ErrUnsupported) {
		t.Fatal(err)
	}
	if _, err := Validate(make([]byte, MaxSourceBytes+1)); !errors.Is(err, ErrTooLarge) {
		t.Fatal(err)
	}
	files := map[string][]byte{"ppt/presentation.xml": {}}
	for i := 0; i < 51; i++ {
		files["ppt/slides/slide"+strings.Repeat("a", i+1)+".xml"] = []byte("x")
	}
	if _, err := Validate(packageBytes(t, files)); !errors.Is(err, ErrTooLarge) {
		t.Fatal(err)
	}
}

func TestRendererMultipartCacheAndSourceChange(t *testing.T) {
	output := outputBytes(t)
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if r.URL.Path != "/forms/libreoffice/convert" || r.Method != "POST" {
			t.Error("wrong route")
		}
		if r.Header.Get("Authorization") != "" || r.Header.Get("Cookie") != "" {
			t.Error("credentials forwarded")
		}
		if err := r.ParseMultipartForm(2 << 20); err != nil {
			t.Error(err)
			return
		}
		defer r.MultipartForm.RemoveAll()
		if r.FormValue("stages") != `[{"op":"render","pages":"all","dpi":96}]` {
			t.Error("wrong render stage")
		}
		file, header, err := r.FormFile("files")
		if err != nil {
			t.Error(err)
			return
		}
		defer file.Close()
		if header.Filename != "presentation.pptx" {
			t.Error("filename metadata forwarded")
		}
		if _, err := io.ReadAll(file); err != nil {
			t.Error(err)
		}
		w.Header().Set("Content-Type", "application/zip")
		_, _ = w.Write(output)
	}))
	defer server.Close()
	r := New(server.URL)
	source := sourceBytes(t, "first")
	first, err := r.Render(context.Background(), source)
	if err != nil || len(first.Pages) != 1 || len(first.SHA256) != 64 {
		t.Fatalf("%+v %v", first, err)
	}
	if _, err := r.Render(context.Background(), source); err != nil {
		t.Fatal(err)
	}
	if calls.Load() != 1 {
		t.Fatal("cache not reused")
	}
	changed, err := r.Render(context.Background(), sourceBytes(t, "second"))
	if err != nil || changed.SHA256 == first.SHA256 || calls.Load() != 2 {
		t.Fatalf("stale source: %+v %v", changed, err)
	}
}

func TestRendererFailuresAndCancellation(t *testing.T) {
	if _, err := New("").Render(context.Background(), sourceBytes(t, "x")); !errors.Is(err, ErrUnavailable) {
		t.Fatal(err)
	}
	r := New("http://unused.invalid")
	r.gate <- struct{}{}
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	if _, err := r.Render(ctx, sourceBytes(t, "x")); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatal(err)
	}
	for _, status := range []int{400, 500} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(status) }))
		_, err := New(server.URL).Render(context.Background(), sourceBytes(t, "x"))
		server.Close()
		if !errors.Is(err, ErrConversion) {
			t.Fatal(err)
		}
	}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { time.Sleep(100 * time.Millisecond) }))
	defer server.Close()
	deadlineCtx, deadlineCancel := context.WithTimeout(context.Background(), 10*time.Millisecond)
	defer deadlineCancel()
	if _, err := New(server.URL).Render(deadlineCtx, sourceBytes(t, "x")); err == nil {
		t.Fatal("cancel ignored")
	}
	if _, err := parsePages([]byte("invalid"), 1); !errors.Is(err, ErrConversion) {
		t.Fatal(err)
	}
	if _, err := parsePages(outputBytes(t), 2); !errors.Is(err, ErrConversion) {
		t.Fatal("page mismatch accepted")
	}
	bad := packageBytes(t, map[string][]byte{"slides_1.png": []byte("not png")})
	if _, err := parsePages(bad, 1); !errors.Is(err, ErrConversion) {
		t.Fatal(err)
	}
}
