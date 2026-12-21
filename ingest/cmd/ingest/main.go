package main

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"sahaya/ingest/internal/clean"
	"sahaya/ingest/internal/fetch"
	"sahaya/ingest/internal/store"
)

type feedConfig struct {
	Name       string `json:"name"` // alerts | relief_camps | river_levels
	SourceName string `json:"source_name"`
	SourceURL  string `json:"source_url"`
	FeedURL    string `json:"feed_url"`
	Permitted  bool   `json:"permitted"`
}

type adminFile struct {
	Districts []store.AdminDistrict `json:"districts"`
}

// failures collects the steps of one cycle that did not complete, so the cycle can
// report an error (and trip the CloudWatch alarm) instead of exiting cleanly.
type failures []string

func (f *failures) add(format string, args ...any) {
	msg := fmt.Sprintf(format, args...)
	log.Printf("warn: %s", msg)
	*f = append(*f, msg)
}

func runOnce(ctx context.Context) error {
	if resolved, err := store.LoadSSMSecrets(ctx, store.SSMConfig{}); err != nil {
		return fmt.Errorf("ssm secret resolution failed: %w", err)
	} else if len(resolved) > 0 {
		log.Printf("resolved SSM secrets: %v", resolved)
	}

	fetcher := fetch.New()
	writer := buildWriter()
	neo := buildNeo4j()
	pg := buildPostgres()

	if neo.BaseURL != "" {
		if err := neo.EnsureSchema(ctx); err != nil {
			log.Printf("warn: neo4j schema check failed: %v", err)
		}
	}

	if adminPath := envOr("KERALA_ADMIN_JSON", "data/kerala_admin.json"); adminPath != "" {
		if raw, err := os.ReadFile(adminPath); err == nil {
			var af adminFile
			if jsonErr := json.Unmarshal(raw, &af); jsonErr == nil && len(af.Districts) > 0 {
				if err := neo.SeedAdminTopology(ctx, af.Districts); err != nil {
					log.Printf("warn: neo4j topology seed failed: %v", err)
				}
			}
		}
	}

	var failed failures
	if err := syncLiveFeeds(ctx, fetcher, writer, neo, &failed); err != nil {
		return err
	}
	syncManifestDocs(ctx, fetcher, writer, neo, pg, &failed)

	if err := pg.PurgeExpiredMemory(ctx); err != nil {
		failed.add("purge expired memory failed: %v", err)
	}
	if len(failed) > 0 {
		return fmt.Errorf("%d ingest step(s) failed: %s", len(failed), strings.Join(failed, "; "))
	}
	return nil
}

// writeRawIfChanged stores a timestamped raw snapshot unless its content is identical to the
// last stored one. It returns false when the content is unchanged.
func writeRawIfChanged(ctx context.Context, writer store.FeedWriter, name string, fetchedAt time.Time, ext string, body []byte, failed *failures) bool {
	digest := store.RawDigest(body)
	last, err := writer.LastRawDigest(ctx, name)
	if err != nil {
		log.Printf("warn: read last digest for %s failed (storing anyway): %v", name, err)
	}
	if last == digest {
		return false
	}
	if err := writer.WriteRaw(ctx, name, fetchedAt, ext, body); err != nil {
		failed.add("write raw %s failed: %v", name, err)
		return true
	}
	if err := writer.RecordRawDigest(ctx, name, digest); err != nil {
		log.Printf("warn: record digest for %s failed: %v", name, err)
	}
	return true
}

