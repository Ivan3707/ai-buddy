-- +goose Up
ALTER TABLE chat_messages ADD COLUMN form jsonb;

-- +goose Down
ALTER TABLE chat_messages DROP COLUMN form;
