package meetings

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"path"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

type schedule struct {
	ID, Title, Day, Start, End, Location, Kind, Revision string
	Project                                              string `json:"project_id"`
	Participants                                         []string
}

func validID(s string) bool {
	u, e := uuid.Parse(s)
	return e == nil && u != uuid.Nil && u.String() == s
}
func (b schedule) valid(user string) bool {
	d, e := time.Parse(time.DateOnly, b.Day)
	_, s := time.Parse("15:04", b.Start)
	_, f := time.Parse("15:04", b.End)
	if !validID(b.ID) || e != nil || d.Year() == 0 || s != nil || len(b.Start) != 5 ||
		(b.End != "" && (f != nil || len(b.End) != 5 || b.End <= b.Start)) ||
		b.Title == "" || utf8.RuneCountInString(b.Title) > 160 || utf8.RuneCountInString(b.Location) > 160 ||
		strings.ContainsRune(b.Title+b.Location, 0) || len(b.Participants) > 100 {
		return false
	}
	seen := map[string]bool{}
	for _, id := range b.Participants {
		if !validID(id) || id == user || seen[id] {
			return false
		}
		seen[id] = true
	}
	switch b.Kind {
	case "personal":
		return b.Project == "" && len(seen) == 0
	case "team":
		return b.Project == "" && ((b.Revision == "" && len(seen) > 0) || (b.Revision != "" && len(seen) == 0))
	case "project":
		return validID(b.Project) && len(seen) == 0
	}
	return false
}

// Keep audience, links and extension fields immutable on schedule edits.
const writeSchedule = `
INSERT INTO pi_meeting (workspace_id,organizer_id,id,title,meeting_day,starts_at,ends_at,location,kind,project_id,participant_ids,url,issue_ids,content,revision)
SELECT $1,$2,$3,$4,$5::text::date,$6::text::time,nullif($7,'')::time,$8,$9,nullif($10,'')::uuid,$11::text[]::uuid[],'','{}','{}',1
WHERE EXISTS (SELECT FROM member WHERE workspace_id=$1 AND user_id=$2 AND role IN ('owner','admin','member'))
AND NOT EXISTS (SELECT FROM unnest($11::text[]::uuid[]) a WHERE NOT EXISTS
 (SELECT FROM member WHERE workspace_id=$1 AND user_id=a AND role IN ('owner','admin','member')))
AND ($9<>'project' OR EXISTS (SELECT FROM project p WHERE p.id=nullif($10,'')::uuid
 AND p.archived_at IS NULL AND pi_project_visible($1,$2,p.id)))
ON CONFLICT DO NOTHING RETURNING revision`
const editSchedule = `
UPDATE pi_meeting m SET title=$4,meeting_day=$5::text::date,starts_at=$6::text::time,
ends_at=nullif($7,'')::time,location=$8,revision=revision+1
WHERE workspace_id=$1 AND organizer_id=$2 AND id=$3 AND kind=$9
AND project_id IS NOT DISTINCT FROM nullif($10,'')::uuid AND revision=$11
AND pi_meeting_visible(m,$2) RETURNING revision`

func (h api) schedule(w http.ResponseWriter, r *http.Request) {
	ws, user, ok := scope(w, r)
	if !ok {
		return
	}
	var b schedule
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 32768))
	dec.DisallowUnknownFields()
	if dec.Decode(&b) != nil || dec.Decode(new(any)) != io.EOF {
		http.Error(w, "invalid schedule", 400)
		return
	}
	b.Title = strings.TrimSpace(b.Title)
	if !b.valid(user) {
		http.Error(w, "invalid schedule", 400)
		return
	}
	args := []any{ws, user, b.ID, b.Title, b.Day, b.Start, b.End, b.Location, b.Kind, b.Project}
	query := writeSchedule
	if b.Revision == "" {
		args = append(args, append([]string{}, b.Participants...))
	} else {
		rev, err := strconv.ParseInt(b.Revision, 10, 64)
		if err != nil || rev < 1 {
			http.Error(w, "invalid revision", 400)
			return
		}
		query = editSchedule
		args = append(args, rev)
	}
	var revision int64
	err := h.pool.QueryRow(r.Context(), query, args...).Scan(&revision)
	if errors.Is(err, pgx.ErrNoRows) {
		http.Error(w, "meeting unavailable or changed", 409)
		return
	}
	if err != nil {
		http.Error(w, "calendar unavailable", 503)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]any{"id": b.ID, "revision": revision})
}

func taskIDs(text *string) ([]string, bool) {
	if text == nil {
		return nil, true
	}
	if utf8.RuneCountInString(*text) > 3000 {
		return nil, false
	}
	ids := []string{}
	seen := map[string]bool{}
	for _, v := range strings.FieldsFunc(*text, func(c rune) bool { return unicode.IsSpace(c) || c == ',' || c == '，' }) {
		if strings.Contains(v, "/issues/") {
			u, err := url.Parse(v)
			if err != nil {
				return nil, false
			}
			v = path.Base(u.Path)
		}
		if !validID(v) {
			return nil, false
		}
		if !seen[v] {
			ids = append(ids, v)
			seen[v] = true
		}
	}
	return ids, len(ids) <= 10
}
