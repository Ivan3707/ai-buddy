-- +goose Up
-- A NULL override normally inherits the original task deadline.
ALTER TABLE user_checklist_progress ADD COLUMN due_at_cleared boolean NOT NULL DEFAULT false;

-- +goose Down
ALTER TABLE user_checklist_progress DROP COLUMN due_at_cleared;
