package service

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestDraftBudget(t *testing.T) {
	ai := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(429) }))
	defer ai.Close()
	_, err := NewAssistantService(nil, ai.URL).callAI(context.Background(), "POST", "/v1/mentor/draft", nil)
	if err != ErrAIBudget {
		t.Fatalf("budget denial must be distinct: %v", err)
	}
}
