package handler

import (
	"encoding/json"
	"net/http"
	"reflect"
	"strings"

	"github.com/multica-ai/multica/server/internal/projectaccess"
	db "github.com/multica-ai/multica/server/pkg/db/generated"
)

const financeMarker = "```pi-finance-v1\n"

// The dashboard stores the voucher reference and fallback amounts in the
// description. Only the business text may change in a member's revision.
func financeContentOnly(before, after string) bool {
	parse := func(text string) (string, map[string]any, bool) {
		prefix, body, ok := strings.Cut(text, financeMarker)
		raw, suffix, closed := strings.Cut(body, "\n```")
		if !ok || !closed || suffix != "" || strings.Contains(raw, "\n") {
			return "", nil, false
		}
		var record map[string]any
		if json.Unmarshal([]byte(raw), &record) != nil {
			return "", nil, false
		}
		row, ok := record["row"].(map[string]any)
		if !ok {
			return "", nil, false
		}
		content, ok := row["报销内容"].(string)
		if !ok || strings.TrimSpace(content) == "" || len([]rune(content)) > 200 {
			return "", nil, false
		}
		delete(row, "报销内容")
		return prefix, record, true
	}
	a, old, ok := parse(before)
	b, next, valid := parse(after)
	return ok && valid && a == b && reflect.DeepEqual(old, next)
}

func (h *Handler) financeWriteAllowed(r *http.Request, issue db.Issue, description *string, protected bool) bool {
	before := issue.Description.String
	if !strings.Contains(before, financeMarker) {
		return true
	}
	if !protected && (description == nil || *description == before || financeContentOnly(before, *description)) {
		return true
	}
	member, err := h.getWorkspaceMember(r.Context(), requestUserID(r), uuidToString(issue.WorkspaceID))
	return err == nil && projectaccess.IsManagerRole(member.Role)
}

func financeStepAllowed(from, to string) bool {
	switch from {
	case "待开票":
		return to == "已开票" || to == "无法开票"
	case "已开票":
		return to == "提交报销"
	case "提交报销":
		return to == "已报销"
	}
	return false
}

func (h *Handler) financeStatusAllowed(r *http.Request, issue db.Issue, target string) bool {
	if target == "" || target == issue.Status || !strings.Contains(issue.Description.String, financeMarker) {
		return true
	}
	member, err := h.getWorkspaceMember(r.Context(), requestUserID(r), uuidToString(issue.WorkspaceID))
	if err != nil {
		return false
	}
	if projectaccess.IsManagerRole(member.Role) {
		return true
	}
	name := func(key string) string {
		entry, err := h.Queries.GetIssueStatusEntryByKey(r.Context(), db.GetIssueStatusEntryByKeyParams{
			WorkspaceID: issue.WorkspaceID, Key: key,
		})
		if err != nil {
			return ""
		}
		return entry.Name
	}
	return member.Role == "member" && financeStepAllowed(name(issue.Status), name(target))
}
