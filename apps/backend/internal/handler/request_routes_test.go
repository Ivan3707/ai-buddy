package handler_test

import (
	"net/http"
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

func leaveForm() map[string]any {
	return map[string]any{"type": "leave_request", "params": map[string]string{"kind": "day_off", "date_from": "2027-01-20", "date_to": "2027-01-20"}}
}

func TestAssistantRequiresAssignedRecipient(t *testing.T) {
	db, ctx := openP0TestDB(t)
	jwt, err := security.NewJWTService(testJWTSecret, time.Hour)
	if err != nil {
		t.Fatal(err)
	}
	api := http.NewServeMux()
	handler.RegisterAssistantRoutes(api, middleware.Authenticate(jwt, repository.NewUserRepository(db)), service.NewAssistantService(db, ""))
	buddy := createP0User(t, db, ctx, model.RoleBuddy)
	lead := createP0User(t, db, ctx, model.RoleTeamlead)
	intern := createP0User(t, db, ctx, model.RoleIntern)
	question := map[string]string{"question": "Как устроен стенд?"}
	for _, u := range []*model.User{buddy, lead, intern} {
		token := p0Token(t, jwt, u)
		p0Call(t, api, "POST", "/api/questions", token, question, 403, nil)
		p0Call(t, api, "POST", "/api/requests", token, leaveForm(), 403, nil)
		for _, path := range []string{"/api/questions", "/api/requests"} {
			var rows []any
			p0Call(t, api, "GET", path, token, nil, 200, &rows)
			if len(rows) != 0 {
				t.Fatalf("unrouted items in %s: %v", path, rows)
			}
		}
	}
	// Reversed assignments are not valid routes.
	if _, err = db.ExecContext(ctx, "UPDATE users SET buddy_id=$2,teamlead_id=$3 WHERE id=$1", intern.ID, lead.ID, buddy.ID); err != nil {
		t.Fatal(err)
	}
	token := p0Token(t, jwt, intern)
	p0Call(t, api, "POST", "/api/questions", token, question, 403, nil)
	p0Call(t, api, "POST", "/api/requests", token, leaveForm(), 403, nil)
	// An employee with a valid route can submit even outside the intern role.
	if _, err = db.ExecContext(ctx, "UPDATE users SET teamlead_id=$2 WHERE id=$1", buddy.ID, lead.ID); err != nil {
		t.Fatal(err)
	}
	var req model.ServiceRequest
	p0Call(t, api, "POST", "/api/requests", p0Token(t, jwt, buddy), leaveForm(), 201, &req)
	var queue []service.ActionResult
	p0Call(t, api, "GET", "/api/buddy/requests", p0Token(t, jwt, lead), nil, 200, &queue)
	if len(queue) != 1 || queue[0].Request == nil || queue[0].Request.ID != req.ID {
		t.Fatalf("queue: %v", queue)
	}
}

func TestRequestFormRetry(t *testing.T) {
	db, ctx := openP0TestDB(t)
	jwt, err := security.NewJWTService(testJWTSecret, time.Hour)
	if err != nil {
		t.Fatal(err)
	}
	api := http.NewServeMux()
	handler.RegisterAssistantRoutes(api, middleware.Authenticate(jwt, repository.NewUserRepository(db)), service.NewAssistantService(db, ""))

	lead := createP0User(t, db, ctx, model.RoleTeamlead)
	form := leaveForm()
	for _, key := range []string{"ab21-retry-1", "ab21-retry-2"} {
		u := createP0User(t, db, ctx, model.RoleIntern)
		if _, err := db.ExecContext(ctx, "UPDATE users SET teamlead_id=$2 WHERE id=$1", u.ID, lead.ID); err != nil {
			t.Fatal(err)
		}
		token := p0Token(t, jwt, u)
		form["idempotency_key"] = "stable-form-key"
		var first, again, next model.ServiceRequest
		p0Call(t, api, "POST", "/api/requests", token, form, 201, &first)
		p0Call(t, api, "POST", "/api/requests", token, form, 200, &again)
		if first.ID != again.ID || first.Number != again.Number {
			t.Fatal("lost response created a duplicate")
		}
		p0Call(t, api, "POST", "/api/buddy/requests/"+first.ID.String()+"/decision", p0Token(t, jwt, lead), map[string]string{"status": "rejected", "comment": "No"}, 200, nil)
		p0Call(t, api, "POST", "/api/requests", token, form, 200, &again)
		if again.ID != first.ID || again.Status != "rejected" || again.DecisionComment != "No" {
			t.Fatalf("stale form retry: %+v", again)
		}
		changed := leaveForm()
		changed["params"].(map[string]string)["comment"] = "changed"
		changed["idempotency_key"] = "stable-form-key"
		p0Call(t, api, "POST", "/api/requests", token, changed, 409, nil)
		form["idempotency_key"] = key
		p0Call(t, api, "POST", "/api/requests", token, form, 201, &next)
		if next.ID == first.ID || next.Number == first.Number {
			t.Fatal("new submission must have a different number")
		}
		form["idempotency_key"] = "bad"
		p0Call(t, api, "POST", "/api/requests", token, form, 422, nil)
		var rows []model.ServiceRequest
		p0Call(t, api, "GET", "/api/requests", token, nil, 200, &rows)
		if len(rows) != 2 {
			t.Fatalf("expected two requests, got %d", len(rows))
		}
	}
}

func TestApprovalQueueSurvivesLongHistory(t *testing.T) {
	db, ctx := openP0TestDB(t)
	jwt, err := security.NewJWTService(testJWTSecret, time.Hour)
	if err != nil {
		t.Fatal(err)
	}
	api := http.NewServeMux()
	handler.RegisterAssistantRoutes(api, middleware.Authenticate(jwt, repository.NewUserRepository(db)), service.NewAssistantService(db, ""))

	lead := createP0User(t, db, ctx, model.RoleTeamlead)
	u := createP0User(t, db, ctx, model.RoleIntern)
	if _, err = db.ExecContext(ctx, "UPDATE users SET teamlead_id=$2 WHERE id=$1", u.ID, lead.ID); err != nil {
		t.Fatal(err)
	}
	owner, manager := p0Token(t, jwt, u), p0Token(t, jwt, lead)
	var oldest model.ServiceRequest
	p0Call(t, api, "POST", "/api/requests", owner, leaveForm(), 201, &oldest)
	for i := 0; i < 101; i++ {
		var req model.ServiceRequest
		p0Call(t, api, "POST", "/api/requests", owner, leaveForm(), 201, &req)
		p0Call(t, api, "POST", "/api/buddy/requests/"+req.ID.String()+"/decision", manager, map[string]string{"status": "approved"}, 200, nil)
	}
	list := func(query string) []struct{ Request model.ServiceRequest } {
		var rows []struct{ Request model.ServiceRequest }
		p0Call(t, api, "GET", "/api/buddy/requests"+query, manager, nil, 200, &rows)
		return rows
	}
	for _, query := range []string{"", "?status=pending_approval"} {
		count := 0
		for _, row := range list(query) {
			if row.Request.ID == oldest.ID && row.Request.Status == "pending_approval" {
				count++
			} else if query != "" {
				t.Fatal("history in pending queue")
			}
		}
		if count != 1 {
			t.Errorf("%s: oldest request count %d", query, count)
		}
	}
	page1, page2 := list("?status=history"), list("?status=history&offset=100")
	if len(page1) != 100 || len(page2) != 1 || page2[0].Request.Status != "approved" || page1[99].Request.ID == page2[0].Request.ID {
		t.Fatalf("history sizes %d %d", len(page1), len(page2))
	}
	for _, query := range []string{"?status=unknown", "?status=history&limit=101", "?status=history&offset=-1"} {
		p0Call(t, api, "GET", "/api/buddy/requests"+query, manager, nil, 400, nil)
	}
	uc, err := service.NewAssistantService(db, "").UserContext(ctx, lead)
	if err != nil || len(uc.PendingApprovals) != 1 || uc.PendingApprovals[0].Number != oldest.Number {
		t.Fatalf("chat pending: %v %v", uc.PendingApprovals, err)
	}
	for i := 0; i < 20; i++ {
		p0Call(t, api, "POST", "/api/requests", owner, leaveForm(), 201, nil)
	}
	uc, err = service.NewAssistantService(db, "").UserContext(ctx, lead)
	if err != nil || len(uc.PendingApprovals) != 20 || uc.PendingApprovalsTotal == nil || *uc.PendingApprovalsTotal != 21 {
		t.Fatalf("chat must preview 20 of 21 pending requests: %v %v", uc, err)
	}

	p0Call(t, api, "POST", "/api/buddy/requests/"+oldest.ID.String()+"/decision", manager, map[string]string{"status": "approved"}, 200, nil)
	var mine []model.ServiceRequest
	p0Call(t, api, "GET", "/api/requests", owner, nil, 200, &mine)
	for _, row := range mine {
		if row.ID == oldest.ID && row.Status == "approved" {
			return
		}
	}
	t.Fatalf("oldest decision missing from %d owner requests", len(mine))
}
func TestRequestFormUnicodeKeys(t *testing.T) {
	db, ctx := openP0TestDB(t)
	jwt, err := security.NewJWTService(testJWTSecret, time.Hour)
	if err != nil {
		t.Fatal(err)
	}
	api := http.NewServeMux()
	handler.RegisterAssistantRoutes(api, middleware.Authenticate(jwt, repository.NewUserRepository(db)), service.NewAssistantService(db, ""))

	lead := createP0User(t, db, ctx, model.RoleTeamlead)
	form := leaveForm()

	u := createP0User(t, db, ctx, model.RoleIntern)
	if _, err := db.ExecContext(ctx, "UPDATE users SET teamlead_id=$2 WHERE id=$1", u.ID, lead.ID); err != nil {
		t.Fatal(err)
	}
	token := p0Token(t, jwt, u)
	for _, tc := range []struct {
		name, key string
		want      int
	}{
		{"short", "ключ", 422}, {"long", strings.Repeat("а", 65), 201}, {"maximum", strings.Repeat("😀", 128), 201}, {"over", strings.Repeat("а", 129), 422}, {"inside", "valid key", 422}, {"nbsp", "valid\u00a0key", 422},
	} {
		t.Run(tc.name, func(t *testing.T) {
			form["idempotency_key"] = tc.key
			p0Call(t, api, "POST", "/api/requests", token, form, tc.want, nil)
		})
	}
}
