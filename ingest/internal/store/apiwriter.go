package store

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"sahaya/ingest/internal/clean"
)

// APIWriter stores raw snapshots and live caches through the Sahaya API, which keeps them
// in Postgres. It is the writer for hosts without a shared disk or bucket (Render).
type APIWriter struct {
	BaseURL string
	Secret  string
	Client  *http.Client
}

func (w *APIWriter) WriteRaw(ctx context.Context, name string, fetchedAt time.Time, ext string, raw []byte) error {
	q := url.Values{}
	q.Set("fetched_at", fetchedAt.UTC().Format(time.RFC3339))
	q.Set("ext", strings.TrimPrefix(ext, "."))
	path := "/internal/raw/" + url.PathEscape(name) + "?" + q.Encode()
	_, err := w.do(ctx, http.MethodPost, path, "application/octet-stream", raw)
	return err
}

func (w *APIWriter) WriteLive(ctx context.Context, name string, feed clean.LiveFeed) error {
	if feed.Records == nil {
		feed.Records = []map[string]any{} // the API expects a list, never null
	}
	data, err := json.Marshal(feed)
	if err != nil {
		return err
	}
	_, err = w.do(ctx, http.MethodPut, "/internal/live/"+url.PathEscape(name), "application/json", data)
	return err
}

func (w *APIWriter) LastRawDigest(ctx context.Context, name string) (string, error) {
	body, err := w.do(ctx, http.MethodGet, "/internal/raw/"+url.PathEscape(name)+"/digest", "", nil)
	if err != nil {
		return "", err
	}
	var out struct {
		Digest string `json:"digest"`
	}
	if err := json.Unmarshal(body, &out); err != nil {
		return "", fmt.Errorf("decode digest for %s: %w", name, err)
	}
	return out.Digest, nil
}

// RecordRawDigest is a no-op: the API derives the digest from the snapshot it stores.
func (w *APIWriter) RecordRawDigest(context.Context, string, string) error {
	return nil
}

func (w *APIWriter) do(ctx context.Context, method, path, contentType string, payload []byte) ([]byte, error) {
	client := w.Client
	if client == nil {
		// Free-tier hosts sleep when idle; the first request can take close to a minute.
		client = &http.Client{Timeout: 120 * time.Second}
	}
	var body io.Reader
	if payload != nil {
		body = bytes.NewReader(payload)
	}
	req, err := http.NewRequestWithContext(ctx, method, strings.TrimRight(w.BaseURL, "/")+path, body)
	if err != nil {
		return nil, err
	}
	if contentType != "" {
		req.Header.Set("Content-Type", contentType)
	}
	req.Header.Set("X-Sahaya-Ingest-Secret", w.Secret)
	resp, err := client.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	data, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return nil, err
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, fmt.Errorf("%s %s returned %d: %s", method, strings.SplitN(path, "?", 2)[0], resp.StatusCode, string(data))
	}
	return data, nil
}
