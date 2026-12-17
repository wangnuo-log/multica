package auth

import (
	"strings"
	"testing"
	"time"
)

func TestPasswordHash(t *testing.T) {
	const password = "unit-test-only-password-32"
	first, err := HashPassword(password)
	if err != nil {
		t.Fatal(err)
	}
	second, err := HashPassword(password)
	if err != nil {
		t.Fatal(err)
	}
	if first == second || strings.Contains(first, password) {
		t.Fatal("hash must be salted and one way")
	}
	if !CheckPassword(first, password) || CheckPassword(first, "wrong-password") || CheckPassword("", password) || CheckPassword("pbkdf2-sha256$v1$9999999999$x$x", password) {
		t.Fatal("password verification failed")
	}
	for _, invalid := range []string{"", "short", strings.Repeat("a", 257), strings.Repeat(" ", 8)} {
		if ValidatePassword(invalid) == nil {
			t.Fatal("invalid password accepted")
		}
	}
	if ValidatePassword(strings.Repeat("a", 128)) != nil {
		t.Fatal("long passphrases must work")
	}
}

func TestPasswordEmail(t *testing.T) {
	normalized, err := NormalizePasswordEmail(" Test@Example.test ")
	if err != nil || normalized != "test@example.test" {
		t.Fatal("normalization failed")
	}
	for _, email := range []string{"", "a", "Name <a@example.test>", "a@example.test\nBcc: x@example.test"} {
		if _, err := NormalizePasswordEmail(email); err == nil {
			t.Fatal("invalid email accepted")
		}
	}
}

func TestPasswordLimiterBoundedAndExpires(t *testing.T) {
	var l PasswordLimiter
	now := time.Now()
	for i := 0; i < 10; i++ {
		if !l.Allow("email:a", 10, now) {
			t.Fatal("premature throttle")
		}
	}
	if l.Allow("email:a", 10, now) {
		t.Fatal("missing throttle")
	}
	if !l.Allow("email:a", 10, now.Add(16*time.Minute)) {
		t.Fatal("limit did not expire")
	}
	l.buckets = make(map[[32]byte]passwordBucket)
	for i := 0; i < 10000; i++ {
		var key [32]byte
		key[0] = byte(i)
		key[1] = byte(i >> 8)
		l.buckets[key] = passwordBucket{expires: now.Add(time.Hour)}
	}
	if l.Allow("new", 10, now) || len(l.buckets) > 10000 {
		t.Fatal("capacity is not bounded")
	}
}
