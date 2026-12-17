package service

import (
	"context"
	"errors"
	"log"
	"time"

	"github.com/google/uuid"
	"github.com/nvkmaksim/ai-buddy/backend/internal/repository"
)

const hintOffer = "Хотите обсудить следующий шаг с Бади? Можно также обратиться к наставнику."

type HintService struct{ repo hintStore }

type hintStore interface {
	OfferDue(context.Context, string, *uuid.UUID) error
	List(context.Context, uuid.UUID) ([]repository.Hint, error)
	GetByItem(context.Context, uuid.UUID, uuid.UUID) (*repository.Hint, error)
	MarkRead(context.Context, uuid.UUID, uuid.UUID) error
}

func NewHintService(repo hintStore) *HintService {
	return &HintService{repo: repo}
}

// A timer can offer help. Only the user's chat action may start generation.
func (s *HintService) Tick(ctx context.Context) error {
	return s.repo.OfferDue(ctx, hintOffer, nil)
}

func (s *HintService) TickTeam(ctx context.Context, lead uuid.UUID) error {
	return s.repo.OfferDue(ctx, hintOffer, &lead)
}

func (s *HintService) Run(ctx context.Context) {
	ticker := time.NewTicker(time.Minute)
	defer ticker.Stop()
	for {
		if err := s.Tick(ctx); err != nil && !errors.Is(err, context.Canceled) {
			log.Printf("hint worker: %v", err)
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}
func (s *HintService) List(ctx context.Context, userID uuid.UUID) ([]repository.Hint, error) {
	return s.repo.List(ctx, userID)
}
func (s *HintService) Get(ctx context.Context, userID, itemID uuid.UUID) (*repository.Hint, error) {
	return s.repo.GetByItem(ctx, userID, itemID)
}
func (s *HintService) Read(ctx context.Context, userID, hintID uuid.UUID) error {
	return s.repo.MarkRead(ctx, userID, hintID)
}
