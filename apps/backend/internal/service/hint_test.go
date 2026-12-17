package service

import (
	"context"
	"github.com/google/uuid"
	"github.com/nvkmaksim/ai-buddy/backend/internal/repository"
	"testing"
)

type fakeHintStore struct {
	text string
}

func (f *fakeHintStore) OfferDue(_ context.Context, text string, _ *uuid.UUID) error {
	f.text = text
	return nil
}
func (f *fakeHintStore) List(context.Context, uuid.UUID) ([]repository.Hint, error) { return nil, nil }
func (f *fakeHintStore) GetByItem(context.Context, uuid.UUID, uuid.UUID) (*repository.Hint, error) {
	return nil, nil
}
func (f *fakeHintStore) MarkRead(context.Context, uuid.UUID, uuid.UUID) error { return nil }

func TestHintTimerIsLocal(t *testing.T) {
	fake := &fakeHintStore{}
	if err := NewHintService(fake).Tick(context.Background()); err != nil {
		t.Fatal(err)
	}
	if fake.text != hintOffer || fake.text == "" {
		t.Fatalf("expected a local offer, got %+v", fake)
	}
}
