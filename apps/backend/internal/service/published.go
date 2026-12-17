package service

import (
	"encoding/json"
	"os"
	"strings"

	"github.com/nvkmaksim/ai-buddy/backend/internal/repository"
)

// UsePublishedMarkdown selects the local publication as the authoritative
// reader. Never mix a remote source's permissions with the demo wiki.
func (s *AssistantService) UsePublishedMarkdown(dir, wikiURL string) {
	s.markdownDir = dir
	s.wikiURL = strings.TrimRight(wikiURL, "/")
}

// Read the current edition on every request, including its publication flag.
// The demo format is flat key:value front matter followed by ## sections.
func (s *AssistantService) publishedDoc(id string) (json.RawMessage, error) {
	root, err := os.OpenRoot(s.markdownDir)
	if err != nil {
		return nil, repository.ErrNotFound
	}
	defer root.Close()
	data, err := root.ReadFile(id + ".md")
	if err != nil {
		return nil, repository.ErrNotFound
	}
	raw, ok := strings.CutPrefix(strings.ReplaceAll(string(data), "\r\n", "\n"), "---\n")
	header, body, found := strings.Cut(raw, "\n---\n")
	if !ok || !found {
		return nil, repository.ErrNotFound
	}
	meta := map[string]string{}
	for line := range strings.SplitSeq(header, "\n") {
		key, value, _ := strings.Cut(line, ":")
		meta[strings.TrimSpace(key)] = strings.TrimSpace(value)
	}
	if meta["id"] != id || meta["visibility"] != "public" || meta["title"] == "" || meta["updated"] == "" {
		return nil, repository.ErrNotFound
	}
	var sections []map[string]string
	heading := ""
	for i, part := range strings.Split("\n"+body, "\n## ") {
		if i > 0 {
			heading, part, _ = strings.Cut(part, "\n")
		}
		if text := strings.TrimSpace(part); text != "" {
			sections = append(sections, map[string]string{"heading": strings.TrimSpace(heading), "text": text})
		}
	}
	if len(sections) == 0 {
		return nil, repository.ErrNotFound
	}
	return json.Marshal(map[string]any{"id": id, "title": meta["title"], "url": s.wikiURL + "/" + id + ".html", "updated": meta["updated"], "sections": sections})
}
