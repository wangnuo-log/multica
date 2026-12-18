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
