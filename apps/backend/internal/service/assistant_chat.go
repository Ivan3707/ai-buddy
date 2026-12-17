package service

import (
	"bufio"
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/google/uuid"
	"github.com/nvkmaksim/ai-buddy/backend/internal/repository"
)

// ---------------------------------------------------------------- conversations

// StartTurn checks the conversation owner, creates one when needed and returns prior turns.
func (s *AssistantService) StartTurn(ctx context.Context, userID uuid.UUID, conversationID *uuid.UUID) (uuid.UUID, []ChatTurn, error) {
	id, err := s.conversation(ctx, userID, conversationID)
	if err != nil {
		return uuid.Nil, nil, err
	}
	historyRows, err := repository.NewAssistantRepository(s.db).History(ctx, id, historyTurns)
	if err != nil {
		return uuid.Nil, nil, err
	}
	// Keep a contiguous suffix. Never send an orphaned answer at the cutoff.
	const maxHistoryRunes = 16000
	left, start := maxHistoryRunes, len(historyRows)
	for start > 0 {
		t := &historyRows[start-1]
		t.Content = truncate(t.Content, 8000)
		size := utf8.RuneCountInString(t.Content)
		if size > left {
			break
		}
		left -= size
		start--
	}
	history := []ChatTurn{}
	for _, t := range historyRows[start:] {
		if strings.TrimSpace(t.Content) == "" || (len(history) == 0 && t.Role != "user") {
			continue
		}
		history = append(history, t)
	}
	return id, history, nil
}

// conversation returns the given conversation if it belongs to the user, or the user's latest/new one when nil.
func (s *AssistantService) conversation(ctx context.Context, userID uuid.UUID, requested *uuid.UUID) (uuid.UUID, error) {
	return repository.NewAssistantRepository(s.db).Conversation(ctx, userID, requested)
}

func (s *AssistantService) latestConversation(ctx context.Context, userID uuid.UUID) (*uuid.UUID, error) {
	return repository.NewAssistantRepository(s.db).LatestConversation(ctx, userID)
}

// BriefConversation puts the proactive brief into the user's latest conversation (or a new one), so the chat
// that follows continues it.
func (s *AssistantService) BriefConversation(ctx context.Context, userID uuid.UUID) (uuid.UUID, error) {
	latest, err := s.latestConversation(ctx, userID)
	if err != nil {
		return uuid.Nil, err
	}
	if latest != nil {
		return *latest, nil
	}
	return s.conversation(ctx, userID, nil)
}

// Emit writes one SSE event to the client.
type Emit func(event string, data []byte) error

