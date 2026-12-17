-- +goose Up
-- Existing clients and chat proposals have no form key.
ALTER TABLE assistant_actions ADD COLUMN form_key text,
    ADD CONSTRAINT assistant_actions_user_form_key UNIQUE(user_id, form_key);

-- +goose Down
ALTER TABLE assistant_actions DROP COLUMN form_key;
