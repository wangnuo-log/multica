package auth

import (
	"context"
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"errors"
	"fmt"
	"github.com/golang-jwt/jwt/v5"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
	"net/mail"
	"os"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	db "github.com/multica-ai/multica/server/pkg/db/generated"
)

const passwordIterations = 600000

func PasswordMode() bool { return os.Getenv("MULTICA_PASSWORD_LOGIN") == "true" }

func NormalizePasswordEmail(email string) (string, error) {
	email = strings.ToLower(strings.TrimSpace(email))
	a, err := mail.ParseAddress(email)
	if err != nil || a.Address != email || len(email) > 254 || !strings.Contains(email, "@") {
		return "", errors.New("a valid email address is required")
	}
	return email, nil
}

func ValidatePassword(password string) error {
	if !utf8.ValidString(password) || utf8.RuneCountInString(password) < 8 || len(password) > 256 || strings.TrimSpace(password) == "" {
		return errors.New("password must contain at least 8 characters and at most 256 bytes")
	}
	return nil
}

func HashPassword(password string) (string, error) {
	if err := ValidatePassword(password); err != nil {
		return "", err
	}
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key, err := pbkdf2.Key(sha256.New, password, salt, passwordIterations, 32)
	if err != nil {
		return "", err
	}
	return fmt.Sprintf("pbkdf2-sha256$v1$600000$%s$%s", base64.RawStdEncoding.EncodeToString(salt), base64.RawStdEncoding.EncodeToString(key)), nil
}

func CheckPassword(hash, password string) bool {
	// Unknown accounts still pay the same derivation cost as known accounts.
	salt := make([]byte, 16)
	expected := make([]byte, 32)
	parts := strings.Split(hash, "$")
	valid := len(parts) == 5
	if valid {
		valid = parts[0] == "pbkdf2-sha256" && parts[1] == "v1" && parts[2] == "600000"
		s, e1 := base64.RawStdEncoding.DecodeString(parts[3])
		k, e2 := base64.RawStdEncoding.DecodeString(parts[4])
		valid = valid && e1 == nil && e2 == nil && len(s) == 16 && len(k) == 32
		if valid {
			salt, expected = s, k
		}
	}
	if len(password) > 256 {
		return false
	}
	key, err := pbkdf2.Key(sha256.New, password, salt, passwordIterations, 32)
	return err == nil && subtle.ConstantTimeCompare(key, expected) == 1 && valid
}

type PasswordCredential struct {
	Hash    string
	Version int64
	IsAdmin bool
}

// PasswordCredentialForUser reads only credential data, never workspace roles.
func PasswordCredentialForUser(ctx context.Context, executor db.DBTX, userID string) (PasswordCredential, error) {
	var c PasswordCredential
	err := executor.QueryRow(ctx, `SELECT password_hash, session_version, is_instance_admin FROM password_credential WHERE user_id=$1::uuid`, userID).Scan(&c.Hash, &c.Version, &c.IsAdmin)
	return c, err
}

type passwordBucket struct {
	count   int
	expires time.Time
}
type PasswordLimiter struct {
	mu      sync.Mutex
	buckets map[[32]byte]passwordBucket
}

func (l *PasswordLimiter) Allow(key string, limit int, now time.Time) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.buckets == nil {
		l.buckets = make(map[[32]byte]passwordBucket)
	}
	hashed := sha256.Sum256([]byte(key))
	bucket, exists := l.buckets[hashed]
	if !exists || !now.Before(bucket.expires) {
		for k, v := range l.buckets {
			if !now.Before(v.expires) {
				delete(l.buckets, k)
			}
		}
		if len(l.buckets) >= 10000 {
			return false
		}
		bucket = passwordBucket{expires: now.Add(15 * time.Minute)}
	}
	bucket.count++
	l.buckets[hashed] = bucket
	return bucket.count <= limit
}

var ErrPasswordSessionExpired = errors.New("session expired; sign in again")

func ValidatePasswordSession(ctx context.Context, executor db.DBTX, userID string, claims jwt.MapClaims) (bool, error) {
	if executor == nil {
		if PasswordMode() {
			return false, ErrPasswordSessionExpired
		}
		return false, nil
	}
	var id pgtype.UUID
	if err := id.Scan(userID); err != nil {
		return false, ErrPasswordSessionExpired
	}
	c, err := PasswordCredentialForUser(ctx, executor, userID)
	if errors.Is(err, pgx.ErrNoRows) {
		if PasswordMode() {
			return false, ErrPasswordSessionExpired
		}
		return false, nil
	}
	if err != nil {
		return false, err
	}
	version, ok := claims["pwd_v"].(float64)
	if !ok || version != float64(c.Version) {
		return false, ErrPasswordSessionExpired
	}
	return true, nil
}
