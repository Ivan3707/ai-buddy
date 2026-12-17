package service

import (
	"context"

	"github.com/nvkmaksim/ai-buddy/backend/internal/model"
	"github.com/nvkmaksim/ai-buddy/backend/internal/repository"
)

func (s *AssistantService) Metrics(ctx context.Context, staff *model.User) (ChatMetrics, error) {
	var m ChatMetrics
	if staff.Role == model.RoleIntern {
		return m, ErrNotBuddy
	}
	return repository.NewAssistantRepository(s.db).Metrics(ctx, staff.ID)
}
