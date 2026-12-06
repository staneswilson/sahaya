package store

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"sahaya/ingest/internal/clean"
)

// FeedWriter persists timestamped raw snapshots (never deleted) and current live/*.json caches.
type FeedWriter interface {
	WriteRaw(ctx context.Context, name string, fetchedAt time.Time, ext string, raw []byte) error
	WriteLive(ctx context.Context, name string, feed clean.LiveFeed) error
	// LastRawDigest returns the digest recorded for the newest raw snapshot of name, or "" if none.
	// It survives Lambda cold starts, unlike the fetcher's in-memory ETag cache.
	LastRawDigest(ctx context.Context, name string) (string, error)
	// RecordRawDigest remembers the digest of the snapshot just written.
	RecordRawDigest(ctx context.Context, name, digest string) error
}

// RawDigest is the hex SHA-256 of a raw snapshot, used to skip storing identical copies.
func RawDigest(raw []byte) string {
	sum := sha256.Sum256(raw)
	return hex.EncodeToString(sum[:])
}

// LocalWriter writes raw snapshots to <rawDir>/<name>/<ts>.<ext> and live JSON atomically to <liveDir>/<name>.json.
type LocalWriter struct {
	RawDir  string
	LiveDir string
}

func (w *LocalWriter) WriteRaw(_ context.Context, name string, fetchedAt time.Time, ext string, raw []byte) error {
	dir := filepath.Join(w.RawDir, name)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	stamp := fetchedAt.UTC().Format("20060102T150405Z")
	path := filepath.Join(dir, stamp+"."+strings.TrimPrefix(ext, "."))
	return os.WriteFile(path, raw, 0o644)
}

func (w *LocalWriter) digestPath(name string) string {
	return filepath.Join(w.RawDir, ".digests", name+".sha256")
}

func (w *LocalWriter) LastRawDigest(_ context.Context, name string) (string, error) {
	b, err := os.ReadFile(w.digestPath(name))
	if errors.Is(err, os.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(b)), nil
}

func (w *LocalWriter) RecordRawDigest(_ context.Context, name, digest string) error {
	p := w.digestPath(name)
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		return err
	}
	return os.WriteFile(p, []byte(digest), 0o644)
}

func (w *LocalWriter) WriteLive(_ context.Context, name string, feed clean.LiveFeed) error {
	if err := os.MkdirAll(w.LiveDir, 0o755); err != nil {
		return err
	}
	data, err := json.MarshalIndent(feed, "", "  ")
	if err != nil {
		return err
	}
	target := filepath.Join(w.LiveDir, name+".json")
	tmp, err := os.CreateTemp(w.LiveDir, name+".*.tmp")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	if _, err := tmp.Write(data); err != nil {
		tmp.Close()
		os.Remove(tmpName)
		return err
	}
	if err := tmp.Close(); err != nil {
		os.Remove(tmpName)
		return err
	}
	return os.Rename(tmpName, target)
}

// S3Writer puts raw snapshots under raw/<name>/<ts>.<ext> and live feeds under <prefix>/<name>.json
// using pure-Go AWS SigV4 so the binary requires no external SDK dependencies.
type S3Writer struct {
	Bucket    string
	Prefix    string
	Region    string
	AccessKey string
	SecretKey string
	Session   string
	Endpoint  string // optional override for testing
	Client    *http.Client
}

// ParseS3URI parses s3://bucket/prefix into (bucket, prefix).
func ParseS3URI(uri string) (string, string, error) {
	if !strings.HasPrefix(uri, "s3://") {
		return "", "", fmt.Errorf("invalid s3 uri %q", uri)
	}
	trimmed := strings.TrimPrefix(uri, "s3://")
	parts := strings.SplitN(trimmed, "/", 2)
	bucket := parts[0]
	prefix := ""
	if len(parts) == 2 {
		prefix = strings.Trim(parts[1], "/")
	}
	if bucket == "" {
		return "", "", fmt.Errorf("missing bucket in %q", uri)
	}
	return bucket, prefix, nil
}

func (w *S3Writer) WriteRaw(ctx context.Context, name string, fetchedAt time.Time, ext string, raw []byte) error {
	stamp := fetchedAt.UTC().Format("20060102T150405Z")
	key := fmt.Sprintf("raw/%s/%s.%s", name, stamp, strings.TrimPrefix(ext, "."))
	return w.putObject(ctx, key, "application/octet-stream", raw)
}

func (w *S3Writer) WriteLive(ctx context.Context, name string, feed clean.LiveFeed) error {
	data, err := json.MarshalIndent(feed, "", "  ")
	if err != nil {
		return err
	}
	key := name + ".json"
	if w.Prefix != "" {
		key = w.Prefix + "/" + key
	}
	return w.putObject(ctx, key, "application/json", data)
}

func (w *S3Writer) digestKey(name string) string {
	return "raw/.digests/" + name + ".sha256"
}

