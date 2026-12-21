package store

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"sahaya/ingest/internal/clean"
)

func TestAPIWriterRoundTrip(t *testing.T) {
	var lastDigest string
	var liveBody map[string]any
	var rawQuery string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Sahaya-Ingest-Secret") != "sec" {
			w.WriteHeader(http.StatusForbidden)
			return
		}
		switch {
		case r.Method == http.MethodGet && r.URL.Path == "/internal/raw/doc_x/digest":
			_ = json.NewEncoder(w).Encode(map[string]string{"digest": lastDigest})
		case r.Method == http.MethodPost && r.URL.Path == "/internal/raw/doc_x":
			body, _ := io.ReadAll(r.Body)
			lastDigest = RawDigest(body)
			rawQuery = r.URL.RawQuery
		case r.Method == http.MethodPut && r.URL.Path == "/internal/live/alerts":
			_ = json.NewDecoder(r.Body).Decode(&liveBody)
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer srv.Close()

	ctx := context.Background()
	w := &APIWriter{BaseURL: srv.URL + "/", Secret: "sec"}

	if d, err := w.LastRawDigest(ctx, "doc_x"); err != nil || d != "" {
		t.Fatalf("expected empty digest, got %q err=%v", d, err)
	}
	ts := time.Date(2026, 7, 1, 6, 0, 0, 0, time.UTC)
	if err := w.WriteRaw(ctx, "doc_x", ts, ".pdf", []byte("%PDF-1.7")); err != nil {
		t.Fatal(err)
	}
	if rawQuery != "ext=pdf&fetched_at=2026-07-01T06%3A00%3A00Z" {
		t.Fatalf("unexpected raw query %q", rawQuery)
	}
	if d, _ := w.LastRawDigest(ctx, "doc_x"); d != RawDigest([]byte("%PDF-1.7")) {
		t.Fatalf("digest not returned after upload: %q", d)
	}
	if err := w.WriteLive(ctx, "alerts", clean.LiveFeed{
		Source:    clean.SourceMeta{Name: "KSDMA", URL: "https://sdma.kerala.gov.in"},
		FetchedAt: ts.Format(time.RFC3339),
		Records:   []map[string]any{{"district": "Thrissur", "level": "red"}},
	}); err != nil {
		t.Fatal(err)
	}
	if liveBody["fetched_at"] != "2026-07-01T06:00:00Z" {
		t.Fatalf("live feed not sent as expected: %v", liveBody)
	}

	bad := &APIWriter{BaseURL: srv.URL, Secret: "wrong"}
	if err := bad.WriteLive(ctx, "alerts", clean.LiveFeed{}); err == nil {
		t.Fatal("expected an error for a rejected secret")
	}
}
