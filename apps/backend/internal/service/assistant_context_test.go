package service

import (
	"context"
	"os"
	"slices"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/stdlib"
	"github.com/nvkmaksim/ai-buddy/backend/internal/model"
)

type contextQueryCounter struct{ calls int }

func (c *contextQueryCounter) TraceQueryStart(ctx context.Context, _ *pgx.Conn, _ pgx.TraceQueryStartData) context.Context {
	c.calls++
	return ctx
}

func (*contextQueryCounter) TraceQueryEnd(context.Context, *pgx.Conn, pgx.TraceQueryEndData) {}

func TestTeamleadContextSharedBuddy(t *testing.T) {
	db, ctx := openChecklistTestDB(t)
	plan := createChecklistTestFixture(t, db, ctx, model.ProfessionBackend, 2, 3)
	lead := createAuthIntegrationUser(t, db, ctx, model.RoleTeamlead)
	buddy := createAuthIntegrationUser(t, db, ctx, model.RoleBuddy)
	if _, err := db.ExecContext(ctx, "UPDATE users SET first_name='Ada', last_name='Lovelace' WHERE id=$1", buddy.ID); err != nil {
		t.Fatal(err)
	}
	cfg, err := pgx.ParseConfig(os.Getenv("TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	counter := &contextQueryCounter{}
	cfg.Tracer = counter
	traced := stdlib.OpenDB(*cfg)
	defer traced.Close()
	assistant := NewAssistantService(traced, "")
	var first *model.User
	var baseline int
	for n := 1; n <= 8; n++ {
		intern := createChecklistTestIntern(t, db, ctx, model.ProfessionBackend)
		if _, err := db.ExecContext(ctx, "UPDATE users SET buddy_id=$1, teamlead_id=$2 WHERE id=$3", buddy.ID, lead.ID, intern.ID); err != nil {
			t.Fatal(err)
		}
		if n == 1 {
			first = intern
		}
		if n != 1 && n != 2 && n != 8 {
			continue
		}
		var times []time.Duration
		for i := 0; i < 10; i++ {
			counter.calls = 0
			start := time.Now()
			uc, err := assistant.UserContext(ctx, lead)
			if i > 0 {
				times = append(times, time.Since(start))
			}
			if err != nil {
				t.Fatal(err)
			}
			if len(uc.MyInterns) != n {
				t.Fatalf("expected %d interns, got %d", n, len(uc.MyInterns))
			}
			for _, in := range uc.MyInterns {
				if in.Buddy != "Ada Lovelace" || len(in.Checklists) != 2 || in.Checklists[0].Total != 3 || in.Checklists[1].Total != 2 {
					t.Fatalf("unexpected intern: %+v", in)
				}
			}
		}
		slices.Sort(times)
		t.Logf("interns=%d queries=%d median=%s", n, counter.calls, times[len(times)/2])
		if n == 1 {
			baseline = counter.calls
		} else if counter.calls > baseline {
			t.Errorf("queries grew from %d to %d for %d interns with one buddy", baseline, counter.calls, n)
		}
	}
	// The next context must reflect changes for just one intern.
	if _, err := db.ExecContext(ctx, "UPDATE users SET first_name='Grace' WHERE id=$1", buddy.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := db.ExecContext(ctx, "UPDATE users SET buddy_id=NULL WHERE id=$1", first.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := db.ExecContext(ctx, "UPDATE user_checklist_progress SET hidden_at=now() WHERE user_id=$1 AND checklist_item_id=$2", first.ID, plan.profItems[0].ID); err != nil {
		t.Fatal(err)
	}
	uc, err := assistant.UserContext(ctx, lead)
	if err != nil {
		t.Fatal(err)
	}
	if len(uc.MyInterns) != 8 {
		t.Fatalf("expected 8 interns, got %d", len(uc.MyInterns))
	}
	for _, in := range uc.MyInterns {
		name, total := "Grace Lovelace", 3
		if in.Name == first.Email {
			name, total = "", 2
		}
		if in.Buddy != name || len(in.Checklists) != 2 || in.Checklists[0].Total != total {
			t.Fatalf("unexpected updated intern: %+v", in)
		}
	}
}
