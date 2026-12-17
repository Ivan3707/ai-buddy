package repository

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/nvkmaksim/ai-buddy/backend/internal/model"
)

// MentorQuestionRepository is the SQL access to mentor_questions. Access rules
// (which buddy sees which question) are part of the queries.
type MentorQuestionRepository struct {
	db DBTX
}

func NewMentorQuestionRepository(db DBTX) *MentorQuestionRepository {
	return &MentorQuestionRepository{db: db}
}

// mentorQuestionSelect lists a mentor's questions: both the current assignment and the recipient must match.
const mentorQuestionSelect = `
		SELECT q.id, q.intern_id, COALESCE(NULLIF(btrim(COALESCE(u.first_name, '') || ' ' || COALESCE(u.last_name, '')), ''), u.email), q.question, q.context,
		       q.status, q.escalation_level, q.answer, q.created_at, q.answered_at
		FROM mentor_questions q JOIN users u ON u.id = q.intern_id
		WHERE u.active AND q.buddy_id = $1 AND u.buddy_id = $1`

func scanMentorQuestion(row interface{ Scan(dest ...any) error }) (model.MentorQuestion, error) {
	var q model.MentorQuestion
	if err := row.Scan(&q.ID, &q.InternID, &q.InternName, &q.Question, &q.Context, &q.Status, &q.EscalationLevel,
		&q.Answer, &q.CreatedAt, &q.AnsweredAt); err != nil {
		return q, err
	}
	q.InternName, q.EscalatedAt = strings.TrimSpace(q.InternName), q.CreatedAt
	return q, nil
}

// ListForBuddy returns the buddy's questions, newest first; an empty status means any status.
func (r *MentorQuestionRepository) ListForBuddy(ctx context.Context, buddyID uuid.UUID, status string, limit int) ([]model.MentorQuestion, error) {
	query := `(` + mentorQuestionSelect + ` AND q.status='open' AND $2 IN ('','open'))
 UNION ALL (` + mentorQuestionSelect + ` AND q.status='answered' AND $2 IN ('','answered')
 ORDER BY q.created_at DESC LIMIT $3) ORDER BY created_at DESC`
	return r.list(ctx, query, buddyID, status, limit)
}

func (r *MentorQuestionRepository) OpenForContext(ctx context.Context, buddyID uuid.UUID, limit int) ([]model.MentorQuestion, error) {
	return r.list(ctx, mentorQuestionSelect+` AND q.status='open' ORDER BY q.created_at DESC LIMIT $2`, buddyID, limit)
}

func (r *MentorQuestionRepository) list(ctx context.Context, query string, args ...any) ([]model.MentorQuestion, error) {
	rows, err := r.db.QueryContext(ctx, query, args...)
	if err != nil {
		return nil, fmt.Errorf("list questions: %w", err)
	}
	defer rows.Close()
	out := []model.MentorQuestion{}
	for rows.Next() {
		q, err := scanMentorQuestion(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, q)
	}
	return out, rows.Err()
}

// GetForBuddy loads one question by id with the same access rule as ListForBuddy (no list limit applies).
func (r *MentorQuestionRepository) GetForBuddy(ctx context.Context, buddyID, id uuid.UUID) (model.MentorQuestion, error) {
	q, err := scanMentorQuestion(r.db.QueryRowContext(ctx, mentorQuestionSelect+` AND q.id = $2`, buddyID, id))
	if errors.Is(err, sql.ErrNoRows) {
		return model.MentorQuestion{}, ErrNotFound
	}
	return q, err
}

// MarkAnswered atomically moves a question to "answered". It returns false when
// the question was already answered (a concurrent answer won).
func (r *MentorQuestionRepository) MarkAnswered(ctx context.Context, id, buddyID uuid.UUID, answer string, at time.Time) (bool, error) {
	res, err := r.db.ExecContext(ctx, `WITH assigned AS (
 SELECT u.id FROM users u JOIN mentor_questions q ON q.intern_id=u.id
 WHERE q.id=$1 AND u.active AND u.buddy_id=$4 FOR SHARE OF u
 )
 UPDATE mentor_questions SET status='answered', answer=$2, answered_at=$3
 WHERE id=$1 AND status='open' AND buddy_id=$4 AND intern_id IN (SELECT id FROM assigned)`, id, answer, at, buddyID)
	if err != nil {
		return false, err
	}
	n, err := res.RowsAffected()
	if err != nil {
		return false, err
	}
	return n > 0, nil
}

// ListByIntern returns the intern's own questions, newest first.
func (r *MentorQuestionRepository) ListByIntern(ctx context.Context, internID uuid.UUID, limit int) ([]model.MentorQuestion, error) {
	rows, err := r.db.QueryContext(ctx, `
		SELECT q.id, q.intern_id, q.question, q.context, q.status, q.escalation_level, q.answer, q.created_at, q.answered_at,
            b.id, COALESCE(NULLIF(trim(concat_ws(' ',b.first_name,b.last_name)),''), b.email,'')
        FROM (
 SELECT * FROM mentor_questions WHERE intern_id=$1 AND status='open'
 UNION ALL (SELECT * FROM mentor_questions WHERE intern_id=$1 AND status='answered' ORDER BY created_at DESC LIMIT $2)
 ) q JOIN users u ON u.id=q.intern_id
        LEFT JOIN users b ON b.id=u.buddy_id AND b.active AND b.role='buddy'
          AND q.status='open' AND b.id IS DISTINCT FROM q.buddy_id
        ORDER BY q.created_at DESC`, internID, limit)
	if err != nil {
		return nil, fmt.Errorf("own questions: %w", err)
	}
	defer rows.Close()
	out := []model.MentorQuestion{}
	for rows.Next() {
		var q model.MentorQuestion
		if err := rows.Scan(&q.ID, &q.InternID, &q.Question, &q.Context, &q.Status, &q.EscalationLevel, &q.Answer, &q.CreatedAt, &q.AnsweredAt, &q.RedirectBuddyID, &q.RedirectBuddyName); err != nil {
			return nil, err
		}
		q.EscalatedAt = q.CreatedAt
		out = append(out, q)
	}
	return out, rows.Err()
}

// Redirect changes the recipient only while there is no answer to attribute.
func (r *MentorQuestionRepository) Redirect(ctx context.Context, intern, id, buddy uuid.UUID) (bool, error) {
	res, err := r.db.ExecContext(ctx, `UPDATE mentor_questions SET buddy_id=$3 WHERE id=$2 AND intern_id=$1 AND status='open' AND buddy_id IS DISTINCT FROM $3`, intern, id, buddy)
	if err != nil {
		return false, err
	}
	n, err := res.RowsAffected()
	return n == 1, err
}
