package store

import (
	"context"
	"os"
	"path/filepath"
	"testing"
	"time"

	"sahaya/ingest/internal/clean"
)

func TestLocalWriterPreservesRawHistoryAndUpdatesLiveAtomically(t *testing.T) {
	tmp := t.TempDir()
	w := &LocalWriter{
		RawDir:  filepath.Join(tmp, "raw"),
		LiveDir: filepath.Join(tmp, "live"),
	}
	t1 := time.Date(2026, 7, 1, 6, 0, 0, 0, time.UTC)
	t2 := time.Date(2026, 7, 1, 7, 0, 0, 0, time.UTC)

	if err := w.WriteRaw(context.Background(), "alerts", t1, "json", []byte(`{"v":1}`)); err != nil {
		t.Fatal(err)
	}
	if err := w.WriteRaw(context.Background(), "alerts", t2, "json", []byte(`{"v":2}`)); err != nil {
		t.Fatal(err)
	}

	entries, err := os.ReadDir(filepath.Join(tmp, "raw", "alerts"))
	if err != nil || len(entries) != 2 {
		t.Fatalf("expected both raw snapshots preserved, got %d err=%v", len(entries), err)
	}

	feed := clean.LiveFeed{
		Source:    clean.SourceMeta{Name: "KSDMA", URL: "https://sdma.kerala.gov.in"},
		FetchedAt: t2.Format(time.RFC3339),
		Records:   []map[string]any{{"district": "Thrissur", "level": "red"}},
	}
	if err := w.WriteLive(context.Background(), "alerts", feed); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(tmp, "live", "alerts.json")); err != nil {
		t.Fatalf("expected live/alerts.json to exist: %v", err)
	}
}

func TestLocalWriterRemembersRawDigestOutsideTheSnapshotDir(t *testing.T) {
	tmp := t.TempDir()
	w := &LocalWriter{RawDir: filepath.Join(tmp, "raw"), LiveDir: filepath.Join(tmp, "live")}
	ctx := context.Background()

	last, err := w.LastRawDigest(ctx, "doc_x")
	if err != nil || last != "" {
		t.Fatalf("expected no digest yet, got %q err=%v", last, err)
	}
	digest := RawDigest([]byte("same bytes"))
	if err := w.RecordRawDigest(ctx, "doc_x", digest); err != nil {
		t.Fatal(err)
	}
	if last, _ := w.LastRawDigest(ctx, "doc_x"); last != digest {
		t.Fatalf("digest not persisted: %q", last)
	}
	if RawDigest([]byte("same bytes")) != digest || RawDigest([]byte("other")) == digest {
		t.Fatal("RawDigest must be deterministic and content-sensitive")
	}
	// Digests live under raw/.digests so snapshot directories hold only snapshots.
	if _, err := os.Stat(filepath.Join(tmp, "raw", "doc_x")); !os.IsNotExist(err) {
		t.Fatalf("digest must not create a snapshot dir, stat err=%v", err)
	}
}
