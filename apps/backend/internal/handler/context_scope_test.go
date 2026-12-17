package handler_test

import (
	"errors"
	"fmt"
	"github.com/google/uuid"
	"github.com/nvkmaksim/ai-buddy/backend/internal/model"
	"github.com/nvkmaksim/ai-buddy/backend/internal/repository"
	"github.com/nvkmaksim/ai-buddy/backend/internal/service"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestHistoryBudgetPreservesLatestExchange(t *testing.T) {
	db, ctx := openP0TestDB(t)
	owner := createP0User(t, db, ctx, model.RoleIntern)
	s := service.NewAssistantService(db, "")
	id, _, err := s.StartTurn(ctx, owner.ID, nil)
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 11; i++ {
		if _, err = db.ExecContext(ctx, `INSERT INTO chat_messages(conversation_id,role,content,created_at)
 VALUES ($1,'user','отпуск',clock_timestamp()), ($1,'assistant','ответ',clock_timestamp())`, id); err != nil {
			t.Fatal(err)
		}
	}
	_, h, err := s.StartTurn(ctx, owner.ID, &id)
	if err != nil || len(h) != 20 || h[0].Role != "user" {
		t.Fatalf("history length=%d err=%v", len(h), err)
	}
	for i := 0; i < 3; i++ {
		if _, err = db.ExecContext(ctx, `INSERT INTO chat_messages(conversation_id,role,content,created_at)
 VALUES ($1,'user','отпуск',clock_timestamp()), ($1,'assistant',$2,clock_timestamp())`, id, strings.Repeat("😀", 7994)); err != nil {
			t.Fatal(err)
		}
	}
	_, h, err = s.StartTurn(ctx, owner.ID, &id)
	if err != nil || len(h) != 4 || h[0].Content != "отпуск" || len([]rune(h[3].Content)) != 7994 {
		t.Fatalf("expected latest 2 complete exchanges, got %d turns, err=%v", len(h), err)
	}
}

func TestOldMentorCannotReuseStaffConversation(t *testing.T) {
	db, ctx := openP0TestDB(t)
	old := createP0User(t, db, ctx, model.RoleBuddy)
	next := createP0User(t, db, ctx, model.RoleBuddy)
	intern := createP0User(t, db, ctx, model.RoleIntern)
	s := service.NewAssistantService(db, "")
	assign := func(id uuid.UUID) {
		if _, err := db.ExecContext(ctx, "UPDATE users SET buddy_id=$2 WHERE id=$1", intern.ID, id); err != nil {
			t.Fatal(err)
		}
	}
	assign(old.ID)
	id, _, err := s.StartTurn(ctx, old.ID, nil)
	if err != nil {
		t.Fatal(err)
	}
	private, _, err := s.StartTurn(ctx, intern.ID, nil)
	if err != nil {
		t.Fatal(err)
	}
	assign(next.ID)
	if err := s.Relay(ctx, old.ID, id, "", "/v1/brief/stream", nil, func(string, []byte) error { return nil }); !errors.Is(err, repository.ErrNotFound) {
		t.Errorf("revoked context reached relay: %v", err)
	}
	for _, u := range []uuid.UUID{old.ID, next.ID} {
		if _, _, err = s.Messages(ctx, u, &id); !errors.Is(err, repository.ErrNotFound) {
			t.Errorf("staff history visible: %v", err)
		}
		if _, _, err = s.StartTurn(ctx, u, &id); !errors.Is(err, repository.ErrNotFound) {
			t.Errorf("reused history: %v", err)
		}
	}
	if latest, _, err := s.Messages(ctx, old.ID, nil); err != nil || latest != nil {
		t.Errorf("stale latest history: %v", err)
	}
	if _, _, err = s.Messages(ctx, intern.ID, &private); err != nil {
		t.Fatal(err)
	}
}

func TestRevokedStaffStream(t *testing.T) {
	db, ctx := openP0TestDB(t)
	old := createP0User(t, db, ctx, model.RoleBuddy)
	next := createP0User(t, db, ctx, model.RoleBuddy)
	intern := createP0User(t, db, ctx, model.RoleIntern)
	assign := func(id uuid.UUID) error {
		_, err := db.ExecContext(ctx, "UPDATE users SET buddy_id=$2 WHERE id=$1", intern.ID, id)
		return err
	}
	if err := assign(old.ID); err != nil {
		t.Fatal(err)
	}
	ai := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if err := assign(next.ID); err != nil {
			t.Error(err)
		}
		w.Header().Set("Content-Type", "text/event-stream")
		fmt.Fprint(w, "event: delta\ndata: "+`{"text":"private"}`+"\n\nevent: done\ndata: {}\n\n")
	}))
	defer ai.Close()
	s := service.NewAssistantService(db, ai.URL)
	id, _, err := s.StartTurn(ctx, old.ID, nil)
	if err != nil {
		t.Fatal(err)
	}
	err = s.Relay(ctx, old.ID, id, "", "/v1/brief/stream", map[string]string{}, func(event string, data []byte) error {
		if strings.Contains(string(data), "private") {
			t.Error("private delta after reassignment")
		}
		return nil
	})
	if !errors.Is(err, repository.ErrNotFound) {
		t.Fatalf("expected revoked conversation, got %v", err)
	}
}
