// Package documentpreview renders PPTX bytes through an operator-configured,
// local Gotenberg service. No source URLs, credentials or callbacks are sent.
package documentpreview

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/xml"
	"errors"
	"fmt"
	"image/png"
	"io"
	"mime/multipart"
	"net/http"
	"path"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const MaxSourceBytes = 20 << 20
const maxOutputBytes = 64 << 20
const maxPages = 50

var (
	ErrUnsupported = errors.New("unsupported presentation")
	ErrTooLarge    = errors.New("presentation exceeds preview limits")
	ErrUnavailable = errors.New("local document renderer is unavailable")
	ErrConversion  = errors.New("presentation could not be rendered")
)

type Document struct {
	SHA256 string
	Pages  [][]byte
}
type cached struct {
	document *Document
	created  time.Time
	size     int
}
type Renderer struct {
	URL    string
	Client *http.Client
	mu     sync.Mutex
	cache  map[string]cached
	gate   chan struct{}
}

func New(url string) *Renderer {
	return &Renderer{URL: strings.TrimRight(url, "/"), Client: &http.Client{
		Timeout: 60 * time.Second, Transport: &http.Transport{Proxy: nil, MaxIdleConns: 2, IdleConnTimeout: time.Minute},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}, cache: make(map[string]cached), gate: make(chan struct{}, 1)}
}

// Validate rejects oversized packages, macros, embedded executable objects and
// external relationships before the bytes cross the renderer boundary. Hyperlink
// relationships are the one allowed external target: conversion renders static
// PNG pages and LibreOffice does not dereference hyperlink targets, so citation
// links in generated decks stay inert; linked media or OLE objects would be
// fetched by the renderer and remain rejected.
func Validate(source []byte) (int, error) {
	if len(source) > MaxSourceBytes {
		return 0, ErrTooLarge
	}
	z, err := zip.NewReader(bytes.NewReader(source), int64(len(source)))
	if err != nil {
		return 0, ErrUnsupported
	}
	if len(z.File) > 5000 {
		return 0, ErrTooLarge
	}
	var total uint64
	pages := 0
	presentation := false
	for _, file := range z.File {
		name := file.Name
		if strings.Contains(name, "\\") || strings.HasPrefix(name, "/") || strings.HasPrefix(name, "../") || name == ".." || path.Clean(name) != strings.TrimSuffix(name, "/") || strings.Contains(strings.ToLower(name), "vbaproject") || strings.HasPrefix(strings.ToLower(name), "ppt/embeddings/") {
			return 0, ErrUnsupported
		}
		if file.UncompressedSize64 > 128<<20 || total+file.UncompressedSize64 > 128<<20 {
			return 0, ErrTooLarge
		}
		total += file.UncompressedSize64
		if file.FileInfo().IsDir() {
			continue
		}
		if name == "ppt/presentation.xml" {
			presentation = true
		}
		if strings.HasPrefix(name, "ppt/slides/slide") && strings.HasSuffix(name, ".xml") && !strings.Contains(strings.TrimPrefix(name, "ppt/slides/"), "/") {
			pages++
		}
		reader, err := file.Open()
		if err != nil {
			return 0, ErrUnsupported
		}
		if strings.HasSuffix(name, ".rels") {
			if file.UncompressedSize64 > 2<<20 {
				reader.Close()
				return 0, ErrTooLarge
			}
			decoder := xml.NewDecoder(io.LimitReader(reader, 2<<20+1))
			for {
				token, e := decoder.Token()
				if e == io.EOF {
					break
				}
				if e != nil {
					reader.Close()
					return 0, ErrUnsupported
				}
				if start, ok := token.(xml.StartElement); ok {
					isHyperlink := false
					for _, a := range start.Attr {
						if a.Name.Local == "Type" && strings.HasSuffix(strings.ToLower(a.Value), "/hyperlink") {
							isHyperlink = true
						}
					}
					for _, a := range start.Attr {
						if a.Name.Local == "TargetMode" && strings.EqualFold(a.Value, "External") && !isHyperlink {
							reader.Close()
							return 0, ErrUnsupported
						}
					}
				}
			}
		} else {
			if _, err = io.Copy(io.Discard, io.LimitReader(reader, 128<<20+1)); err != nil {
				reader.Close()
				return 0, ErrUnsupported
			}
		}
		reader.Close()
	}
	if !presentation || pages == 0 {
		return 0, ErrUnsupported
	}
	if pages > maxPages {
		return 0, ErrTooLarge
	}
	return pages, nil
}

