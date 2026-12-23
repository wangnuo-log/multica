package meetings_test

import (
	"fmt"
	"net/http/httptest"
	"os"
	"strings"
	"testing"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/multica-ai/multica/server/internal/handler"
	"github.com/multica-ai/multica/server/internal/meetings"
	"github.com/multica-ai/multica/server/internal/middleware"
	"github.com/multica-ai/multica/server/internal/testutil"
	db "github.com/multica-ai/multica/server/pkg/db/generated"
)

// The probe injects a synthetic post-auth identity, never a live credential.
func TestMeetingHTTP(t *testing.T) {
	if os.Getenv("MEETING_PROBE") != "synthetic" {
		t.Skip("requires meeting_full_probe.py")
	}
	pool, err := pgxpool.New(t.Context(), "postgres:///postgres?user=postgres&host=/var/run/postgresql&sslmode=disable")
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	r := chi.NewRouter()
	r.Use(middleware.RequireWorkspaceMember(db.New(pool)))
	meetings.Register(r.With(handler.RequireHumanActor), pool)
	id := func(n int) string { return fmt.Sprintf("00000000-0000-0000-0000-%012x", n) }
	call := func(user int, source, path, body string, want int) string {
		t.Helper()
		method := "GET"
		if body != "" {
			method = "PATCH"
		}
		if path == "/api/meetings/schedule" {
			method = "POST"
		}
		req := httptest.NewRequest(method, path, strings.NewReader(body))
		req.Header.Set("X-Workspace-ID", id(1))
		if user != 0 {
			req.Header.Set("X-User-ID", id(user))
		}
		req.Header.Set("X-Actor-Source", source)
		res := testutil.Call(t, r.ServeHTTP, req).Want(want)
		if want == 200 && !strings.Contains(res.Header().Get("Cache-Control"), "no-store") {
			t.Fatal("cacheable meeting")
		}
		return res.Body.String()
	}
	const day = "/api/meetings?day=2024-02-29"
	patch := "/api/meetings/" + id(11) + "/minutes"
	const edit = `{"revision":4,"minutes":"Updated via Go"}`
	call(0, "", day, "", 401)
	call(6, "", day, "", 404)
	call(3, "task_token", day, "", 403)
	call(3, "cloud_pat", patch, edit, 403)
	call(3, "", "/api/meetings?day=2025-02-29", "", 400)
	got := call(4, "", day+"&user_id="+id(3), "", 200)
	if !strings.Contains(got, id(11)) || !strings.Contains(got, id(8)) {
		t.Fatal("missing team meeting or public link")
	}
	for _, s := range []string{id(9), id(10), id(12), "Restricted", "revision", "extension"} {
		if strings.Contains(got, s) {
			t.Fatalf("leaked %s", s)
		}
	}
	if strings.TrimSpace(call(5, "", day, "", 200)) != "[]" {
		t.Fatal("admin visibility bypass")
	}
	call(4, "", patch, edit, 409)
	call(3, "", patch, `{"revision":4,"minutes":"x","task_ids":[]}`, 400)
	call(3, "", patch, edit+"{}", 400)
	call(3, "", patch, `{"revision":4}`, 400)
	if !strings.Contains(call(3, "", patch, edit, 200), `"revision":5`) {
		t.Fatal("revision not advanced")
	}
	call(3, "", patch, edit, 409)
	if !strings.Contains(call(4, "", day, "", 200), "Updated via Go") {
		t.Fatal("missing updated minutes")
	}
	const schedule = "/api/meetings/schedule"
	project := fmt.Sprintf(`{"id":"%s","title":"Project","kind":"project","project_id":"%s","day":"2024-02-29","start":"14:00"}`, id(22), id(7))
	call(5, "", schedule, project, 409)
	call(3, "", schedule, project, 200)
	req := httptest.NewRequest("GET", day, nil)
	req.Header.Set("X-Workspace-ID", id(1))
	req.Header.Set("X-User-ID", id(3))
	req.Header.Set("X-Calendar-Member", id(4))
	testutil.Call(t, r.ServeHTTP, req).Want(403)
	create := fmt.Sprintf(`{"id":"%s","title":"New team","kind":"team","day":"2024-02-29","start":"12:00","end":"13:00","participants":["%s"]}`, id(20), id(4))
	call(3, "", schedule, strings.Replace(create, id(4), id(6), 1), 409)
	call(3, "", schedule, create, 200)
	call(3, "", schedule, create, 409)
	editTeam := fmt.Sprintf(`{"id":"%s","title":"Changed","kind":"team","day":"2024-02-29","start":"13:00","revision":"1"}`, id(20))
	call(4, "", schedule, editTeam, 409)
	call(3, "", schedule, editTeam, 200)
	call(3, "", schedule, editTeam, 409)
	if !strings.Contains(call(4, "", day, "", 200), "Changed") {
		t.Fatal("invite lost")
	}
	update := "/api/meetings/" + id(20) + "/minutes"
	link := func(rev int, task string) string {
		return fmt.Sprintf(`{"revision":%d,"minutes":"links","tasks":"%s"}`, rev, task)
	}
	call(4, "", update, link(2, id(8)), 409)
	call(3, "", update, link(2, id(21)), 409)
	call(3, "", update, link(2, "/issues/"+id(9)), 200)
	call(3, "", update, link(2, id(8)), 409)
	if _, err := pool.Exec(t.Context(), "DELETE FROM project_member WHERE user_id=$1 AND project_id=$2", id(3), id(7)); err != nil {
		t.Fatal(err)
	}
	defer func() {
		if _, err := pool.Exec(t.Context(), "INSERT INTO project_member(workspace_id,project_id,user_id) VALUES($1,$2,$3)", id(1), id(7), id(3)); err != nil {
			t.Fatal(err)
		}
	}()
	call(3, "", update, link(3, ""), 409)
	call(3, "", update, `{"revision":3,"minutes":"keep hidden"}`, 200)
	call(3, "", schedule, strings.Replace(editTeam, `"1"`, `"4"`, 1), 200)
	var kept bool
	if err := pool.QueryRow(t.Context(), "SELECT issue_ids=ARRAY[$1::uuid] AND revision=5 AND content->>'minutes'='keep hidden' FROM pi_meeting WHERE workspace_id=$2 AND id=$3", id(9), id(1), id(20)).Scan(&kept); err != nil || !kept {
		t.Fatalf("hidden link lost: %v", err)
	}
}
