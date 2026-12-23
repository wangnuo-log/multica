package handler

import (
	"context"
	"strings"

	"github.com/multica-ai/multica/server/internal/util"
	db "github.com/multica-ai/multica/server/pkg/db/generated"
)

// The PI client appends its persisted report UUID to a top-level member
// comment. Ordinary comments, replies and other authors keep their semantics.
func studentReportMarker(p db.CreateCommentParams) string {
	const prefix = "\n\n汇报编号 "
	if p.AuthorType != "member" || p.Type != "comment" || p.ParentID.Valid {
		return ""
	}
	i := strings.LastIndex(p.Content, prefix)
	if i <= 0 {
		return ""
	}
	id := p.Content[i+len(prefix):]
	if len(id) != 36 {
		return ""
	}
	if _, err := util.ParseUUID(id); err != nil {
		return ""
	}
	return prefix + strings.ToLower(id)
}

func (h *Handler) createStudentReport(ctx context.Context, p db.CreateCommentParams, marker string) (db.CreateCommentRow, bool, error) {
	var zero db.CreateCommentRow
	tx, err := h.beginWakeupWrite(ctx)
	if err != nil {
		return zero, false, err
	}
	defer tx.Rollback(ctx)
	q := h.Queries.WithTx(tx)
	// Serialize on the same issue row CreateComment updates. The separate
	// READ COMMITTED query after the lock sees a concurrent winner's insert.
	_, err = q.LockIssueForAttachmentWrite(ctx, db.LockIssueForAttachmentWriteParams{
		ID: p.IssueID, WorkspaceID: p.WorkspaceID,
	})
	if err != nil {
		return zero, false, err
	}
	var exists bool
	err = tx.QueryRow(ctx, `SELECT EXISTS (
		SELECT 1 FROM comment WHERE workspace_id=$1 AND issue_id=$2
		AND author_type='member' AND author_id=$3 AND type='comment' AND parent_id IS NULL
		AND lower(right(content, char_length($4::text))) = $4
	)`, p.WorkspaceID, p.IssueID, p.AuthorID, marker).Scan(&exists)
	if err != nil || exists {
		return zero, exists, err
	}
	row, err := q.CreateComment(ctx, p)
	if err != nil {
		return zero, false, err
	}
	return row, false, tx.Commit(ctx)
}
