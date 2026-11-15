package fetch

import (
	"context"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"
)

func TestFetcherRetriesWithBackoffAndCachesETag(t *testing.T) {
	var attempts atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		n := attempts.Add(1)
		if r.Header.Get("User-Agent") != DefaultUserAgent {
			t.Fatalf("unexpected User-Agent: %q", r.Header.Get("User-Agent"))
		}
		if n == 1 {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		if r.Header.Get("If-None-Match") == `"v1"` {
			w.WriteHeader(http.StatusNotModified)
			return
		}
		w.Header().Set("ETag", `"v1"`)
		_, _ = w.Write([]byte(`{"ok":true}`))
	}))
	defer srv.Close()

	f := New(WithMinInterval(0), WithBackoff(2, 5*time.Millisecond))
	res, err := f.Get(context.Background(), srv.URL)
	if err != nil {
		t.Fatalf("expected retry to succeed, got %v", err)
	}
	if string(res.Body) != `{"ok":true}` || attempts.Load() != 2 {
		t.Fatalf("unexpected body=%q attempts=%d", string(res.Body), attempts.Load())
	}

	res2, err := f.Get(context.Background(), srv.URL)
	if err != nil || !res2.NotModified {
		t.Fatalf("expected 304 NotModified on second fetch, got notModified=%v err=%v", res2.NotModified, err)
	}
}
