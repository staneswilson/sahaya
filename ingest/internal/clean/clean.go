package clean

import (
	"encoding/json"
	"fmt"
	"html"
	"regexp"
	"strings"
)

var (
	scriptStyleRe = regexp.MustCompile(`(?is)<(script|style)[^>]*>.*?</(script|style)>`)
	tagRe         = regexp.MustCompile(`(?s)<[^>]+>`)
	spaceRe       = regexp.MustCompile(`[ \t\r\f\v]+`)
	multiNLRe     = regexp.MustCompile(`\n{3,}`)
)

var districtAliases = map[string]string{
	"thiruvananthapuram": "Thiruvananthapuram",
	"trivandrum":         "Thiruvananthapuram",
	"tvm":                "Thiruvananthapuram",
	"kollam":             "Kollam",
	"quilon":             "Kollam",
	"pathanamthitta":     "Pathanamthitta",
	"alappuzha":          "Alappuzha",
	"alleppey":           "Alappuzha",
	"kottayam":           "Kottayam",
	"idukki":             "Idukki",
	"ernakulam":          "Ernakulam",
	"cochin":             "Ernakulam",
	"kochi":              "Ernakulam",
	"thrissur":           "Thrissur",
	"trichur":            "Thrissur",
	"palakkad":           "Palakkad",
	"palghat":            "Palakkad",
	"malappuram":         "Malappuram",
	"kozhikode":          "Kozhikode",
	"calicut":            "Kozhikode",
	"wayanad":            "Wayanad",
	"wynad":              "Wayanad",
	"kannur":             "Kannur",
	"cannanore":          "Kannur",
	"kasaragod":          "Kasaragod",
	"kasargod":           "Kasaragod",
	"kasaragode":         "Kasaragod",
}

var validLevels = map[string]bool{
	"green":  true,
	"yellow": true,
	"orange": true,
	"red":    true,
}

// NormaliseDistrict maps aliases (e.g. "Trichur", "Ernakulam District") to canonical names.
func NormaliseDistrict(raw string) (string, bool) {
	key := strings.ToLower(strings.TrimSpace(raw))
	key = strings.TrimSpace(strings.TrimSuffix(key, "district"))
	canon, ok := districtAliases[key]
	return canon, ok
}

// NormaliseAlertLevel validates official IMD/KSDMA colour levels.
func NormaliseAlertLevel(raw string) (string, bool) {
	lvl := strings.ToLower(strings.TrimSpace(raw))
	lvl = strings.TrimSuffix(lvl, " alert")
	lvl = strings.TrimSpace(lvl)
	return lvl, validLevels[lvl]
}

// StripHTML removes scripts/styles/tags and collapses extraneous whitespace.
func StripHTML(raw string) string {
	noScripts := scriptStyleRe.ReplaceAllString(raw, " ")
	noTags := tagRe.ReplaceAllString(noScripts, "\n")
	unescaped := html.UnescapeString(noTags)
	lines := strings.Split(unescaped, "\n")
	var cleaned []string
	for _, line := range lines {
		line = strings.TrimSpace(spaceRe.ReplaceAllString(line, " "))
		if line != "" {
			cleaned = append(cleaned, line)
		}
	}
	return multiNLRe.ReplaceAllString(strings.Join(cleaned, "\n"), "\n\n")
}

// SourceMeta describes the official origin of a feed.
type SourceMeta struct {
	Name string `json:"name"`
	URL  string `json:"url"`
}

// LiveFeed matches mcp_servers/common/cache.py's JSON contract.
type LiveFeed struct {
	Source    SourceMeta       `json:"source"`
	FetchedAt string           `json:"fetched_at"`
	Records   []map[string]any `json:"records"`
}

// ParseAlertsFeed normalises an official JSON alert feed, dropping invalid districts/levels.
func ParseAlertsFeed(raw []byte, defaultSource SourceMeta, fetchedAt string) (LiveFeed, error) {
	var in struct {
		Source  *SourceMeta      `json:"source"`
		Records []map[string]any `json:"records"`
	}
	if err := json.Unmarshal(raw, &in); err != nil {
		return LiveFeed{}, fmt.Errorf("parse alerts json: %w", err)
	}
	src := defaultSource
	if in.Source != nil && in.Source.URL != "" {
		src = *in.Source
	}

	var out []map[string]any
	for _, r := range in.Records {
		distRaw, _ := r["district"].(string)
		lvlRaw, _ := r["level"].(string)
		dist, okD := NormaliseDistrict(distRaw)
		lvl, okL := NormaliseAlertLevel(lvlRaw)
		if !okD || !okL {
			continue
		}
		rec := cloneMap(r)
		rec["district"] = dist
		rec["level"] = lvl
		out = append(out, rec)
	}
	if out == nil {
		out = []map[string]any{}
	}
	return LiveFeed{Source: src, FetchedAt: fetchedAt, Records: out}, nil
}

// ParseReliefCampsFeed normalises a JSON camp list, canonicalising district names.
func ParseReliefCampsFeed(raw []byte, defaultSource SourceMeta, fetchedAt string) (LiveFeed, error) {
	var in struct {
		Source  *SourceMeta      `json:"source"`
		Records []map[string]any `json:"records"`
	}
	if err := json.Unmarshal(raw, &in); err != nil {
		return LiveFeed{}, fmt.Errorf("parse camps json: %w", err)
	}
	src := defaultSource
	if in.Source != nil && in.Source.URL != "" {
		src = *in.Source
	}

	var out []map[string]any
	for _, r := range in.Records {
		name, _ := r["name"].(string)
		distRaw, _ := r["district"].(string)
		dist, ok := NormaliseDistrict(distRaw)
		if strings.TrimSpace(name) == "" || !ok {
			continue
		}
		rec := cloneMap(r)
		rec["name"] = strings.TrimSpace(name)
		rec["district"] = dist
		out = append(out, rec)
	}
	if out == nil {
		out = []map[string]any{}
	}
	return LiveFeed{Source: src, FetchedAt: fetchedAt, Records: out}, nil
}

// ParseRiverLevelsFeed normalises CWC river level JSON records.
func ParseRiverLevelsFeed(raw []byte, defaultSource SourceMeta, fetchedAt string) (LiveFeed, error) {
	var in struct {
		Source  *SourceMeta      `json:"source"`
		Records []map[string]any `json:"records"`
	}
	if err := json.Unmarshal(raw, &in); err != nil {
		return LiveFeed{}, fmt.Errorf("parse river levels json: %w", err)
	}
	src := defaultSource
	if in.Source != nil && in.Source.URL != "" {
		src = *in.Source
	}

	var out []map[string]any
	for _, r := range in.Records {
		station, _ := r["station"].(string)
		if strings.TrimSpace(station) == "" {
			continue
		}
		if _, hasLevel := r["level_m"].(float64); !hasLevel {
			continue
		}
		rec := cloneMap(r)
		rec["station"] = strings.TrimSpace(station)
		if distRaw, ok := r["district"].(string); ok {
			if dist, valid := NormaliseDistrict(distRaw); valid {
				rec["district"] = dist
			}
		}
		out = append(out, rec)
	}
	if out == nil {
		out = []map[string]any{}
	}
	return LiveFeed{Source: src, FetchedAt: fetchedAt, Records: out}, nil
}

func cloneMap(src map[string]any) map[string]any {
	dst := make(map[string]any, len(src))
	for k, v := range src {
		dst[k] = v
	}
	return dst
}
