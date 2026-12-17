package handler

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/json"
	"github.com/go-chi/chi/v5"
	"github.com/google/uuid"
	"image"
	"image/png"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"

	"github.com/multica-ai/multica/server/internal/documentpreview"
	"github.com/multica-ai/multica/server/internal/storage"
	db "github.com/multica-ai/multica/server/pkg/db/generated"
)

func slideTestZip(t *testing.T, files map[string][]byte) []byte {
	t.Helper()
	var out bytes.Buffer
	z := zip.NewWriter(&out)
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
	return out.Bytes()
}

func TestAttachmentSlides_AccessVersionAndDeletion(t *testing.T) {
	if testHandler == nil {
		t.Skip("database not available")
	}
	ctx := context.Background()
	var issueID string
	if err := testPool.QueryRow(ctx, `INSERT INTO issue (workspace_id,number,title,status,creator_type,creator_id) VALUES ($1,65000,'PPTX preview fixture','backlog','member',$2) RETURNING id`, testWorkspaceID, testUserID).Scan(&issueID); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { testPool.Exec(ctx, `DELETE FROM issue WHERE id=$1`, issueID) })
	t.Setenv("LOCAL_UPLOAD_DIR", t.TempDir())
	t.Setenv("LOCAL_UPLOAD_BASE_URL", "")
	store := storage.NewLocalStorageFromEnv()
	originalStorage, originalRenderer := testHandler.Storage, testHandler.DocumentRenderer
	testHandler.Storage = store
	t.Cleanup(func() { testHandler.Storage = originalStorage; testHandler.DocumentRenderer = originalRenderer })
	var imageBytes bytes.Buffer
	if err := png.Encode(&imageBytes, image.NewRGBA(image.Rect(0, 0, 16, 9))); err != nil {
		t.Fatal(err)
	}
	output := slideTestZip(t, map[string][]byte{"slides_1.png": imageBytes.Bytes()})
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		w.Header().Set("Content-Type", "application/zip")
		_, _ = w.Write(output)
	}))
	defer server.Close()
	testHandler.DocumentRenderer = documentpreview.New(server.URL)
	source := func(label string) []byte {
		return slideTestZip(t, map[string][]byte{"ppt/presentation.xml": []byte("<presentation/>"), "ppt/slides/slide1.xml": []byte(label)})
	}
	url, err := store.Upload(ctx, "slide-preview-test.pptx", source("first"), "application/octet-stream", "slides.pptx")
	if err != nil {
		t.Fatal(err)
	}
	att, err := testHandler.Queries.CreateAttachment(ctx, db.CreateAttachmentParams{ID: parseUUID(uuid.NewString()), WorkspaceID: parseUUID(testWorkspaceID), IssueID: parseUUID(issueID), UploaderType: "member", UploaderID: parseUUID(testUserID), Filename: "slides.pptx", Url: url, ContentType: "application/octet-stream", SizeBytes: 200})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { testPool.Exec(ctx, `DELETE FROM attachment WHERE id=$1`, att.ID) })
	id := uuidToString(att.ID)
	read := func(user, workspace, page, hash string) *httptest.ResponseRecorder {
		r := newRequestAs(user, "GET", "/api/attachments/"+id+"/slides?source_sha256="+hash, nil)
		r.Header.Set("X-Workspace-ID", workspace)
		params := chi.NewRouteContext()
		params.URLParams.Add("id", id)
		if page != "" {
			params.URLParams.Add("page", page)
		}
		r = r.WithContext(context.WithValue(r.Context(), chi.RouteCtxKey, params))
		w := httptest.NewRecorder()
		testHandler.AttachmentSlides(w, r)
		return w
	}
	for _, args := range [][2]string{{"00000000-0000-4000-8000-000000000099", testWorkspaceID}, {testUserID, "00000000-0000-4000-8000-000000000099"}} {
		if w := read(args[0], args[1], "", ""); w.Code != 404 {
			t.Fatalf("access %d: %s", w.Code, w.Body.String())
		}
	}
	if calls.Load() != 0 {
		t.Fatal("unauthorized request reached renderer")
	}
	var metadata struct {
		PageCount int    `json:"page_count"`
		SHA256    string `json:"source_sha256"`
	}
	w := read(testUserID, testWorkspaceID, "", "")
	if w.Code != 200 {
		t.Fatalf("metadata %d: %s", w.Code, w.Body.String())
	}
	if err := json.Unmarshal(w.Body.Bytes(), &metadata); err != nil {
		t.Fatal(err)
	}
	if metadata.PageCount != 1 || len(metadata.SHA256) != 64 {
		t.Fatalf("metadata %+v", metadata)
	}
	w = read(testUserID, testWorkspaceID, "1", metadata.SHA256)
	if w.Code != 200 || w.Header().Get("Content-Type") != "image/png" || w.Header().Get("Cache-Control") != "no-store" || !bytes.Equal(w.Body.Bytes(), imageBytes.Bytes()) {
		t.Fatalf("page %d: %s", w.Code, w.Body.String())
	}
	if calls.Load() != 1 {
		t.Fatal("rendered again instead of using source cache")
	}
	for page, code := range map[string]int{"0": 400, "-1": 400, "x": 400, "2": 404} {
		if w := read(testUserID, testWorkspaceID, page, metadata.SHA256); w.Code != code {
			t.Fatalf("page %s: %d", page, w.Code)
		}
	}
	if w := read(testUserID, testWorkspaceID, "1", "old"); w.Code != 409 {
		t.Fatalf("hash mismatch %d", w.Code)
	}
	if _, err := store.Upload(ctx, "slide-preview-test.pptx", source("changed"), "application/octet-stream", "slides.pptx"); err != nil {
		t.Fatal(err)
	}
	if w := read(testUserID, testWorkspaceID, "1", metadata.SHA256); w.Code != 409 {
		t.Fatalf("stale source %d", w.Code)
	}
	var peer string
	if err := testPool.QueryRow(ctx, `INSERT INTO "user" (name,email) VALUES ('Preview peer','preview-peer@test.invalid') RETURNING id`).Scan(&peer); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		testPool.Exec(ctx, `DELETE FROM member WHERE user_id=$1`, peer)
		testPool.Exec(ctx, `DELETE FROM "user" WHERE id=$1`, peer)
	})
	if _, err := testPool.Exec(ctx, `INSERT INTO member (workspace_id,user_id,role) VALUES ($1,$2,'member')`, testWorkspaceID, peer); err != nil {
		t.Fatal(err)
	}
	if w := read(peer, testWorkspaceID, "", ""); w.Code != 200 {
		t.Fatalf("member %d", w.Code)
	}
	if _, err := testPool.Exec(ctx, `DELETE FROM member WHERE user_id=$1`, peer); err != nil {
		t.Fatal(err)
	}
	if w := read(peer, testWorkspaceID, "", ""); w.Code != 404 {
		t.Fatalf("revoked member read cache %d", w.Code)
	}
	if _, err := testPool.Exec(ctx, `UPDATE attachment SET issue_id=NULL WHERE id=$1`, att.ID); err != nil {
		t.Fatal(err)
	}
	if w := read(testUserID, testWorkspaceID, "", ""); w.Code != 404 {
		t.Fatalf("non-result file %d", w.Code)
	}
	if _, err := testPool.Exec(ctx, `UPDATE attachment SET issue_id=$2 WHERE id=$1`, att.ID, issueID); err != nil {
		t.Fatal(err)
	}
	testHandler.DocumentRenderer = documentpreview.New("")
	if w := read(testUserID, testWorkspaceID, "", ""); w.Code != 503 {
		t.Fatalf("disabled renderer %d", w.Code)
	}
	if _, err := testPool.Exec(ctx, `DELETE FROM attachment WHERE id=$1`, att.ID); err != nil {
		t.Fatal(err)
	}
	if w := read(testUserID, testWorkspaceID, "", ""); w.Code != 404 {
		t.Fatalf("deleted attachment %d", w.Code)
	}
}

