-- +goose Up
-- Staff prompts include the entire assigned cohort even for general questions.
-- After losing access, no earlier reply can safely be used as fresh context.
ALTER TABLE chat_conversations ADD COLUMN scope_revoked boolean NOT NULL DEFAULT false;

-- The previous schema did not record the role or team at generation time.
-- A former supervisor can now be an intern. Keep unverified legacy replies
-- in storage, but never replay them under today's permissions. Pure local
-- hints and mentor messages did not include model-generated team summaries.
UPDATE chat_conversations c SET scope_revoked=true
WHERE EXISTS (
    SELECT 1 FROM chat_messages m
    WHERE m.conversation_id=c.id AND m.role='assistant'
      AND COALESCE(m.finish_reason,'') NOT IN ('hint','mentor_answer')
);

-- +goose StatementBegin
CREATE FUNCTION revoke_staff_chat_scope() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.role IN ('buddy', 'teamlead') AND
       (NEW.role IS DISTINCT FROM OLD.role OR NOT NEW.active OR NEW.team IS DISTINCT FROM OLD.team) THEN
        UPDATE chat_conversations SET scope_revoked=true WHERE user_id=OLD.id AND NOT scope_revoked;
    END IF;
    IF OLD.role='intern' THEN
        IF OLD.buddy_id IS DISTINCT FROM NEW.buddy_id OR NEW.role <> OLD.role OR NOT NEW.active THEN
            UPDATE chat_conversations SET scope_revoked=true WHERE user_id=OLD.buddy_id AND NOT scope_revoked;
        END IF;
        IF OLD.teamlead_id IS DISTINCT FROM NEW.teamlead_id OR NEW.role <> OLD.role OR NOT NEW.active THEN
            UPDATE chat_conversations SET scope_revoked=true WHERE user_id=OLD.teamlead_id AND NOT scope_revoked;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
-- +goose StatementEnd
CREATE TRIGGER staff_chat_scope AFTER UPDATE OF role,team,buddy_id,teamlead_id,active ON users
FOR EACH ROW WHEN (OLD.active) EXECUTE FUNCTION revoke_staff_chat_scope();

-- +goose Down
DROP TRIGGER staff_chat_scope ON users;
DROP FUNCTION revoke_staff_chat_scope();
ALTER TABLE chat_conversations DROP COLUMN scope_revoked;
