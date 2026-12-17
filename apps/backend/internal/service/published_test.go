package service

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"github.com/nvkmaksim/ai-buddy/backend/internal/repository"
)

func TestPublishedMarkdownWithoutAI(t *testing.T) {
	dir := t.TempDir()
	s := NewAssistantService(nil, "http://127.0.0.1:1")
	s.UsePublishedMarkdown(dir, "http://web/wiki/")
	for _, visibility := range []string{"public", "private", ""} {
		raw := "---\nid: leave\nvisibility: " + visibility + "\ntitle: Отпуск\nupdated: 2026-09-01\n---\n## Срок\nЗавтра\n"
		if err := os.WriteFile(filepath.Join(dir, "leave.md"), []byte(raw), 0600); err != nil {
			t.Fatal(err)
		}
		doc, err := s.KBDoc(t.Context(), "leave")
		if visibility != "public" {
			if err != repository.ErrNotFound || doc != nil {
				t.Fatal("unpublished article exposed", err)
			}
			continue
		}
		var d struct {
			Title, URL, Updated string
			Sections            []struct{ Heading, Text string }
		}
		if err != nil || json.Unmarshal(doc, &d) != nil || d.Title != "Отпуск" || d.URL != "http://web/wiki/leave.html" || d.Updated != "2026-09-01" || len(d.Sections) != 1 || d.Sections[0].Heading != "Срок" || d.Sections[0].Text != "Завтра" {
			t.Fatal(string(doc), err)
		}
	}
	for _, id := range []string{"missing", "../leave", "LEAVE"} {
		if _, err := s.KBDoc(t.Context(), id); err != repository.ErrNotFound {
			t.Fatal(id, err)
		}
	}
}
