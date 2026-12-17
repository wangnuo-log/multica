package handler

import (
	"context"
	"encoding/json"
	"errors"
	"mime"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5"
	"github.com/multica-ai/multica/server/internal/auth"
	db "github.com/multica-ai/multica/server/pkg/db/generated"
)

var passwordAttempts auth.PasswordLimiter
var passwordWorkers = make(chan struct{}, 4)

// BootstrapPassword enrolls only the operator-designated existing account.
// An authenticated personal token is required; this never resets a password.
func (h *Handler) BootstrapPassword(w http.ResponseWriter, r *http.Request) {
	if !auth.PasswordMode() {
		writeError(w, http.StatusNotFound, "password login is disabled")
		return
	}
	if isMachineCredentialActor(r) || !strings.HasPrefix(r.Header.Get("Authorization"), "Bearer mul_") {
		writeError(w, http.StatusForbidden, "an existing personal access token is required")
		return
	}
	id, ok := requireUserID(w, r)
	if !ok {
		return
	}
	user, err := h.Queries.GetUser(r.Context(), parseUUID(id))
	allowed, emailErr := auth.NormalizePasswordEmail(os.Getenv("MULTICA_PASSWORD_BOOTSTRAP_EMAIL"))
	if err != nil || emailErr != nil || !strings.EqualFold(user.Email, allowed) {
		writeError(w, http.StatusForbidden, "this account is not designated for password enrollment")
		return
	}
	var req struct {
		Password string `json:"password"`
	}
	if !passwordBody(w, r, &req) {
		return
	}
	defer func() { <-passwordWorkers }()
	hash, err := auth.HashPassword(req.Password)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	tag, err := h.DB.Exec(r.Context(), `INSERT INTO password_credential(user_id,password_hash,is_instance_admin) VALUES($1,$2,true) ON CONFLICT(user_id) DO NOTHING`, user.ID, hash)
	if err != nil {
		writeError(w, http.StatusServiceUnavailable, "account service unavailable")
		return
	}
	if tag.RowsAffected() != 1 {
		writeError(w, http.StatusConflict, "password already exists; use change password")
		return
	}
	writeJSON(w, http.StatusCreated, map[string]bool{"initialized": true})
}

func (h *Handler) rejectLegacyPasswordLogin(w http.ResponseWriter) bool {
	if !auth.PasswordMode() {
		return false
	}
	writeError(w, http.StatusForbidden, "this instance requires email and password login")
	return true
}

func passwordBody(w http.ResponseWriter, r *http.Request, value any) bool {
	w.Header().Set("Cache-Control", "no-store")
	mediaType, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if err != nil || mediaType != "application/json" {
		writeError(w, 415, "application/json required")
		return false
	}
	r.Body = http.MaxBytesReader(w, r.Body, 4096)
	decoder := json.NewDecoder(r.Body)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(value); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return false
	}
	select {
	case passwordWorkers <- struct{}{}:
		return true
	default:
		w.Header().Set("Retry-After", "2")
		writeError(w, http.StatusTooManyRequests, "please try again shortly")
		return false
	}
}

func (h *Handler) PasswordLogin(w http.ResponseWriter, r *http.Request) {
	if !auth.PasswordMode() {
		writeError(w, http.StatusNotFound, "password login is disabled")
		return
	}
	var req struct {
		Email    string `json:"email"`
		Password string `json:"password"`
	}
	if !passwordBody(w, r, &req) {
		return
	}
	defer func() { <-passwordWorkers }()
	email, err := auth.NormalizePasswordEmail(req.Email)
	if err != nil || req.Password == "" || len(req.Password) > 256 {
		writeError(w, 400, "email and password are required")
		return
	}
	ip := h.clientIPForRateLimit(r)
	now := time.Now()
	ipAllowed := passwordAttempts.Allow("ip:"+ip, 60, now)
	emailAllowed := passwordAttempts.Allow("email:"+email, 10, now)
	if !ipAllowed || !emailAllowed {
		w.Header().Set("Retry-After", "900")
		writeError(w, 429, "too many login attempts; try again in 15 minutes")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
	defer cancel()
	var id string
	err = h.DB.QueryRow(ctx, `SELECT id::text FROM "user" WHERE lower(email)=$1`, email).Scan(&id)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		writeError(w, 503, "login temporarily unavailable")
		return
	}
	var credential auth.PasswordCredential
	if err == nil {
		credential, err = auth.PasswordCredentialForUser(ctx, h.DB, id)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			writeError(w, 503, "login temporarily unavailable")
			return
		}
	}
	valid := auth.CheckPassword(credential.Hash, req.Password)
	if !valid || auth.IsTemporarilyDisabledUser(id, email) {
		writeError(w, 401, "invalid email or password")
		return
	}
	user, err := h.Queries.GetUser(ctx, parseUUID(id))
	if err != nil {
		writeError(w, 503, "login temporarily unavailable")
		return
	}
	// The version read with the checked hash prevents a concurrent reset from
	// granting a fresh session to a password that has just been replaced.
	token, err := h.issuePasswordJWT(user, credential.Version)
	if err != nil {
		writeError(w, 500, "failed to create session")
		return
	}
	if err := auth.SetAuthCookies(w, token); err != nil {
		writeError(w, 500, "failed to create session")
		return
	}
	if h.CFSigner != nil {
		for _, c := range h.CFSigner.SignedCookies(time.Now().Add(auth.AuthTokenTTL())) {
			http.SetCookie(w, c)
		}
	}
	writeJSON(w, 200, LoginResponse{Token: token, User: h.userToResponse(user)})
}

