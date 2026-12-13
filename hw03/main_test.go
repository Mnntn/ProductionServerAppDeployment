package main

import (
	"crypto/rand"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestRoutes(t *testing.T) {
	dir := t.TempDir()
	messagePath := filepath.Join(dir, "message")
	tokenPath := filepath.Join(dir, "token")
	handler := routes(messagePath, tokenPath, "web-test")
	token := rand.Text()

	write := func(path, value string) {
		t.Helper()
		if err := os.WriteFile(path, []byte(value), 0600); err != nil {
			t.Fatal(err)
		}
	}
	check := func(path, bearer string, code int, body string) {
		t.Helper()
		req := httptest.NewRequest(http.MethodGet, path, nil)
		if bearer != "" {
			req.Header.Set("Authorization", "Bearer "+bearer)
		}
		rec := httptest.NewRecorder()
		handler.ServeHTTP(rec, req)
		if rec.Code != code || rec.Body.String() != body+"\n" {
			t.Errorf(
				"GET %s: got status %d, want %d and expected response body",
				path,
				rec.Code,
				code,
			)
		}
	}

	check("/livez", "", 200, "ok")
	check("/readyz", "", 503, "not ready")
	check("/", "", 503, "not ready")
	write(messagePath, "Welcome\n")
	check("/readyz", "", 503, "not ready")
	check("/pod", token, 503, "not ready")

	write(tokenPath, token+"\n")
	check("/readyz", "", 200, "ready")
	check("/", "", 200, "Welcome")
	check("/pod", "", 401, "unauthorized")
	check("/pod", rand.Text(), 401, "unauthorized")
	check("/pod", token, 200, "web-test")

	write(messagePath, "Updated")
	write(tokenPath, rand.Text())
	check("/", "", 200, "Updated")
	check("/pod", token, 401, "unauthorized")
	write(messagePath, " \n")
	check("/readyz", "", 503, "not ready")
	check("/livez", "", 200, "ok")
}
