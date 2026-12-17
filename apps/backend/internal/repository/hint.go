package repository

import (
	"context"
	"database/sql"
	"errors"
	"github.com/google/uuid"
	"time"
)

type Hint struct {
	ID        uuid.UUID  `json:"id"`
	ItemID    uuid.UUID  `json:"item_id"`
	Text      string     `json:"text"`
	ReadAt    *time.Time `json:"read_at"`
	CreatedAt time.Time  `json:"created_at"`
}
type HintRepository struct{ db *sql.DB }

func NewHintRepository(db *sql.DB) *HintRepository { return &HintRepository{db} }
func (r *HintRepository) OfferDue(ctx context.Context, text string, lead *uuid.UUID) error {
	_, err := r.db.ExecContext(ctx, `INSERT INTO task_hints(progress_id,text,status)
 SELECT p.id,$1,'ready' FROM user_checklist_progress p JOIN checklist_items i ON i.id=p.checklist_item_id
 JOIN users u ON u.id=p.user_id AND u.active AND ($2::uuid IS NULL OR u.teamlead_id=$2)
 WHERE p.status='active' AND p.hidden_at IS NULL AND p.activated_at IS NOT NULL
 AND p.activated_at + COALESCE(p.estimated_minutes_override,i.estimated_minutes) * interval '1 minute' < now()
 AND NOT EXISTS (SELECT 1 FROM task_hints WHERE progress_id=p.id AND status='ready')
 ON CONFLICT(progress_id) DO UPDATE SET text=EXCLUDED.text,status='ready'
 WHERE task_hints.status IN ('pending','processing')`, text, lead)
	return err
}

func (r *HintRepository) List(ctx context.Context, userID uuid.UUID) ([]Hint, error) {
	rows, err := r.db.QueryContext(ctx, `SELECT h.id,p.checklist_item_id,h.text,h.read_at,h.created_at FROM task_hints h
 JOIN user_checklist_progress p ON p.id=h.progress_id WHERE p.user_id=$1 AND h.status='ready' AND p.status='active' AND p.hidden_at IS NULL ORDER BY h.created_at,h.id`, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]Hint, 0)
	for rows.Next() {
		var h Hint
		var read sql.NullTime
		if err = rows.Scan(&h.ID, &h.ItemID, &h.Text, &read, &h.CreatedAt); err != nil {
			return nil, err
		}
		if read.Valid {
			h.ReadAt = &read.Time
		}
		out = append(out, h)
	}
	return out, rows.Err()
}
func (r *HintRepository) GetByItem(ctx context.Context, userID, itemID uuid.UUID) (*Hint, error) {
	var h Hint
	var read sql.NullTime
	err := r.db.QueryRowContext(ctx, `SELECT h.id,p.checklist_item_id,h.text,h.read_at,h.created_at FROM task_hints h
 JOIN user_checklist_progress p ON p.id=h.progress_id WHERE p.user_id=$1 AND p.checklist_item_id=$2 AND h.status='ready' AND p.status='active' AND p.hidden_at IS NULL`, userID, itemID).Scan(&h.ID, &h.ItemID, &h.Text, &read, &h.CreatedAt)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, ErrNotFound
	}
	if err != nil {
		return nil, err
	}
	if read.Valid {
		h.ReadAt = &read.Time
	}
	return &h, nil
}
func (r *HintRepository) MarkRead(ctx context.Context, userID, hintID uuid.UUID) error {
	result, err := r.db.ExecContext(ctx, `UPDATE task_hints h SET read_at=COALESCE(read_at,now()) FROM user_checklist_progress p
 WHERE h.id=$1 AND p.id=h.progress_id AND p.user_id=$2 AND h.status='ready' AND p.status='active' AND p.hidden_at IS NULL`, hintID, userID)
	if err != nil {
		return err
	}
	n, err := result.RowsAffected()
	if err != nil {
		return err
	}
	if n == 0 {
		return ErrNotFound
	}
	return nil
}
