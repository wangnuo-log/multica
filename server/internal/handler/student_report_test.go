package handler

import (
	"strings"
	"testing"

	db "github.com/multica-ai/multica/server/pkg/db/generated"
)

func TestStudentReportMarker(t *testing.T) {
	const suffix = "\n\n汇报编号 2D10EC81-46C2-4924-873F-6DCDE22515B1"
	p := db.CreateCommentParams{AuthorType: "member", Type: "comment", Content: "Summary" + suffix}
	if got := studentReportMarker(p); got != strings.ToLower(suffix) {
		t.Fatalf("unexpected marker %q", got)
	}
	for _, mutate := range []func(*db.CreateCommentParams){
		func(q *db.CreateCommentParams) { q.ParentID.Valid = true },
		func(q *db.CreateCommentParams) { q.AuthorType = "agent" },
		func(q *db.CreateCommentParams) { q.Type = "system" },
		func(q *db.CreateCommentParams) { q.Content = "Summary" },
		func(q *db.CreateCommentParams) { q.Content += " more" },
		func(q *db.CreateCommentParams) { q.Content = "Summary\n\n汇报编号 " + strings.Repeat("x", 36) },
	} {
		q := p
		mutate(&q)
		if studentReportMarker(q) != "" {
			t.Fatal("unexpected report marker")
		}
	}
}
