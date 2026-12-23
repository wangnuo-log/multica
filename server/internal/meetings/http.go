package meetings

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/go-chi/chi/v5"
	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/multica-ai/multica/server/internal/middleware"
)

// Register requires authenticated human and workspace membership middleware.
func Register(r chi.Router, pool *pgxpool.Pool) {
	h := api{pool}
	r.Get("/api/meetings", h.day)
	r.Post("/api/meetings/schedule", h.schedule)
	r.Patch("/api/meetings/{id}/minutes", h.minutes)
}

type api struct{ pool *pgxpool.Pool }

func scope(w http.ResponseWriter, r *http.Request) (string, string, bool) {
	w.Header().Set("Cache-Control", "private, no-store")
	m, ok := middleware.MemberFromContext(r.Context())
	if !ok || !m.WorkspaceID.Valid || !m.UserID.Valid {
		http.Error(w, "missing membership", http.StatusForbidden)
		return "", "", false
	}
	if expected := r.Header.Get("X-Calendar-Member"); expected != "" && expected != m.UserID.String() {
		http.Error(w, "calendar account changed", 403)
		return "", "", false
	}
	return m.WorkspaceID.String(), m.UserID.String(), true
}

func (h api) day(w http.ResponseWriter, r *http.Request) {
	ws, user, ok := scope(w, r)
	if !ok {
		return
	}
	d, err := time.Parse(time.DateOnly, r.URL.Query().Get("day"))
	if err != nil || d.Year() == 0 {
		http.Error(w, "invalid day", 400)
		return
	}
	rows, err := h.pool.Query(r.Context(), "SELECT * FROM pi_meeting_day($1,$2,$3)", ws, user, d)
	if err != nil {
		http.Error(w, "calendar unavailable", 503)
		return
	}
	defer rows.Close()
	items := []json.RawMessage{}
	for rows.Next() {
		var item json.RawMessage
		if rows.Scan(&item) != nil {
			http.Error(w, "calendar unavailable", 503)
			return
		}
		items = append(items, item)
	}
	if rows.Err() != nil {
		http.Error(w, "calendar unavailable", 503)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(items)
}

func (h api) minutes(w http.ResponseWriter, r *http.Request) {
	ws, user, ok := scope(w, r)
	if !ok {
		return
	}
	id, err := uuid.Parse(chi.URLParam(r, "id"))
	var body struct {
		Revision int64   `json:"revision"`
		Tasks    *string `json:"tasks"`
		Minutes  *string `json:"minutes"`
	}
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 32768))
	dec.DisallowUnknownFields()
	if err != nil || dec.Decode(&body) != nil || dec.Decode(new(any)) != io.EOF ||
		body.Revision < 1 || body.Minutes == nil || strings.ContainsRune(*body.Minutes, 0) || utf8.RuneCountInString(*body.Minutes) > 2400 {
		http.Error(w, "invalid minutes update", 400)
		return
	}
	ids, valid := taskIDs(body.Tasks)
	if !valid {
		http.Error(w, "invalid tasks", 400)
		return
	}
	var next int64
	err = h.pool.QueryRow(r.Context(), "SELECT pi_meeting_minutes($1,$2,$3,$4,$5,$6::text[]::uuid[])", ws, user, id.String(), body.Revision, *body.Minutes, ids).Scan(&next)
	if err != nil {
		var pg *pgconn.PgError
		if errors.As(err, &pg) && pg.Code == "P0001" {
			http.Error(w, "meeting unavailable or changed", http.StatusConflict)
		} else {
			http.Error(w, "calendar unavailable", 503)
		}
		return
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]int64{"revision": next})
}