func (h *Handler) passwordSession(w http.ResponseWriter, r *http.Request, admin bool) (string, bool) {
	if !auth.PasswordMode() {
		writeError(w, 404, "password login is disabled")
		return "", false
	}
	id, ok := requireUserID(w, r)
	if !ok {
		return "", false
	}
	if r.Header.Get("X-Password-Session") != "true" {
		writeError(w, 403, "sign in with your password to manage accounts")
		return "", false
	}
	c, err := auth.PasswordCredentialForUser(r.Context(), h.DB, id)
	if err != nil {
		writeError(w, 503, "account service unavailable")
		return "", false
	}
	version, parseErr := strconv.ParseInt(r.Header.Get("X-Password-Version"), 10, 64)
	if parseErr != nil || version != c.Version {
		writeError(w, 401, "session expired; sign in again")
		return "", false
	}
	if admin && !c.IsAdmin {
		writeError(w, 403, "instance administrator required")
		return "", false
	}
	return id, true
}

func (h *Handler) PasswordStatus(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	if !auth.PasswordMode() {
		writeJSON(w, 200, map[string]bool{"enabled": false, "is_admin": false})
		return
	}
	id, ok := h.passwordSession(w, r, false)
	if !ok {
		return
	}
	c, err := auth.PasswordCredentialForUser(r.Context(), h.DB, id)
	if err != nil {
		writeError(w, 503, "account service unavailable")
		return
	}
	writeJSON(w, 200, map[string]bool{"enabled": true, "is_admin": c.IsAdmin})
}

func (h *Handler) ChangePassword(w http.ResponseWriter, r *http.Request) {
	id, ok := h.passwordSession(w, r, false)
	if !ok {
		return
	}
	var req struct {
		Current string `json:"current_password"`
		New     string `json:"new_password"`
		Confirm string `json:"confirm_password"`
	}
	if !passwordBody(w, r, &req) {
		return
	}
	defer func() { <-passwordWorkers }()
	if req.New != req.Confirm {
		writeError(w, 400, "password confirmation does not match")
		return
	}
	if err := auth.ValidatePassword(req.New); err != nil {
		writeError(w, 400, err.Error())
		return
	}
	if !passwordAttempts.Allow("change:"+id, 10, time.Now()) {
		writeError(w, 429, "too many attempts; try again in 15 minutes")
		return
	}
	c, err := auth.PasswordCredentialForUser(r.Context(), h.DB, id)
	if err != nil {
		writeError(w, 503, "account service unavailable")
		return
	}
	if !auth.CheckPassword(c.Hash, req.Current) {
		writeError(w, 400, "current password is incorrect")
		return
	}
	if req.Current == req.New {
		writeError(w, 400, "choose a different new password")
		return
	}
	hash, err := auth.HashPassword(req.New)
	if err != nil {
		writeError(w, 500, "failed to save password")
		return
	}
	tag, err := h.DB.Exec(r.Context(), `UPDATE password_credential SET password_hash=$2, session_version=session_version+1,updated_at=now() WHERE user_id=$1::uuid AND session_version=$3`, id, hash, c.Version)
	if err != nil {
		writeError(w, 500, "failed to save password")
		return
	}
	if tag.RowsAffected() != 1 {
		writeError(w, 409, "account changed; sign in again")
		return
	}
	auth.ClearAuthCookies(w)
	w.WriteHeader(http.StatusNoContent)
}

