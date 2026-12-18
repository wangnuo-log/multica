package handler

import (
	"testing"

	"github.com/google/uuid"
	"github.com/multica-ai/multica/server/internal/testutil"
)

func TestFinanceContentOnly(t *testing.T) {
	wrap := func(row string) string {
		return financeMarker + "{\"row\":" + row + "}\n```"
	}
	old := wrap(`{"报销内容":"old","票面金额":15}`)
	if !financeContentOnly(old, wrap(`{"报销内容":"new","票面金额":15}`)) {
		t.Fatal("content update rejected")
	}
	for _, next := range []string{"", old + old, "changed" + old, wrap(`{"报销内容":"new","票面金额":16}`), wrap(`{"报销内容":"new"}`)} {
		if financeContentOnly(old, next) {
			t.Fatal("accepted protected change", next)
		}
	}
}

func TestFinanceWriteAccess(t *testing.T) {
	user := dbfx.User(t, "Finance member", uuid.NewString()+"@example.test")
	dbfx.Member(t, testWorkspaceID, user, "member")
	id := dbfx.Issue(t, "Finance record")
	path := "/api/issues/" + id
	property := createTestProperty(t, map[string]any{"name": uuid.NewString()[:8], "type": "number"})
	description := financeMarker + "{\"row\":{\"报销内容\":\"old\",\"票面金额\":15}}\n```"
	update := func(actor, body string, status int) {
		req := newRequestAs(actor, "PUT", path, map[string]any{"description": body})
		testutil.Call(t, testHandler.UpdateIssue, withURLParam(req, "id", id)).Want(status)
	}
	update(testUserID, description, 200)
	update(user, financeMarker+"{\"row\":{\"报销内容\":\"new\",\"票面金额\":15}}\n```", 200)
	update(user, "removed", 403)
	req := newRequestAs(user, "PUT", path, map[string]any{"value": 50})
	testutil.Call(t, testHandler.SetIssueProperty, withIssuePropertyParams(req, id, property.ID)).Want(403)
	req = newRequestAs(user, "DELETE", path, nil)
	testutil.Call(t, testHandler.DeleteIssueProperty, withIssuePropertyParams(req, id, property.ID)).Want(403)
	for actor, want := range map[string]int{testUserID: 1, user: 0} {
		req = newRequestAs(actor, "POST", "/api/issues/batch-update", map[string]any{
			"issue_ids":  []string{id},
			"properties": map[string]any{"set": map[string]any{property.ID: 50}},
		})
		var response struct{ Updated int }
		testutil.Call(t, testHandler.BatchUpdateIssues, req).Want(200).JSON(&response)
		if response.Updated != want {
			t.Fatalf("batch updated %d, want %d", response.Updated, want)
		}
	}
}

func TestFinanceStepAllowed(t *testing.T) {
	states := []string{"待开票", "已开票", "提交报销", "已报销", "无法开票", "other"}
	for i, from := range states {
		for j, to := range states {
			want := (i < 3 && j == i+1) || (i == 0 && j == 4)
			if financeStepAllowed(from, to) != want {
				t.Fatalf("%s to %s: want %v", from, to, want)
			}
		}
	}
}
