package handler

import (
	"context"
	"errors"
	"io"
	"net/http"
	"path"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/multica-ai/multica/server/internal/documentpreview"
	db "github.com/multica-ai/multica/server/pkg/db/generated"
)

// AttachmentSlides serves only locally rendered PNG pages. Every request,
// including cache hits, rechecks the existing attachment/workspace boundary.
// Issue and comment attachments additionally resolve through their issue, so a
// hidden project cannot leak preview pages. Chat-message attachments rely on
// the same workspace-membership boundary as the download and text preview
// endpoints (file.go), which already serve them without an issue chain.
func (h *Handler) AttachmentSlides(w http.ResponseWriter, r *http.Request) {
	att, ok := h.loadAttachmentForRequest(w, r)
	if !ok {
		return
	}
	if _, ok := h.requireWorkspaceMember(w, r, uuidToString(att.WorkspaceID), "attachment not found"); !ok {
		return
	}
	issueID := att.IssueID
	if !issueID.Valid && att.CommentID.Valid {
		comment, err := h.Queries.GetComment(r.Context(), att.CommentID)
		if err != nil || comment.WorkspaceID != att.WorkspaceID {
			writeError(w, 404, "attachment not found")
			return
		}
		issueID = comment.IssueID
	}
	if !issueID.Valid && !att.ChatMessageID.Valid {
		writeError(w, 404, "result attachment not found")
		return
	}
	if issueID.Valid {
		if _, err := h.Queries.GetIssueInWorkspace(r.Context(), db.GetIssueInWorkspaceParams{ID: issueID, WorkspaceID: att.WorkspaceID}); err != nil {
			writeError(w, 404, "result attachment not found")
			return
		}
	}
	if strings.ToLower(path.Ext(att.Filename)) != ".pptx" {
		writeError(w, 415, "only PPTX slide preview is supported")
		return
	}
	page := 0
	if raw := chi.URLParam(r, "page"); raw != "" {
		n, err := strconv.Atoi(raw)
		if err != nil || n < 1 || n > 50 {
			writeError(w, 400, "invalid slide page")
			return
		}
		page = n
	}
	if h.Storage == nil {
		writeError(w, 503, "storage not configured")
		return
	}
	reader, err := h.Storage.GetReader(r.Context(), h.Storage.KeyFromURL(att.Url))
	if err != nil {
		writeError(w, 404, "attachment object not found")
		return
	}
	defer reader.Close()
	source, err := io.ReadAll(io.LimitReader(reader, documentpreview.MaxSourceBytes+1))
	if err != nil {
		writeError(w, 502, "failed to read presentation")
		return
	}
	if len(source) > documentpreview.MaxSourceBytes {
		writeError(w, 413, "presentation exceeds preview limits")
		return
	}
	// Render on a context detached from the HTTP request: a user who closes the
	// preview (or switches files) aborts the fetch mid-conversion, and without
	// this the conversion dies with it — nothing caches and the next open pays
	// the full render again. The 55s deadline still bounds the render; writing
	// the response to a disconnected client is a harmless no-op.
	ctx, cancel := context.WithTimeout(context.WithoutCancel(r.Context()), 55*time.Second)
	defer cancel()
	document, err := h.DocumentRenderer.Render(ctx, source)
	if err != nil {
		switch {
		case ctx.Err() != nil:
			writeError(w, 504, "presentation preview timed out")
		case errors.Is(err, documentpreview.ErrUnsupported):
			writeError(w, 415, "presentation format, macros or linked content are not supported")
		case errors.Is(err, documentpreview.ErrTooLarge):
			writeError(w, 413, "presentation exceeds preview limits")
		case errors.Is(err, documentpreview.ErrUnavailable):
			writeError(w, 503, "local document renderer is unavailable")
		default:
			writeError(w, 422, "presentation could not be rendered")
		}
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	if page == 0 {
		writeJSON(w, 200, struct {
			PageCount    int    `json:"page_count"`
			SourceSHA256 string `json:"source_sha256"`
		}{len(document.Pages), document.SHA256})
		return
	}
	if r.URL.Query().Get("source_sha256") != document.SHA256 {
		writeError(w, 409, "presentation changed; reopen preview")
		return
	}
	if page > len(document.Pages) {
		writeError(w, 404, "slide page not found")
		return
	}
	w.Header().Set("Content-Type", "image/png")
	w.Header().Set("Content-Length", strconv.Itoa(len(document.Pages[page-1])))
	_, _ = w.Write(document.Pages[page-1])
}
