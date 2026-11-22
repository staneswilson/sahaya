package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestRunOnceFetchesPermittedFeedAndWritesRawAndLive(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{
			"records": [
				{"district": "Trichur", "level": "red", "hazard": "heavy rainfall"}
			]
		}`))
	}))
	defer srv.Close()

	tmp := t.TempDir()
	cfgPath := filepath.Join(tmp, "live_sources.json")
	cfg := []map[string]any{
		{
			"name":        "alerts",
			"source_name": "KSDMA Test",
			"source_url":  "https://sdma.kerala.gov.in",
			"feed_url":    srv.URL,
			"permitted":   true,
		},
	}
	rawCfg, _ := json.Marshal(cfg)
	if err := os.WriteFile(cfgPath, rawCfg, 0o644); err != nil {
		t.Fatal(err)
	}

	t.Setenv("LIVE_FEEDS_CONFIG", cfgPath)
	t.Setenv("MANIFEST_PATH", filepath.Join(tmp, "missing-manifest.toml"))
	t.Setenv("RAW_DATA_DIR", filepath.Join(tmp, "raw"))
	t.Setenv("LIVE_DATA_DIR", filepath.Join(tmp, "live"))
	t.Setenv("KERALA_ADMIN_JSON", "")
	t.Setenv("NEO4J_URI", "")
	t.Setenv("SAHAYA_API_URL", "")
	t.Setenv("LIVE_DATA_S3_URI", "")

	if err := runOnce(context.Background()); err != nil {
		t.Fatalf("runOnce failed: %v", err)
	}

	liveBytes, err := os.ReadFile(filepath.Join(tmp, "live", "alerts.json"))
	if err != nil {
		t.Fatalf("expected live/alerts.json: %v", err)
	}
	var parsed struct {
		FetchedAt string           `json:"fetched_at"`
		Records   []map[string]any `json:"records"`
	}
	if err := json.Unmarshal(liveBytes, &parsed); err != nil {
		t.Fatal(err)
	}
	if parsed.FetchedAt == "" || len(parsed.Records) != 1 || parsed.Records[0]["district"] != "Thrissur" {
		t.Fatalf("unexpected live/alerts.json: %s", string(liveBytes))
	}

	rawEntries, err := os.ReadDir(filepath.Join(tmp, "raw", "alerts"))
	if err != nil || len(rawEntries) != 1 {
		t.Fatalf("expected 1 raw snapshot, got %d err=%v", len(rawEntries), err)
	}
}
