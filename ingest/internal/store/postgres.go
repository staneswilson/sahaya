package store

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

// DocumentPayload represents a cleaned document sent to the API's internal chunk-supersede endpoint.
type DocumentPayload struct {
	DocID         string   `json:"doc_id"`
	Title         string   `json:"title"`
	Publisher     string   `json:"publisher"`
	Lang          string   `json:"lang"`
	SourceURL     string   `json:"source_url"`
	Text          string   `json:"text"`
	Section       string   `json:"section,omitempty"`
	PublishedDate string   `json:"published_date,omitempty"`
	RetrievedAt   string   `json:"retrieved_at"`
	Hazards       []string `json:"hazards"`
}

// PostgresIngestor pushes cleaned documents and maintenance triggers to the API so Python
// handles BGE-M3 embeddings, chunk superseding, and 90-day memory expiry purges.
type PostgresIngestor struct {
	APIBaseURL string
	Secret     string
	Client     *http.Client
}

func (p *PostgresIngestor) IngestDocument(ctx context.Context, doc DocumentPayload) error {
	if p.APIBaseURL == "" {
		return nil
	}
	body, err := json.Marshal(doc)
	if err != nil {
		return err
	}
	return p.postJSON(ctx, "/internal/ingest/document", body)
}

func (p *PostgresIngestor) PurgeExpiredMemory(ctx context.Context) error {
	if p.APIBaseURL == "" || p.Secret == "" {
		return nil
	}
	return p.postJSON(ctx, "/internal/maintenance/purge-memory", []byte("{}"))
}

func (p *PostgresIngestor) postJSON(ctx context.Context, path string, body []byte) error {
	target := strings.TrimRight(p.APIBaseURL, "/") + path
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, target, bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	if p.Secret != "" {
		req.Header.Set("X-Sahaya-Ingest-Secret", p.Secret)
	}
	client := p.Client
	if client == nil {
		client = &http.Client{Timeout: 30 * time.Second}
	}
	resp, err := client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		msg, _ := io.ReadAll(io.LimitReader(resp.Body, 1024))
		return fmt.Errorf("POST %s returned %d: %s", path, resp.StatusCode, string(msg))
	}
	return nil
}
