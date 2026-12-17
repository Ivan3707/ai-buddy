package service

import (
	"testing"

	"github.com/nvkmaksim/ai-buddy/backend/internal/model"
	"github.com/nvkmaksim/ai-buddy/backend/internal/repository"
)

func TestHintWorkersConcurrentOfferOnce(t *testing.T) {
	db, ctx := openChecklistTestDB(t)
	fixture := createChecklistTestFixture(t, db, ctx, model.ProfessionBackend, 1, 1)
	intern := createChecklistTestIntern(t, db, ctx, model.ProfessionBackend)
	item := fixture.profItems[0].ID
	if _, err := db.ExecContext(ctx, `UPDATE checklist_items SET estimated_minutes=1 WHERE id=$1`, item); err != nil {
		t.Fatal(err)
	}
	if _, err := db.ExecContext(ctx, `UPDATE user_checklist_progress SET activated_at=now()-interval '2 minutes' WHERE user_id=$1 AND checklist_item_id=$2`, intern.ID, item); err != nil {
		t.Fatal(err)
	}
	worker := NewHintService(repository.NewHintRepository(db))
	if err := worker.TickTeam(ctx, intern.ID); err != nil {
		t.Fatal(err)
	}
	if got, err := worker.List(ctx, intern.ID); err != nil || len(got) != 0 {
		t.Fatalf("foreign team timer: %v %v", got, err)
	}
	start := make(chan struct{})
	results := make(chan error, 2)
	for i := 0; i < 2; i++ {
		go func() { <-start; results <- worker.Tick(ctx) }()
	}
	close(start)
	for i := 0; i < 2; i++ {
		if err := <-results; err != nil {
			t.Fatalf("concurrent hint worker: %v", err)
		}
	}
	var count, attempts int
	var status string
	if err := db.QueryRowContext(ctx, `SELECT count(*),max(h.attempts),max(h.status) FROM task_hints h JOIN user_checklist_progress p ON p.id=h.progress_id WHERE p.user_id=$1 AND p.checklist_item_id=$2`, intern.ID, item).Scan(&count, &attempts, &status); err != nil || count != 1 || attempts != 0 || status != "ready" {
		t.Fatalf("hint claim result: rows=%d attempts=%d status=%s err=%v", count, attempts, status, err)
	}
}