// Render converts the presentation once per source hash and caches the PNG
// pages. Callers wait for the single render slot instead of failing outright —
// the first conversion of a large deck can take well over ten seconds, and a
// user reopening the preview would otherwise fail against the very conversion
// they are waiting for. The caller owns the context lifetime: handlers pass a
// detached, deadline-bounded context so a user who closes the preview does not
// cancel the conversion, and the result still caches for the next open.
func (r *Renderer) Render(ctx context.Context, source []byte) (*Document, error) {
	if r == nil || r.URL == "" {
		return nil, ErrUnavailable
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	hash := sha256.Sum256(source)
	key := hex.EncodeToString(hash[:])
	r.mu.Lock()
	entry, ok := r.cache[key]
	r.mu.Unlock()
	if ok && time.Since(entry.created) < 10*time.Minute {
		return entry.document, nil
	}
	count, err := Validate(source)
	if err != nil {
		return nil, err
	}
	select {
	case r.gate <- struct{}{}:
		defer func() { <-r.gate }()
	case <-ctx.Done():
		return nil, ctx.Err()
	}
	// The slot just freed: a concurrent request may have cached this key meanwhile.
	r.mu.Lock()
	entry, ok = r.cache[key]
	r.mu.Unlock()
	if ok && time.Since(entry.created) < 10*time.Minute {
		return entry.document, nil
	}
	var body bytes.Buffer
	writer := multipart.NewWriter(&body)
	file, err := writer.CreateFormFile("files", "presentation.pptx")
	if err != nil {
		return nil, ErrConversion
	}
	if _, err = file.Write(source); err != nil {
		return nil, ErrConversion
	}
	if err = writer.WriteField("stages", `[{"op":"render","pages":"all","dpi":96}]`); err != nil {
		return nil, ErrConversion
	}
	if err = writer.Close(); err != nil {
		return nil, ErrConversion
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, r.URL+"/forms/libreoffice/convert", &body)
	if err != nil {
		return nil, ErrUnavailable
	}
	request.Header.Set("Content-Type", writer.FormDataContentType())
	request.Header.Set("Gotenberg-Output-Filename", "slides")
	response, err := r.Client.Do(request)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	defer response.Body.Close()
	if response.StatusCode != 200 {
		return nil, ErrConversion
	}
	data, err := io.ReadAll(io.LimitReader(response.Body, maxOutputBytes+1))
	if err != nil {
		return nil, ErrConversion
	}
	if len(data) > maxOutputBytes {
		return nil, ErrTooLarge
	}
	pages, err := parsePages(data, count)
	if err != nil {
		return nil, err
	}
	document := &Document{SHA256: key, Pages: pages}
	size := 0
	for _, p := range pages {
		size += len(p)
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	now := time.Now()
	total := size
	for key, value := range r.cache {
		if now.Sub(value.created) > 10*time.Minute {
			delete(r.cache, key)
		} else {
			total += value.size
		}
	}
	for total > maxOutputBytes && len(r.cache) > 0 {
		var oldest string
		var oldestAt time.Time
		for k, v := range r.cache {
			if oldest == "" || v.created.Before(oldestAt) {
				oldest = k
				oldestAt = v.created
			}
		}
		total -= r.cache[oldest].size
		delete(r.cache, oldest)
	}
	r.cache[key] = cached{document: document, created: now, size: size}
	return document, nil
}

var pageName = regexp.MustCompile(`_(\d+)\.png$`)

func parsePages(data []byte, expected int) ([][]byte, error) {
	z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return nil, ErrConversion
	}
	if len(z.File) > maxPages+2 {
		return nil, ErrTooLarge
	}
	type page struct {
		number int
		body   []byte
	}
	var pages []page
	total := 0
	for _, file := range z.File {
		match := pageName.FindStringSubmatch(file.Name)
		if match == nil {
			continue
		}
		n, _ := strconv.Atoi(match[1])
		if n < 1 || n > maxPages || file.UncompressedSize64 > 8<<20 {
			return nil, ErrTooLarge
		}
		reader, err := file.Open()
		if err != nil {
			return nil, ErrConversion
		}
		body, err := io.ReadAll(io.LimitReader(reader, 8<<20+1))
		reader.Close()
		if err != nil {
			return nil, ErrConversion
		}
		if len(body) > 8<<20 {
			return nil, ErrTooLarge
		}
		total += len(body)
		if total > maxOutputBytes {
			return nil, ErrTooLarge
		}
		config, err := png.DecodeConfig(bytes.NewReader(body))
		if err != nil || config.Width < 1 || config.Height < 1 || config.Width > 4096 || config.Height > 4096 {
			return nil, ErrConversion
		}
		pages = append(pages, page{n, body})
	}
	if len(pages) != expected {
		return nil, ErrConversion
	}
	sort.Slice(pages, func(i, j int) bool { return pages[i].number < pages[j].number })
	result := make([][]byte, len(pages))
	for i, p := range pages {
		if p.number != i+1 {
			return nil, ErrConversion
		}
		result[i] = p.body
	}
	return result, nil
}