// Relay calls an AI streaming endpoint and re-emits its events. The first event is `meta`; an AI `action`
// (ActionProposal) is stored as a PendingAction and emitted as {"action": PendingAction}. The assistant message is
// stored when the stream ends, even if the client went away.
func (s *AssistantService) Relay(ctx context.Context, userID, conversationID uuid.UUID, question, path string, payload any, emit Emit) error {
	// A reassignment during context assembly invalidates this conversation.
	if _, err := s.conversation(ctx, userID, &conversationID); err != nil {
		_ = emit("error", []byte(`{"code":"internal","message":"Диалог недоступен. Начните новый диалог."}`))
		return err
	}
	messageID := uuid.New()
	meta, _ := json.Marshal(map[string]string{"conversation_id": conversationID.String(), "message_id": messageID.String()})
	if err := emit("meta", meta); err != nil {
		return err
	}
	// Serialize each delivery with the reassignment trigger. Never keep
	// the conversation locked while waiting for the next AI event.
	var writeErr error
	deliver := func(event string, data []byte) error {
		if writeErr != nil {
			return writeErr
		}
		ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
		defer cancel()
		err := withTransaction(ctx, s.db, func(tx *sql.Tx) error {
			if err := repository.NewAssistantRepository(tx).LockConversation(ctx, userID, conversationID); err != nil {
				return err
			}
			writeErr = emit(event, data)
			return nil
		})
		if err != nil {
			_ = emit("error", []byte(`{"code":"internal","message":"Диалог недоступен. Начните новый диалог."}`))
			return err
		}
		return writeErr
	}
	started := time.Now()
	var text strings.Builder
	var sources json.RawMessage
	var proposal, done, form []byte
	var finish *string
	status := "ok"
	var failure []byte

	body, _ := json.Marshal(payload)
	streamCtx, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	req, err := http.NewRequestWithContext(streamCtx, http.MethodPost, s.aiURL+path, bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "text/event-stream")
	resp, err := s.stream.Do(req)
	if err == nil && resp.StatusCode != http.StatusOK {
		resp.Body.Close()
		err = fmt.Errorf("AI HTTP %d", resp.StatusCode)
	}
	if err != nil {
		status = "ai_unavailable"
		errData, _ := json.Marshal(map[string]string{"code": "ai_unavailable", "message": "AI-сервис недоступен. Попробуй ещё раз чуть позже."})
		failure = errData
	} else {
		defer resp.Body.Close()
		scanner := bufio.NewScanner(resp.Body)
		scanner.Buffer(make([]byte, 64*1024), 1024*1024)
		event := ""
		for done == nil && failure == nil && scanner.Scan() {
			line := scanner.Text()
			switch {
			case strings.HasPrefix(line, "event:"):
				event = strings.TrimSpace(line[len("event:"):])
			case strings.HasPrefix(line, "data:"):
				data := []byte(strings.TrimSpace(line[len("data:"):]))
				switch event {
				case "delta":
					var d struct {
						Text string `json:"text"`
					}
					if json.Unmarshal(data, &d) == nil {
						text.WriteString(d.Text)
					}
				case "sources":
					var d struct {
						Sources json.RawMessage `json:"sources"`
					}
					if json.Unmarshal(data, &d) == nil {
						sources = d.Sources
					}
				case "done":
					done = data
					var d struct {
						FinishReason string `json:"finish_reason"`
					}
					if json.Unmarshal(data, &d) == nil && d.FinishReason != "" {
						finish = &d.FinishReason
					}
					continue
				case "error":
					failure = data
					status = "ai_error"
					continue
				case "action":
					proposal = data
					continue
				case "form":
					form = data
					continue
				}
				if err := deliver(event, data); err != nil {
					if writeErr == nil {
						return err
					}
					status = "client_gone"
				}
			}
		}
		if done == nil && failure == nil {
			status = "stream_broken"
			failure = []byte(`{"code":"timeout","message":"Ответ прервался. Попробуй ещё раз."}`)
		}
	}
	// A short transaction after generation keeps a retry from duplicating the question
	// or leaving a pending action without a corresponding chat message.
	saveCtx, cancelSave := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancelSave()
	var action PendingAction
	err = withTransaction(saveCtx, s.db, func(tx *sql.Tx) error {
		repo := repository.NewAssistantRepository(tx)
		if err := repo.LockConversation(saveCtx, userID, conversationID); err != nil {
			return err
		}
		var actionID *uuid.UUID
		if proposal != nil && done != nil {
			a, err := storeProposal(saveCtx, repo, userID, proposal)
			// An invalid optional suggestion may accompany a valid standalone answer.
			if err != nil && !(err == ErrActionInvalid && finish != nil && *finish == "answered") {
				return err
			}
			if err == nil {
				action = a
				actionID = &action.ID
			}
		}
		reason := "error"
		if finish != nil {
			switch *finish {
			case "answered":
				if strings.TrimSpace(text.String()) != "" {
					reason = *finish
				}
			case "action_proposed":
				if actionID == nil {
					return ErrActionInvalid
				}
				reason = *finish
			case "form_shown", "no_answer":
				reason = *finish
			}
		}
		if question != "" {
			if err := repo.AddUserMessage(saveCtx, conversationID, question, reason); err != nil {
				return err
			}
		}
		if done != nil {
			// Only request forms have a stable submission key and a receipt.
			var event struct {
				Form json.RawMessage `json:"form"`
			}
			if form != nil && actionID == nil && reason == "form_shown" {
				if err := json.Unmarshal(form, &event); err != nil {
					return err
				}
				var spec struct {
					Type string `json:"type"`
				}
				if err := json.Unmarshal(event.Form, &spec); err != nil {
					return err
				}
				if spec.Type != "leave_request" && spec.Type != "access_request" {
					event.Form = nil
				}
			}
			if err := repo.AddAssistantMessage(saveCtx, messageID, conversationID, truncate(text.String(), 16000), sources, event.Form, actionID, finish); err != nil {
				return err
			}
		}
		return repo.TouchConversation(saveCtx, conversationID)
	})
	if err != nil {
		log.Printf("assistant: store chat turn failed: %v", err)
		_ = emit("error", []byte(`{"code":"internal","message":"Не удалось сохранить ответ. Проверьте историю и повторите вопрос."}`))
		return err
	}
	log.Printf("assistant: path=%s conversation=%s status=%s latency_ms=%d action=%t", path, conversationID, status, time.Since(started).Milliseconds(), action.ID != uuid.Nil)
	if failure != nil {
		return deliver("error", failure)
	}
	if action.ID != uuid.Nil {
		data, _ := json.Marshal(map[string]PendingAction{"action": action})
		if err := deliver("action", data); err != nil {
			return err
		}
	}
	if form != nil {
		if err := deliver("form", form); err != nil {
			return err
		}
	}
	return deliver("done", done)
}

