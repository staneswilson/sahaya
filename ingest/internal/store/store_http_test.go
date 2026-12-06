package store

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"sahaya/ingest/internal/clean"
)

func TestS3WriterSignsAndUploadsRawAndLive(t *testing.T) {
	var paths []string
	var auths []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		paths = append(paths, r.Method+":"+r.URL.Path)
		auths = append(auths, r.Header.Get("Authorization"))
		if r.Header.Get("x-amz-content-sha256") == "" {
			t.Fatalf("missing x-amz-content-sha256")
		}
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	bucket, prefix, err := ParseS3URI("s3://my-bucket/live")
	if err != nil || bucket != "my-bucket" || prefix != "live" {
		t.Fatalf("ParseS3URI failed: %v", err)
	}

	w := &S3Writer{
		Bucket:    bucket,
		Prefix:    prefix,
		Region:    "ap-south-1",
		AccessKey: "AKIAIOSFODNN7EXAMPLE",
		SecretKey: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
		Session:   "tok",
		Endpoint:  srv.URL,
	}
	ts := time.Date(2026, 7, 1, 6, 0, 0, 0, time.UTC)
	if err := w.WriteRaw(context.Background(), "alerts", ts, "json", []byte(`{}`)); err != nil {
		t.Fatal(err)
	}
	if err := w.WriteLive(context.Background(), "alerts", clean.LiveFeed{
		Source:    clean.SourceMeta{Name: "KSDMA", URL: "https://sdma.kerala.gov.in"},
		FetchedAt: ts.Format(time.RFC3339),
		Records:   []map[string]any{},
	}); err != nil {
		t.Fatal(err)
	}

	if len(paths) != 2 || paths[0] != "PUT:/my-bucket/raw/alerts/20260701T060000Z.json" || paths[1] != "PUT:/my-bucket/live/alerts.json" {
		t.Fatalf("unexpected S3 paths: %v", paths)
	}
	for _, a := range auths {
		if !strings.HasPrefix(a, "AWS4-HMAC-SHA256 ") {
			t.Fatalf("missing SigV4 header: %q", a)
		}
	}
}

func TestNeo4jClientEnsureSchemaSeedVillagesAndSync(t *testing.T) {
	var statements []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !strings.HasPrefix(r.Header.Get("Authorization"), "Basic ") {
			t.Fatalf("missing Basic auth header")
		}
		raw, _ := io.ReadAll(r.Body)
		var body struct {
			Statement string `json:"statement"`
		}
		_ = json.Unmarshal(raw, &body)
		statements = append(statements, body.Statement)
		_, _ = w.Write([]byte(`{"data":{}}`))
	}))
	defer srv.Close()

	neo := &Neo4jClient{BaseURL: srv.URL, User: "neo4j", Password: "pw"}
	ctx := context.Background()
	if err := neo.EnsureSchema(ctx); err != nil {
		t.Fatal(err)
	}
	if err := neo.SeedAdminTopology(ctx, []AdminDistrict{
		{
			Name:          "Thrissur",
			Taluks:        []string{"Chalakudy"},
			TalukVillages: map[string][]string{"Chalakudy": {"Pariyaram"}},
		},
	}); err != nil {
		t.Fatal(err)
	}
	if err := neo.SyncDocuments(ctx, []DocumentPayload{
		{
			DocID:       "doc-1",
			Title:       "Flood Do's",
			Publisher:   "KSDMA",
			Lang:        "en",
			SourceURL:   "https://sdma.kerala.gov.in",
			RetrievedAt: "2026-07-01T06:00:00Z",
			Hazards:     []string{"flood"},
		},
	}); err != nil {
		t.Fatal(err)
	}
	if err := neo.SyncAlerts(ctx, clean.LiveFeed{
		Source:    clean.SourceMeta{Name: "KSDMA", URL: "https://sdma.kerala.gov.in"},
		FetchedAt: "2026-07-01T06:00:00Z",
		Records:   []map[string]any{{"district": "Thrissur", "level": "red"}},
	}); err != nil {
		t.Fatal(err)
	}
	if len(statements) != 9 {
		t.Fatalf("expected 9 cypher statements (5 constraints + taluks + villages + docs + alerts), got %d", len(statements))
	}
}

func TestPostgresIngestorAndSSMSecrets(t *testing.T) {
	var hits []string
	apiSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Sahaya-Ingest-Secret") != "ing-sec" {
			w.WriteHeader(http.StatusForbidden)
			return
		}
		hits = append(hits, r.URL.Path)
		_, _ = w.Write([]byte(`{"ok":true}`))
	}))
	defer apiSrv.Close()

	pg := &PostgresIngestor{APIBaseURL: apiSrv.URL, Secret: "ing-sec"}
	if err := pg.IngestDocument(context.Background(), DocumentPayload{DocID: "d1", Text: "Move up"}); err != nil {
		t.Fatal(err)
	}
	if err := pg.PurgeExpiredMemory(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(hits) != 2 || hits[0] != "/internal/ingest/document" || hits[1] != "/internal/maintenance/purge-memory" {
		t.Fatalf("unexpected api hits: %v", hits)
	}

	ssmSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Amz-Target") != "AmazonSSM.GetParameters" {
			t.Fatalf("unexpected target: %q", r.Header.Get("X-Amz-Target"))
		}
		_, _ = w.Write([]byte(`{
			"Parameters": [
				{"Name": "/sahaya/neo4j-uri", "Value": "https://example.databases.neo4j.io"}
			],
			"InvalidParameters": []
		}`))
	}))
	defer ssmSrv.Close()

	t.Setenv("SSM_NEO4J_URI", "/sahaya/neo4j-uri")
	resolved, err := LoadSSMSecrets(context.Background(), SSMConfig{
		Region:    "ap-south-1",
		AccessKey: "AKIA",
		SecretKey: "SECRET",
		Endpoint:  ssmSrv.URL,
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(resolved) != 1 || os.Getenv("NEO4J_URI") != "https://example.databases.neo4j.io" {
		t.Fatalf("unexpected resolved SSM vars: %v value=%q", resolved, os.Getenv("NEO4J_URI"))
	}
}

func TestS3WriterRawDigestRoundTrip(t *testing.T) {
	stored := map[string][]byte{}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !strings.HasPrefix(r.Header.Get("Authorization"), "AWS4-HMAC-SHA256 ") {
			t.Fatalf("missing SigV4 header on %s", r.Method)
		}
		switch r.Method {
		case http.MethodPut:
			body, _ := io.ReadAll(r.Body)
			stored[r.URL.Path] = body
		case http.MethodGet:
			body, ok := stored[r.URL.Path]
			if !ok {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			_, _ = w.Write(body)
		}
	}))
	defer srv.Close()

	w := &S3Writer{Bucket: "b", Prefix: "live", Region: "ap-south-1", AccessKey: "AK", SecretKey: "SK", Endpoint: srv.URL}
	ctx := context.Background()

	last, err := w.LastRawDigest(ctx, "doc_x")
	if err != nil || last != "" {
		t.Fatalf("missing digest should read as empty, got %q err=%v", last, err)
	}
	if err := w.RecordRawDigest(ctx, "doc_x", "abc123"); err != nil {
		t.Fatal(err)
	}
	if _, ok := stored["/b/raw/.digests/doc_x.sha256"]; !ok {
		t.Fatalf("digest stored at unexpected key: %v", stored)
	}
	if last, err := w.LastRawDigest(ctx, "doc_x"); err != nil || last != "abc123" {
		t.Fatalf("expected abc123, got %q err=%v", last, err)
	}
}
