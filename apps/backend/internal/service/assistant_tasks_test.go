package service

import (
	"testing"

	"github.com/nvkmaksim/ai-buddy/backend/internal/model"
)

func TestAssistantTaskReviewCycle(t *testing.T) {
	db, ctx := openChecklistTestDB(t)
	plan := createChecklistTestFixture(t, db, ctx, model.ProfessionBackend, 1, 1)
	user := createChecklistTestIntern(t, db, ctx, model.ProfessionBackend)
	progress := NewProgressService(db)
	assistant := NewAssistantService(db, "")
	for _, item := range []model.ChecklistItem{plan.commonItems[0], plan.profItems[0]} {
		setRequiresReview(t, db, ctx, item.ID)
		check := func(status, comment string) {
			t.Helper()
			uc, err := assistant.UserContext(ctx, user)
			if err != nil {
				t.Fatal(err)
			}
			for _, task := range uc.Tasks {
				if task.ID == item.ID.String() {
					if task.Status != status || task.ReviewComment != comment {
						t.Errorf("%s: got %q (%q), want %q (%q)", task.Checklist, task.Status, task.ReviewComment, status, comment)
					}
					return
				}
			}
			t.Fatalf("missing task %s", item.ID)
		}
		text, comment := "Результат", "Исправь график"
		first, err := progress.SubmitItem(ctx, user.ID, item.ID, &text, nil)
		if err != nil {
			t.Fatal(err)
		}
		check("on_review", "")
		if err := progress.ReviewSubmission(ctx, *user.BuddyID, first.ID, false, &comment); err != nil {
			t.Fatal(err)
		}
		check("returned", comment)
		second, err := progress.SubmitItem(ctx, user.ID, item.ID, &text, nil)
		if err != nil {
			t.Fatal(err)
		}
		check("on_review", "")
		if err := progress.ReviewSubmission(ctx, *user.BuddyID, second.ID, true, nil); err != nil {
			t.Fatal(err)
		}
		check("completed", "")
	}
}