func (w *S3Writer) LastRawDigest(ctx context.Context, name string) (string, error) {
	key := w.digestKey(name)
	body, status, err := w.doObject(ctx, http.MethodGet, key, "", nil)
	if err != nil {
		return "", err
	}
	if status == http.StatusNotFound {
		return "", nil
	}
	if status < 200 || status >= 300 {
		return "", fmt.Errorf("s3 GetObject %s returned %d", key, status)
	}
	return strings.TrimSpace(string(body)), nil
}

func (w *S3Writer) RecordRawDigest(ctx context.Context, name, digest string) error {
	return w.putObject(ctx, w.digestKey(name), "text/plain", []byte(digest))
}

func (w *S3Writer) putObject(ctx context.Context, key, contentType string, payload []byte) error {
	msg, status, err := w.doObject(ctx, http.MethodPut, key, contentType, payload)
	if err != nil {
		return err
	}
	if status < 200 || status >= 300 {
		return fmt.Errorf("s3 PutObject %s returned %d: %s", key, status, string(msg))
	}
	return nil
}

// doObject sends one signed S3 object request and returns at most 1 MiB of the response body.
func (w *S3Writer) doObject(ctx context.Context, method, key, contentType string, payload []byte) ([]byte, int, error) {
	client := w.Client
	if client == nil {
		client = &http.Client{Timeout: 20 * time.Second}
	}
	region := w.Region
	if region == "" {
		region = "ap-south-1"
	}
	host := fmt.Sprintf("%s.s3.%s.amazonaws.com", w.Bucket, region)
	targetURL := fmt.Sprintf("https://%s/%s", host, strings.TrimPrefix(key, "/"))
	if w.Endpoint != "" {
		targetURL = fmt.Sprintf("%s/%s/%s", strings.TrimRight(w.Endpoint, "/"), w.Bucket, strings.TrimPrefix(key, "/"))
	}

	var body io.Reader
	if payload != nil {
		body = bytes.NewReader(payload)
	}
	req, err := http.NewRequestWithContext(ctx, method, targetURL, body)
	if err != nil {
		return nil, 0, err
	}
	if contentType != "" {
		req.Header.Set("Content-Type", contentType)
	}
	signS3V4(req, payload, region, w.AccessKey, w.SecretKey, w.Session, time.Now().UTC())

	resp, err := client.Do(req)
	if err != nil {
		return nil, 0, err
	}
	defer resp.Body.Close()
	data, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return nil, resp.StatusCode, err
	}
	return data, resp.StatusCode, nil
}

func signS3V4(req *http.Request, payload []byte, region, accessKey, secretKey, sessionToken string, now time.Time) {
	amzDate := now.UTC().Format("20060102T150405Z")
	dateStamp := now.UTC().Format("20060102")
	sum := sha256.Sum256(payload)
	payloadHash := hex.EncodeToString(sum[:])

	req.Header.Set("Host", req.URL.Host)
	req.Header.Set("x-amz-date", amzDate)
	req.Header.Set("x-amz-content-sha256", payloadHash)
	if sessionToken != "" {
		req.Header.Set("x-amz-security-token", sessionToken)
	}

	headers := map[string]string{
		"host":                 req.URL.Host,
		"x-amz-content-sha256": payloadHash,
		"x-amz-date":           amzDate,
	}
	if sessionToken != "" {
		headers["x-amz-security-token"] = sessionToken
	}

	keys := make([]string, 0, len(headers))
	for k := range headers {
		keys = append(keys, k)
	}
	sort.Strings(keys)

	var canonHeaders strings.Builder
	for _, k := range keys {
		canonHeaders.WriteString(k)
		canonHeaders.WriteByte(':')
		canonHeaders.WriteString(strings.TrimSpace(headers[k]))
		canonHeaders.WriteByte('\n')
	}
	signedHeaders := strings.Join(keys, ";")

	canonicalReq := strings.Join([]string{
		req.Method,
		req.URL.EscapedPath(),
		req.URL.RawQuery,
		canonHeaders.String(),
		signedHeaders,
		payloadHash,
	}, "\n")

	reqSum := sha256.Sum256([]byte(canonicalReq))
	scope := fmt.Sprintf("%s/%s/s3/aws4_request", dateStamp, region)
	stringToSign := strings.Join([]string{
		"AWS4-HMAC-SHA256",
		amzDate,
		scope,
		hex.EncodeToString(reqSum[:]),
	}, "\n")

	kDate := hmacSHA256([]byte("AWS4"+secretKey), dateStamp)
	kRegion := hmacSHA256(kDate, region)
	kService := hmacSHA256(kRegion, "s3")
	kSigning := hmacSHA256(kService, "aws4_request")
	sig := hex.EncodeToString(hmacSHA256(kSigning, stringToSign))

	auth := fmt.Sprintf("AWS4-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s",
		accessKey, scope, signedHeaders, sig)
	req.Header.Set("Authorization", auth)
}

func hmacSHA256(key []byte, data string) []byte {
	mac := hmac.New(sha256.New, key)
	mac.Write([]byte(data))
	return mac.Sum(nil)
}
