package handler_test

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/nvkmaksim/ai-buddy/backend/internal/handler"
	"github.com/nvkmaksim/ai-buddy/backend/internal/middleware"
	"github.com/nvkmaksim/ai-buddy/backend/internal/model"
	"github.com/nvkmaksim/ai-buddy/backend/internal/repository"
	"github.com/nvkmaksim/ai-buddy/backend/internal/security"
	"github.com/nvkmaksim/ai-buddy/backend/internal/service"
)

func TestLeaveFormPreservesSelectedVacationRange(t *testing.T) {
	db, ctx := openP0TestDB(t)
	jwt, err := security.NewJWTService(testJWTSecret, time.Hour)
	if err != nil {
		t.Fatal(err)
	}
	api := http.NewServeMux()
	handler.RegisterAssistantRoutes(api, middleware.Authenticate(jwt, repository.NewUserRepository(db)), service.NewAssistantService(db, ""))
	lead := createP0User(t, db, ctx, model.RoleTeamlead)
	intern := createP0User(t, db, ctx, model.RoleIntern)
	if _, err := db.ExecContext(ctx, "UPDATE users SET teamlead_id=$2 WHERE id=$1", intern.ID, lead.ID); err != nil {
		t.Fatal(err)
	}
	token := p0Token(t, jwt, intern)
	form := map[string]any{
		"type":            "leave_request",
		"params":          map[string]string{"kind": "vacation", "date_from": "2027-02-10", "date_to": "2027-02-15"},
		"idempotency_key": "vacation-range",
	}
	var created model.ServiceRequest
	p0Call(t, api, "POST", "/api/requests", token, form, 201, &created)
	var rows []model.ServiceRequest
	p0Call(t, api, "GET", "/api/requests", token, nil, 200, &rows)
	if len(rows) != 1 || rows[0].ID != created.ID {
		t.Fatalf("expected just the submitted request, got %v", rows)
	}
	var saved map[string]string
	if err := json.Unmarshal(rows[0].Params, &saved); err != nil {
		t.Fatal(err)
	}
	if saved["kind"] != "vacation" || saved["date_from"] != "2027-02-10" || saved["date_to"] != "2027-02-15" {
		t.Fatalf("unexpected stored vacation: %v", saved)
	}
}
func TestLeaveFormRecovery(t *testing.T) {
	db, ctx := openP0TestDB(t)
	jwt, err := security.NewJWTService(testJWTSecret, time.Hour)
	if err != nil {
		t.Fatal(err)
	}
	ai := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/event-stream")
		fmt.Fprint(w, `event: delta
data: {"text":"Выберите даты"}

event: form
data: {"form":{"type":"leave_request","prefill":{"kind":"vacation"}}}

event: done
data: {"finish_reason":"form_shown","mode":"mock"}

`)
	}))
	defer ai.Close()
	api := http.NewServeMux()
	handler.RegisterAssistantRoutes(api, middleware.Authenticate(jwt, repository.NewUserRepository(db)), service.NewAssistantService(db, ai.URL))
	lead := createP0User(t, db, ctx, model.RoleTeamlead)
	intern := createP0User(t, db, ctx, model.RoleIntern)
	if _, err := db.ExecContext(ctx, "UPDATE users SET teamlead_id=$2 WHERE id=$1", intern.ID, lead.ID); err != nil {
		t.Fatal(err)
	}
	token := p0Token(t, jwt, intern)

	req := httptest.NewRequest("POST", "/api/chat/stream", strings.NewReader(`{"message":"Оформи отпуск"}`))
	req.Header.Set("Authorization", "Bearer "+token)
	w := httptest.NewRecorder()
	api.ServeHTTP(w, req)
	events := readSSE(t, w.Body)
	if len(events) != 4 || events[2].name != "form" {
		t.Fatalf("events: %v", events)
	}
	id := events[0].data["message_id"].(string)
	latest := func() map[string]any {
		var history struct{ Messages []map[string]any }
		p0Call(t, api, "GET", "/api/chat/messages", token, nil, 200, &history)
		if len(history.Messages) != 2 || history.Messages[1]["id"] != id {
			t.Fatalf("history %v", history)
		}
		return history.Messages[1]
	}
	before := latest()
	if !reflect.DeepEqual(before["form"], events[2].data["form"]) || before["request"] != nil {
		t.Fatalf("missing form before confirmation: %v", before)
	}
	var rows []model.ServiceRequest
	p0Call(t, api, "GET", "/api/requests", token, nil, 200, &rows)
	if len(rows) != 0 {
		t.Fatal("request before confirmation")
	}
	form := map[string]any{"type": "leave_request", "params": map[string]string{"kind": "vacation", "date_from": "2027-02-10", "date_to": "2027-02-15"}, "idempotency_key": "form-" + id}
	// A submission by a different owner must not consume this form.
	other := createP0User(t, db, ctx, model.RoleIntern)
	if _, err := db.ExecContext(ctx, "UPDATE users SET teamlead_id=$2 WHERE id=$1", other.ID, lead.ID); err != nil {
		t.Fatal(err)
	}
	p0Call(t, api, "POST", "/api/requests", p0Token(t, jwt, other), form, 201, nil)
	if latest()["form"] == nil {
		t.Fatal("another owner's receipt replaced the form")
	}
	var created model.ServiceRequest
	p0Call(t, api, "POST", "/api/requests", token, form, 201, &created)
	p0Call(t, api, "POST", "/api/requests", token, form, 200, nil)
	after := latest()
	receipt, ok := after["request"].(map[string]any)
	if after["form"] != nil || !ok || receipt["id"] != created.ID.String() {
		t.Fatalf("expected receipt after confirmation: %v", after)
	}
}