// A chat-message attachment (agent replies in a chat session) has no issue
// chain; it must preview under the same workspace-membership boundary as the
// download and text preview endpoints.
func TestAttachmentSlides_ChatMessageAttachment(t *testing.T) {
	if testHandler == nil {
		t.Skip("database not available")
	}
	ctx := context.Background()
	agentID := createHandlerTestAgent(t, "SlidesChatAgent", []byte("[]"))
	sessionID := createHandlerTestChatSession(t, agentID)
	var messageID string
	if err := testPool.QueryRow(ctx, `INSERT INTO chat_message (chat_session_id, role, content) VALUES ($1, 'assistant', 'pptx reply') RETURNING id`, sessionID).Scan(&messageID); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { testPool.Exec(ctx, `DELETE FROM chat_message WHERE id=$1`, messageID) })
	t.Setenv("LOCAL_UPLOAD_DIR", t.TempDir())
	t.Setenv("LOCAL_UPLOAD_BASE_URL", "")
	store := storage.NewLocalStorageFromEnv()
	originalStorage, originalRenderer := testHandler.Storage, testHandler.DocumentRenderer
	testHandler.Storage = store
	t.Cleanup(func() { testHandler.Storage = originalStorage; testHandler.DocumentRenderer = originalRenderer })
	var imageBytes bytes.Buffer
	if err := png.Encode(&imageBytes, image.NewRGBA(image.Rect(0, 0, 16, 9))); err != nil {
		t.Fatal(err)
	}
	output := slideTestZip(t, map[string][]byte{"slides_1.png": imageBytes.Bytes()})
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/zip")
		_, _ = w.Write(output)
	}))
	defer server.Close()
	testHandler.DocumentRenderer = documentpreview.New(server.URL)
	source := slideTestZip(t, map[string][]byte{"ppt/presentation.xml": []byte("<presentation/>"), "ppt/slides/slide1.xml": []byte("chat")})
	url, err := store.Upload(ctx, "slide-preview-test.pptx", source, "application/octet-stream", "slides.pptx")
	if err != nil {
		t.Fatal(err)
	}
	att, err := testHandler.Queries.CreateAttachment(ctx, db.CreateAttachmentParams{ID: parseUUID(uuid.NewString()), WorkspaceID: parseUUID(testWorkspaceID), ChatSessionID: parseUUID(sessionID), UploaderType: "agent", UploaderID: parseUUID(agentID), Filename: "slides.pptx", Url: url, ContentType: "application/octet-stream", SizeBytes: 200})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { testPool.Exec(ctx, `DELETE FROM attachment WHERE id=$1`, att.ID) })
	if _, err := testPool.Exec(ctx, `UPDATE attachment SET chat_message_id=$2 WHERE id=$1`, att.ID, messageID); err != nil {
		t.Fatal(err)
	}
	id := uuidToString(att.ID)
	read := func(user, workspace, page, hash string) *httptest.ResponseRecorder {
		target := "/api/attachments/" + id + "/slides"
		if hash != "" {
			target += "?source_sha256=" + hash
		}
		r := newRequestAs(user, "GET", target, nil)
		r.Header.Set("X-Workspace-ID", workspace)
		params := chi.NewRouteContext()
		params.URLParams.Add("id", id)
		if page != "" {
			params.URLParams.Add("page", page)
		}
		r = r.WithContext(context.WithValue(r.Context(), chi.RouteCtxKey, params))
		w := httptest.NewRecorder()
		testHandler.AttachmentSlides(w, r)
		return w
	}
	if w := read("00000000-0000-4000-8000-000000000099", testWorkspaceID, "", ""); w.Code != 404 {
		t.Fatalf("outsider %d: %s", w.Code, w.Body.String())
	}
	var metadata struct {
		PageCount int    `json:"page_count"`
		SHA256    string `json:"source_sha256"`
	}
	w := read(testUserID, testWorkspaceID, "", "")
	if w.Code != 200 {
		t.Fatalf("metadata %d: %s", w.Code, w.Body.String())
	}
	if err := json.Unmarshal(w.Body.Bytes(), &metadata); err != nil {
		t.Fatal(err)
	}
	if metadata.PageCount != 1 || len(metadata.SHA256) != 64 {
		t.Fatalf("metadata %+v", metadata)
	}
	w = read(testUserID, testWorkspaceID, "1", metadata.SHA256)
	if w.Code != 200 || w.Header().Get("Content-Type") != "image/png" || !bytes.Equal(w.Body.Bytes(), imageBytes.Bytes()) {
		t.Fatalf("page %d: %s", w.Code, w.Body.String())
	}
}