func nullJSON(raw json.RawMessage) any {
	if len(raw) == 0 {
		return nil
	}
	return []byte(raw)
}

func truncate(s string, runes int) string {
	r := []rune(s)
	if len(r) <= runes {
		return s
	}
	return string(r[:runes])
}

func storeProposal(ctx context.Context, repo *repository.AssistantRepository, userID uuid.UUID, data []byte) (PendingAction, error) {
	var in struct {
		Proposal struct {
			Type    string          `json:"type"`
			Params  json.RawMessage `json:"params"`
			Summary string          `json:"summary"`
		} `json:"proposal"`
	}
	if err := json.Unmarshal(data, &in); err != nil {
		return PendingAction{}, err
	}
	p := in.Proposal
	if _, err := validateParams(p.Type, p.Params); err != nil {
		return PendingAction{}, err
	}
	if _, err := actionRecipient(ctx, repo, userID, p.Type); err != nil {
		return PendingAction{}, err
	}
	return repo.StoreProposal(ctx, userID, p.Type, p.Params, truncate(p.Summary, 500))
}

// ---------------------------------------------------------------- history and feedback

func (s *AssistantService) Messages(ctx context.Context, userID uuid.UUID, conversationID *uuid.UUID) (*uuid.UUID, []ChatMessage, error) {
	if conversationID == nil {
		latest, err := s.latestConversation(ctx, userID)
		if err != nil || latest == nil {
			return nil, []ChatMessage{}, err
		}
		conversationID = latest
	} else if _, err := s.conversation(ctx, userID, conversationID); err != nil {
		return nil, nil, err
	}
	out, err := repository.NewAssistantRepository(s.db).Messages(ctx, *conversationID)
	return conversationID, out, err
}

func (s *AssistantService) Feedback(ctx context.Context, userID, messageID uuid.UUID, rating, comment string) error {
	if rating != "up" && rating != "down" {
		return ErrActionInvalid
	}
	comment = strings.TrimSpace(comment)
	if r := []rune(comment); len(r) > 1000 {
		comment = string(r[:1000])
	}
	if rating != "down" {
		comment = ""
	}
	return repository.NewAssistantRepository(s.db).SetFeedback(ctx, userID, messageID, rating, comment)
}