func syncLiveFeeds(ctx context.Context, fetcher *fetch.Fetcher, writer store.FeedWriter, neo *store.Neo4jClient, failed *failures) error {
	feedsPath := envOr("LIVE_FEEDS_CONFIG", "data/live_sources.json")
	rawCfg, err := os.ReadFile(feedsPath)
	if os.IsNotExist(err) {
		log.Printf("no live_sources.json at %s; skipping live fetch cycle", feedsPath)
		return nil
	}
	if err != nil {
		return err
	}

	var configs []feedConfig
	if err := json.Unmarshal(rawCfg, &configs); err != nil {
		return fmt.Errorf("parse %s: %w", feedsPath, err)
	}

	for _, cfg := range configs {
		if !cfg.Permitted || cfg.FeedURL == "" {
			log.Printf("skip %s (not permitted or missing feed_url)", cfg.Name)
			continue
		}
		res, err := fetcher.Get(ctx, cfg.FeedURL)
		if err != nil {
			failed.add("fetch %s failed: %v", cfg.Name, err)
			continue
		}
		if res.NotModified {
			log.Printf("not modified: %s", cfg.Name)
			continue
		}
		// The live cache is rewritten even when the content is unchanged, so its fetched_at
		// keeps proving freshness; only the duplicate raw archive copy is skipped.
		writeRawIfChanged(ctx, writer, cfg.Name, res.FetchedAt, "json", res.Body, failed)

		fetchedISO := res.FetchedAt.Format(time.RFC3339)
		meta := clean.SourceMeta{Name: cfg.SourceName, URL: cfg.SourceURL}
		var feed clean.LiveFeed
		switch cfg.Name {
		case "alerts":
			feed, err = clean.ParseAlertsFeed(res.Body, meta, fetchedISO)
			if err == nil {
				if neoErr := neo.SyncAlerts(ctx, feed); neoErr != nil {
					failed.add("neo4j alerts sync failed: %v", neoErr)
				}
			}
		case "relief_camps":
			feed, err = clean.ParseReliefCampsFeed(res.Body, meta, fetchedISO)
			if err == nil {
				if neoErr := neo.SyncCamps(ctx, feed); neoErr != nil {
					failed.add("neo4j camps sync failed: %v", neoErr)
				}
			}
		case "river_levels":
			feed, err = clean.ParseRiverLevelsFeed(res.Body, meta, fetchedISO)
			if err == nil {
				if neoErr := neo.SyncRiverLevels(ctx, feed); neoErr != nil {
					failed.add("neo4j rivers sync failed: %v", neoErr)
				}
			}
		default:
			log.Printf("skip unknown feed kind %q", cfg.Name)
			continue
		}
		if err != nil {
			failed.add("parse %s failed: %v", cfg.Name, err)
			continue
		}
		if err := writer.WriteLive(ctx, cfg.Name, feed); err != nil {
			failed.add("write live %s failed: %v", cfg.Name, err)
			continue
		}
		log.Printf("ok %s (%d records)", cfg.Name, len(feed.Records))
	}
	return nil
}

func syncManifestDocs(
	ctx context.Context,
	fetcher *fetch.Fetcher,
	writer store.FeedWriter,
	neo *store.Neo4jClient,
	pg *store.PostgresIngestor,
	failed *failures,
) {
	manifestPath := envOr("MANIFEST_PATH", "data/manifest.toml")
	raw, err := os.ReadFile(manifestPath)
	if err != nil {
		return
	}
	docs := clean.ParseManifestTOML(string(raw))
	var synced []store.DocumentPayload
	for _, doc := range docs {
		if doc.URL == "" {
			continue
		}
		res, err := fetcher.Get(ctx, doc.URL)
		if err != nil {
			failed.add("fetch doc %s failed: %v", doc.ID, err)
			continue
		}
		if res.NotModified {
			continue
		}
		ext := "html"
		if strings.Contains(strings.ToLower(res.ContentType), "pdf") || strings.HasSuffix(strings.ToLower(doc.URL), ".pdf") {
			ext = "pdf"
		}
		// Unchanged since the last stored copy: nothing to archive, re-embed or re-sync.
		// This persists across Lambda cold starts, so hourly runs stop re-ingesting.
		if !writeRawIfChanged(ctx, writer, "doc_"+doc.ID, res.FetchedAt, ext, res.Body, failed) {
			continue
		}
		if ext == "pdf" {
			log.Printf("archived pdf %s (run python -m api.rag.ingest for PDF text extraction)", doc.ID)
			continue
		}
		cleaned := clean.StripHTML(string(res.Body))
		if cleaned == "" {
			continue
		}
		payload := store.DocumentPayload{
			DocID:         doc.ID,
			Title:         doc.Title,
			Publisher:     doc.Publisher,
			Lang:          doc.Lang,
			SourceURL:     doc.URL,
			Text:          cleaned,
			PublishedDate: doc.PublishedDate,
			RetrievedAt:   res.FetchedAt.Format(time.RFC3339),
			Hazards:       doc.Hazards,
		}
		if err := pg.IngestDocument(ctx, payload); err != nil {
			failed.add("postgres ingest %s failed: %v", doc.ID, err)
			continue
		}
		synced = append(synced, payload)
	}
	if len(synced) > 0 {
		if err := neo.SyncDocuments(ctx, synced); err != nil {
			failed.add("neo4j SyncDocuments failed: %v", err)
		}
	}
}

