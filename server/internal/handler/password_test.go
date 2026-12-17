package handler

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestPasswordModeRejectsEmailCodeAndMachineEnrollment(t *testing.T) {
	t.Setenv("MULTICA_PASSWORD_LOGIN", "true")
	h := &Handler{}
	for name, call := range map[string]func(http.ResponseWriter, *http.Request){"send": h.SendCode, "verify": h.VerifyCode, "google": h.GoogleLogin} {
		t.Run(name, func(t *testing.T) {
			r := httptest.NewRequest("POST", "/auth/"+name, strings.NewReader(`{"email":"test@example.test","code":"000000"}`))
			w := httptest.NewRecorder()
			call(w, r)
			if w.Code != http.StatusForbidden {
				t.Fatalf("legacy login returned %d", w.Code)
			}
		})
	}
	for _, source := range []string{"task_token", "cloud_pat"} {
		r := httptest.NewRequest("POST", "/api/me/password/bootstrap", nil)
		r.Header.Set("X-Actor-Source", source)
		r.Header.Set("Authorization", "Bearer mul_test")
		w := httptest.NewRecorder()
		h.BootstrapPassword(w, r)
		if w.Code != http.StatusForbidden {
			t.Fatalf("machine enrollment returned %d", w.Code)
		}
	}
}

func TestPasswordEndpointRejectsDisabledModeAndMalformedInput(t *testing.T) {
	h := &Handler{}
	t.Setenv("MULTICA_PASSWORD_LOGIN", "false")
	w := httptest.NewRecorder()
	h.PasswordLogin(w, httptest.NewRequest("POST", "/auth/password", nil))
	if w.Code != http.StatusNotFound {
		t.Fatalf("disabled password mode returned %d", w.Code)
	}
	t.Setenv("MULTICA_PASSWORD_LOGIN", "true")
	for _, body := range []string{`{}`, `{"email":"invalid","password":"test-password"}`, `{"unknown":"field"}`} {
		r := httptest.NewRequest("POST", "/auth/password", strings.NewReader(body))
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.PasswordLogin(w, r)
		if w.Code != http.StatusBadRequest {
			t.Fatalf("invalid password request returned %d", w.Code)
		}
	}
}
