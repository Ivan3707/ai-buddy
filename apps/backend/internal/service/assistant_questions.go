package service

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/nvkmaksim/ai-buddy/backend/internal/model"
	"github.com/nvkmaksim/ai-buddy/backend/internal/repository"
)

// ---------------------------------------------------------------- buddy side

const (
	buddyQuestionsLimit = 200
	ownQuestionsLimit   = 50
)

// Questions are the mentor's: escalated interns' questions go to the buddy only, the teamlead does not see them.
func (s *AssistantService) Questions(ctx context.Context, staff *model.User, status string) ([]MentorQuestion, error) {
	if staff.Role != model.RoleBuddy {
		return nil, ErrNotBuddy
	}
	return repository.NewMentorQuestionRepository(s.db).ListForBuddy(ctx, staff.ID, status, buddyQuestionsLimit)
}

// question loads one question by id with the same access rule as the list; the list limit does not apply to it.
func (s *AssistantService) question(ctx context.Context, staff *model.User, id uuid.UUID) (MentorQuestion, error) {
	if staff.Role != model.RoleBuddy {
		return MentorQuestion{}, ErrNotBuddy
	}
	return repository.NewMentorQuestionRepository(s.db).GetForBuddy(ctx, staff.ID, id)
}

// Answer stores the mentor's answer and delivers it to the intern's chat in one transaction. The open -> answered
// transition is atomic, so two simultaneous answers cannot both win. A question created from the questions tab has no
// chat conversation: its answer is shown in that tab, so no chat message is needed.
func (s *AssistantService) Answer(ctx context.Context, staff *model.User, id uuid.UUID, answer string) (MentorQuestion, error) {
	q, err := s.question(ctx, staff, id)
	if err != nil {
		return q, err
	}
	if q.Status == "answered" {
		return q, ErrQuestionAnswered
	}
	now := time.Now()
	who := strings.TrimSpace(fullName(staff.FirstName, staff.LastName))
	if who == "" {
		who = "наставник"
	}
	text := fmt.Sprintf("**Ответ наставника (%s)** на вопрос «%s»:\n\n%s", who, truncate(q.Question, 200), answer)
	err = withTransaction(ctx, s.db, func(tx *sql.Tx) error {
		updated, err := repository.NewMentorQuestionRepository(tx).MarkAnswered(ctx, id, staff.ID, answer, now)
		if err != nil {
			return err
		}
		if !updated {
			return ErrQuestionAnswered
		}
		return repository.NewAssistantRepository(tx).AddMentorAnswer(ctx, id, text)
	})
	if err != nil {
		return q, err
	}
	q.Status, q.Answer, q.AnsweredAt = "answered", &answer, &now
	return q, nil
}

// OwnQuestions lists the intern's own escalated questions (to notify about mentor answers).
func (s *AssistantService) OwnQuestions(ctx context.Context, user *model.User) ([]MentorQuestion, error) {
	return repository.NewMentorQuestionRepository(s.db).ListByIntern(ctx, user.ID, ownQuestionsLimit)
}

func (s *AssistantService) Draft(ctx context.Context, staff *model.User, id uuid.UUID) (json.RawMessage, error) {
	q, err := s.question(ctx, staff, id)
	if err != nil {
		return nil, err
	}
	payload := map[string]any{"question": q.Question, "context": q.Context}
	if intern, err := repository.NewAssistantRepository(s.db).UserForContext(ctx, q.InternID); err == nil {
		if uc, err := s.UserContext(ctx, &intern); err == nil {
			payload["user_context"] = uc
		}
	}
	return s.callAI(ctx, http.MethodPost, "/v1/mentor/draft", payload)
}

var ErrRedirectConflict = errors.New("question or assignment changed")

func (s *AssistantService) RedirectQuestion(ctx context.Context, user *model.User, id, buddy uuid.UUID) error {
	if user.Role != model.RoleIntern {
		return ErrNoRecipient
	}
	return withTransaction(ctx, s.db, func(tx *sql.Tx) error {
		current, err := repository.NewAssistantRepository(tx).Recipient(ctx, user.ID, model.RoleBuddy)
		if errors.Is(err, repository.ErrNotFound) {
			return ErrRedirectConflict
		}
		if err != nil {
			return err
		}
		if current.ID != buddy {
			return ErrRedirectConflict
		}
		updated, err := repository.NewMentorQuestionRepository(tx).Redirect(ctx, user.ID, id, buddy)
		if err != nil {
			return err
		}
		if !updated {
			return ErrRedirectConflict
		}
		return nil
	})
}