func buildWriter() store.FeedWriter {
	// LIVE_DATA_BACKEND=postgres: store through the API into Postgres (Render, CI runs).
	if os.Getenv("LIVE_DATA_BACKEND") == "postgres" {
		if apiURL, secret := os.Getenv("SAHAYA_API_URL"), os.Getenv("INGEST_SECRET"); apiURL != "" && secret != "" {
			return &store.APIWriter{BaseURL: apiURL, Secret: secret}
		}
		log.Printf("warn: LIVE_DATA_BACKEND=postgres needs SAHAYA_API_URL and INGEST_SECRET; writing local files")
	}
	if s3URI := os.Getenv("LIVE_DATA_S3_URI"); s3URI != "" {
		bucket, prefix, err := store.ParseS3URI(s3URI)
		if err == nil {
			return &store.S3Writer{
				Bucket:    bucket,
				Prefix:    prefix,
				Region:    envOr("AWS_REGION", "ap-south-1"),
				AccessKey: os.Getenv("AWS_ACCESS_KEY_ID"),
				SecretKey: os.Getenv("AWS_SECRET_ACCESS_KEY"),
				Session:   os.Getenv("AWS_SESSION_TOKEN"),
			}
		}
		log.Printf("warn: invalid LIVE_DATA_S3_URI: %v", err)
	}
	return &store.LocalWriter{
		RawDir:  envOr("RAW_DATA_DIR", filepath.Join("data", "raw")),
		LiveDir: envOr("LIVE_DATA_DIR", filepath.Join("data", "live")),
	}
}

func buildNeo4j() *store.Neo4jClient {
	return &store.Neo4jClient{
		BaseURL:  os.Getenv("NEO4J_URI"),
		Database: envOr("NEO4J_DATABASE", "neo4j"),
		User:     os.Getenv("NEO4J_USER"),
		Password: os.Getenv("NEO4J_PASSWORD"),
	}
}

func buildPostgres() *store.PostgresIngestor {
	return &store.PostgresIngestor{
		APIBaseURL: os.Getenv("SAHAYA_API_URL"),
		Secret:     os.Getenv("INGEST_SECRET"),
	}
}

func envOr(k, fallback string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return fallback
}

// runLambdaLoop implements the AWS Lambda Runtime API directly in Go stdlib.
func runLambdaLoop(ctx context.Context, apiAddr string) error {
	client := &http.Client{}
	base := fmt.Sprintf("http://%s/2018-06-01/runtime/invocation", apiAddr)
	for {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, base+"/next", nil)
		if err != nil {
			return err
		}
		resp, err := client.Do(req)
		if err != nil {
			return err
		}
		reqID := resp.Header.Get("Lambda-Runtime-Aws-Request-Id")
		_, _ = io.Copy(io.Discard, resp.Body)
		resp.Body.Close()

		runErr := runOnce(ctx)
		if runErr != nil {
			errBody, _ := json.Marshal(map[string]string{"errorMessage": runErr.Error()})
			postReq, _ := http.NewRequestWithContext(ctx, http.MethodPost, fmt.Sprintf("%s/%s/error", base, reqID), bytes.NewReader(errBody))
			_, _ = client.Do(postReq)
		} else {
			okBody := []byte(`{"status":"ok"}`)
			postReq, _ := http.NewRequestWithContext(ctx, http.MethodPost, fmt.Sprintf("%s/%s/response", base, reqID), bytes.NewReader(okBody))
			_, _ = client.Do(postReq)
		}
	}
}

func main() {
	once := flag.Bool("once", false, "run one ingestion cycle and exit")
	interval := flag.Duration("interval", 1*time.Hour, "polling interval when running as a daemon")
	flag.Parse()

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	if runtimeAPI := os.Getenv("AWS_LAMBDA_RUNTIME_API"); runtimeAPI != "" {
		if err := runLambdaLoop(ctx, runtimeAPI); err != nil {
			log.Fatalf("lambda runtime error: %v", err)
		}
		return
	}

	if err := runOnce(ctx); err != nil {
		if *once {
			log.Fatalf("ingest cycle failed: %v", err)
		}
		// In daemon mode a partly failed cycle is logged and retried on the next tick.
		log.Printf("ingest cycle error: %v", err)
	}
	if *once {
		return
	}

	ticker := time.NewTicker(*interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			if err := runOnce(ctx); err != nil {
				log.Printf("ingest cycle error: %v", err)
			}
		}
	}
}