func (h *Handler) CreatePasswordAccount(w http.ResponseWriter, r *http.Request) {
	if _, ok := h.passwordSession(w, r, true); !ok {
		return
	}
	var req struct {
		Email    string `json:"email"`
		Name     string `json:"name"`
		Password string `json:"password"`
	}
	if !passwordBody(w, r, &req) {
		return
	}
	defer func() { <-passwordWorkers }()
	email, err := auth.NormalizePasswordEmail(req.Email)
	if err != nil {
		writeError(w, 400, err.Error())
		return
	}
	name := strings.TrimSpace(req.Name)
	if name == "" || len(name) > 200 {
		writeError(w, 400, "display name must contain 1 to 200 bytes")
		return
	}
	hash, err := auth.HashPassword(req.Password)
	if err != nil {
		writeError(w, 400, err.Error())
		return
	}
	tx, err := h.TxStarter.Begin(r.Context())
	if err != nil {
		writeError(w, 503, "account service unavailable")
		return
	}
	defer tx.Rollback(r.Context())
	// Serialize normalized-email creation without changing the host user schema.
	if _, err = tx.Exec(r.Context(), `SELECT pg_advisory_xact_lock(109350)`); err != nil {
		writeError(w, 503, "account service unavailable")
		return
	}
	var exists bool
	if err = tx.QueryRow(r.Context(), `SELECT EXISTS(SELECT 1 FROM "user" WHERE lower(email)=$1)`, email).Scan(&exists); err != nil {
		writeError(w, 503, "account service unavailable")
		return
	}
	if exists {
		writeError(w, 409, "email already exists")
		return
	}
	user, err := h.Queries.WithTx(tx).CreateUser(r.Context(), db.CreateUserParams{Name: name, Email: email})
	if err == nil {
		_, err = tx.Exec(r.Context(), `INSERT INTO password_credential(user_id,password_hash) VALUES($1,$2)`, user.ID, hash)
	}
	if err != nil {
		writeError(w, 500, "failed to create account")
		return
	}
	if err = tx.Commit(r.Context()); err != nil {
		writeError(w, 500, "failed to create account")
		return
	}
	writeJSON(w, 201, h.userToResponse(user))
}

func (h *Handler) ResetPasswordAccount(w http.ResponseWriter, r *http.Request) {
	actor, ok := h.passwordSession(w, r, true)
	if !ok {
		return
	}
	target, ok := parseUUIDOrBadRequest(w, chi.URLParam(r, "userID"), "user_id")
	if !ok {
		return
	}
	if uuidToString(target) == actor {
		writeError(w, 400, "use change password for your own account, or the local recovery tool")
		return
	}
	var req struct {
		Password string `json:"password"`
	}
	if !passwordBody(w, r, &req) {
		return
	}
	defer func() { <-passwordWorkers }()
	hash, err := auth.HashPassword(req.Password)
	if err != nil {
		writeError(w, 400, err.Error())
		return
	}
	tag, err := h.DB.Exec(r.Context(), `UPDATE password_credential SET password_hash=$2,session_version=session_version+1,updated_at=now() WHERE user_id=$1`, target, hash)
	if err != nil {
		writeError(w, 500, "failed to reset password")
		return
	}
	if tag.RowsAffected() != 1 {
		writeError(w, 404, "password account not found")
		return
	}
	w.WriteHeader(204)
}

func (h *Handler) ListPasswordAccounts(w http.ResponseWriter, r *http.Request) {
	if _, ok := h.passwordSession(w, r, true); !ok {
		return
	}
	rows, err := h.DB.Query(r.Context(), `SELECT u.id::text,u.email,u.name,c.is_instance_admin FROM "user" u JOIN password_credential c ON c.user_id=u.id ORDER BY u.email LIMIT 1000`)
	if err != nil {
		writeError(w, 503, "account service unavailable")
		return
	}
	defer rows.Close()
	type account struct {
		ID      string `json:"id"`
		Email   string `json:"email"`
		Name    string `json:"name"`
		IsAdmin bool   `json:"is_admin"`
	}
	accounts := []account{}
	for rows.Next() {
		var a account
		if err := rows.Scan(&a.ID, &a.Email, &a.Name, &a.IsAdmin); err != nil {
			writeError(w, 503, "account service unavailable")
			return
		}
		accounts = append(accounts, a)
	}
	if rows.Err() != nil {
		writeError(w, 503, "account service unavailable")
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, 200, accounts)
}
