package fetch

import (
	"context"
	"fmt"
	"io"
	"math/rand"
	"net/http"
	"net/url"
	"sync"
	"time"
)

const DefaultUserAgent = "SahayaIngest/0.2 (+https://github.com/sahaya; official-public-data-only)"

// Result holds raw fetched bytes plus retrieval metadata.
type Result struct {
	URL         string
	Body        []byte
	ContentType string
	FetchedAt   time.Time
	ETag        string
	StatusCode  int
	NotModified bool
}

// Fetcher performs polite, rate-limited HTTP GETs with exponential backoff on 429/5xx.
type Fetcher struct {
	client      *http.Client
	userAgent   string
	minInterval time.Duration
	maxRetries  int
	baseDelay   time.Duration

	mu       sync.Mutex
	lastHost map[string]time.Time
	etags    map[string]string
}

// Option configures a Fetcher.
type Option func(*Fetcher)

func WithHTTPClient(c *http.Client) Option {
	return func(f *Fetcher) { f.client = c }
}

func WithMinInterval(d time.Duration) Option {
	return func(f *Fetcher) { f.minInterval = d }
}

func WithBackoff(maxRetries int, baseDelay time.Duration) Option {
	return func(f *Fetcher) {
		f.maxRetries = maxRetries
		f.baseDelay = baseDelay
	}
}

func New(opts ...Option) *Fetcher {
	f := &Fetcher{
		client:      &http.Client{Timeout: 20 * time.Second},
		userAgent:   DefaultUserAgent,
		minInterval: 2 * time.Second,
		maxRetries:  3,
		baseDelay:   500 * time.Millisecond,
		lastHost:    make(map[string]time.Time),
		etags:       make(map[string]string),
	}
	for _, opt := range opts {
		opt(f)
	}
	return f
}

func (f *Fetcher) waitRateLimit(ctx context.Context, rawURL string) error {
	if f.minInterval <= 0 {
		return nil
	}
	u, err := url.Parse(rawURL)
	if err != nil {
		return err
	}
	host := u.Host

	f.mu.Lock()
	last := f.lastHost[host]
	wait := f.minInterval - time.Since(last)
	if wait < 0 {
		wait = 0
	}
	f.lastHost[host] = time.Now().Add(wait)
	f.mu.Unlock()

	if wait == 0 {
		return nil
	}
	timer := time.NewTimer(wait)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-timer.C:
		return nil
	}
}

// Get fetches rawURL with per-host rate limiting and exponential backoff + jitter.
func (f *Fetcher) Get(ctx context.Context, rawURL string) (Result, error) {
	var lastErr error
	for attempt := 0; attempt <= f.maxRetries; attempt++ {
		if err := f.waitRateLimit(ctx, rawURL); err != nil {
			return Result{}, err
		}

		req, err := http.NewRequestWithContext(ctx, http.MethodGet, rawURL, nil)
		if err != nil {
			return Result{}, err
		}
		req.Header.Set("User-Agent", f.userAgent)
		f.mu.Lock()
		if etag := f.etags[rawURL]; etag != "" {
			req.Header.Set("If-None-Match", etag)
		}
		f.mu.Unlock()

		resp, err := f.client.Do(req)
		if err != nil {
			lastErr = err
		} else {
			body, readErr := io.ReadAll(io.LimitReader(resp.Body, 25<<20))
			resp.Body.Close()
			if readErr != nil {
				lastErr = readErr
			} else if resp.StatusCode == http.StatusNotModified {
				return Result{
					URL:         rawURL,
					FetchedAt:   time.Now().UTC(),
					StatusCode:  resp.StatusCode,
					NotModified: true,
				}, nil
			} else if resp.StatusCode >= 200 && resp.StatusCode < 300 {
				etag := resp.Header.Get("ETag")
				if etag != "" {
					f.mu.Lock()
					f.etags[rawURL] = etag
					f.mu.Unlock()
				}
				return Result{
					URL:         rawURL,
					Body:        body,
					ContentType: resp.Header.Get("Content-Type"),
					FetchedAt:   time.Now().UTC(),
					ETag:        etag,
					StatusCode:  resp.StatusCode,
				}, nil
			} else if resp.StatusCode == http.StatusTooManyRequests || resp.StatusCode >= 500 {
				lastErr = fmt.Errorf("upstream status %d for %s", resp.StatusCode, rawURL)
			} else {
				return Result{}, fmt.Errorf("non-retryable status %d for %s", resp.StatusCode, rawURL)
			}
		}

		if attempt == f.maxRetries {
			break
		}
		delay := f.baseDelay * time.Duration(1<<attempt)
		jitter := time.Duration(rand.Int63n(int64(delay/2 + 1)))
		timer := time.NewTimer(delay + jitter)
		select {
		case <-ctx.Done():
			timer.Stop()
			return Result{}, ctx.Err()
		case <-timer.C:
		}
	}
	return Result{}, fmt.Errorf("fetch failed after %d attempts: %w", f.maxRetries+1, lastErr)
}
