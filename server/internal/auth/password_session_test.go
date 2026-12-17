package auth

import (
	"context"
	"errors"
	"testing"

	"github.com/golang-jwt/jwt/v5"
	"github.com/jackc/pgx/v5"
	db "github.com/multica-ai/multica/server/pkg/db/generated"
)

type passwordSessionDB struct {
	db.DBTX
	version int64
	err     error
}

func (d passwordSessionDB) QueryRow(context.Context, string, ...interface{}) pgx.Row {
	return passwordSessionRow{version: d.version, err: d.err}
}

type passwordSessionRow struct {
	pgx.Row
	version int64
	err     error
}

func (r passwordSessionRow) Scan(dest ...interface{}) error {
	if r.err != nil {
		return r.err
	}
	*dest[0].(*string) = "not-used-for-session-validation"
	*dest[1].(*int64) = r.version
	*dest[2].(*bool) = false
	return nil
}

func TestPasswordSessionVersion(t *testing.T) {
	t.Setenv("MULTICA_PASSWORD_LOGIN", "true")
	const id = "11111111-1111-1111-1111-111111111111"
	ctx := context.Background()
	store := passwordSessionDB{version: 2}
	for _, claims := range []jwt.MapClaims{{}, {"pwd_v": float64(1)}, {"pwd_v": "2"}, {"pwd_v": 2.5}} {
		if _, err := ValidatePasswordSession(ctx, store, id, claims); !errors.Is(err, ErrPasswordSessionExpired) {
			t.Fatal("old/malformed session accepted")
		}
	}
	if ok, err := ValidatePasswordSession(ctx, store, id, jwt.MapClaims{"pwd_v": float64(2)}); !ok || err != nil {
		t.Fatal("current session rejected")
	}
	if _, err := ValidatePasswordSession(ctx, store, "invalid", nil); err == nil {
		t.Fatal("invalid UUID accepted")
	}
	if _, err := ValidatePasswordSession(ctx, passwordSessionDB{err: pgx.ErrNoRows}, id, nil); err == nil {
		t.Fatal("legacy session bypassed password mode")
	}
	t.Setenv("MULTICA_PASSWORD_LOGIN", "false")
	if _, err := ValidatePasswordSession(ctx, passwordSessionDB{err: pgx.ErrNoRows}, id, nil); err != nil {
		t.Fatal("legacy mode changed")
	}
	if _, err := ValidatePasswordSession(ctx, store, id, nil); err == nil {
		t.Fatal("disabling mode restored a revoked session")
	}
	if _, err := ValidatePasswordSession(ctx, passwordSessionDB{err: errors.New("database unavailable")}, id, nil); err == nil {
		t.Fatal("DB failure accepted")
	}
}
