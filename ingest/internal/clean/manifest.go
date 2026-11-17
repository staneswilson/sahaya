package clean

import (
	"strings"
)

// ManifestDoc represents one [[document]] entry parsed from data/manifest.toml.
type ManifestDoc struct {
	ID            string
	Title         string
	Publisher     string
	Lang          string
	URL           string
	PublishedDate string
	Hazards       []string
}

// ParseManifestTOML parses [[document]] blocks from data/manifest.toml using Go stdlib.
func ParseManifestTOML(raw string) []ManifestDoc {
	var docs []ManifestDoc
	var cur *ManifestDoc

	flush := func() {
		if cur != nil && cur.ID != "" {
			docs = append(docs, *cur)
		}
	}

	for _, rawLine := range strings.Split(raw, "\n") {
		line := strings.TrimSpace(rawLine)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		if line == "[[document]]" {
			flush()
			cur = &ManifestDoc{}
			continue
		}
		if cur == nil {
			continue
		}
		eq := strings.IndexByte(line, '=')
		if eq <= 0 {
			continue
		}
		key := strings.TrimSpace(line[:eq])
		val := strings.TrimSpace(line[eq+1:])
		switch key {
		case "id":
			cur.ID = unquoteTOMLString(val)
		case "title":
			cur.Title = unquoteTOMLString(val)
		case "publisher":
			cur.Publisher = unquoteTOMLString(val)
		case "lang":
			cur.Lang = unquoteTOMLString(val)
		case "url":
			cur.URL = unquoteTOMLString(val)
		case "published_date":
			cur.PublishedDate = unquoteTOMLString(val)
		case "hazards":
			cur.Hazards = parseTOMLStringArray(val)
		}
	}
	flush()
	return docs
}

func unquoteTOMLString(s string) string {
	s = strings.TrimSpace(s)
	if len(s) >= 2 && ((s[0] == '"' && s[len(s)-1] == '"') || (s[0] == '\'' && s[len(s)-1] == '\'')) {
		return s[1 : len(s)-1]
	}
	return s
}

func parseTOMLStringArray(s string) []string {
	s = strings.TrimSpace(s)
	if !strings.HasPrefix(s, "[") || !strings.HasSuffix(s, "]") {
		return nil
	}
	inner := strings.TrimSpace(s[1 : len(s)-1])
	if inner == "" {
		return nil
	}
	var out []string
	for _, part := range strings.Split(inner, ",") {
		item := unquoteTOMLString(part)
		if item != "" {
			out = append(out, item)
		}
	}
	return out
}
