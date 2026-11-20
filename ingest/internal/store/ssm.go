package store

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"sort"
	"strings"
	"time"
)

const ssmPrefix = "SSM_"

// SSMConfig configures pure-Go AWS SigV4 SSM GetParameters calls.
type SSMConfig struct {
	Region    string
	AccessKey string
	SecretKey string
	Session   string
	Endpoint  string // optional override for testing
	Client    *http.Client
}

// LoadSSMSecrets resolves every non-empty SSM_<VAR>=<paramName> into <VAR>=<value>.
// Locally, when no SSM_* environment variables are set, this is a no-op.
func LoadSSMSecrets(ctx context.Context, cfg SSMConfig) ([]string, error) {
	wanted := make(map[string]string)
	for _, entry := range os.Environ() {
		k, v, ok := strings.Cut(entry, "=")
		if ok && strings.HasPrefix(k, ssmPrefix) && v != "" {
			wanted[strings.TrimPrefix(k, ssmPrefix)] = v
		}
	}
	if len(wanted) == 0 {
		return nil, nil
	}

	seen := make(map[string]bool)
	var names []string
	for _, pName := range wanted {
		if !seen[pName] {
			seen[pName] = true
			names = append(names, pName)
		}
	}
	sort.Strings(names)

	payload, err := json.Marshal(map[string]any{
		"Names":          names,
		"WithDecryption": true,
	})
	if err != nil {
		return nil, err
	}

	region := cfg.Region
	if region == "" {
		region = os.Getenv("AWS_REGION")
	}
	if region == "" {
		region = "ap-south-1"
	}
	targetURL := fmt.Sprintf("https://ssm.%s.amazonaws.com/", region)
	if cfg.Endpoint != "" {
		targetURL = cfg.Endpoint
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodPost, targetURL, bytes.NewReader(payload))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/x-amz-json-1.1")
	req.Header.Set("X-Amz-Target", "AmazonSSM.GetParameters")

	accessKey := firstNonEmpty(cfg.AccessKey, os.Getenv("AWS_ACCESS_KEY_ID"))
	secretKey := firstNonEmpty(cfg.SecretKey, os.Getenv("AWS_SECRET_ACCESS_KEY"))
	session := firstNonEmpty(cfg.Session, os.Getenv("AWS_SESSION_TOKEN"))
	signAwsJSONV4(req, payload, region, "ssm", accessKey, secretKey, session, time.Now().UTC())

	client := cfg.Client
	if client == nil {
		client = &http.Client{Timeout: 10 * time.Second}
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()

	body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return nil, err
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, fmt.Errorf("ssm GetParameters returned %d: %s", resp.StatusCode, string(body))
	}

	var parsed struct {
		Parameters []struct {
			Name  string `json:"Name"`
			Value string `json:"Value"`
		} `json:"Parameters"`
		InvalidParameters []string `json:"InvalidParameters"`
	}
	if err := json.Unmarshal(body, &parsed); err != nil {
		return nil, err
	}
	if len(parsed.InvalidParameters) > 0 {
		return nil, fmt.Errorf("missing SSM parameters: %v", parsed.InvalidParameters)
	}

	values := make(map[string]string, len(parsed.Parameters))
	for _, p := range parsed.Parameters {
		values[p.Name] = p.Value
	}

	var resolved []string
	for envVar, pName := range wanted {
		val, ok := values[pName]
		if !ok {
			return nil, fmt.Errorf("ssm parameter %q missing from response", pName)
		}
		if err := os.Setenv(envVar, val); err != nil {
			return nil, err
		}
		resolved = append(resolved, envVar)
	}
	sort.Strings(resolved)
	return resolved, nil
}

func signAwsJSONV4(req *http.Request, payload []byte, region, service, accessKey, secretKey, sessionToken string, now time.Time) {
	amzDate := now.UTC().Format("20060102T150405Z")
	dateStamp := now.UTC().Format("20060102")
	sum := sha256.Sum256(payload)
	payloadHash := hex.EncodeToString(sum[:])

	req.Header.Set("Host", req.URL.Host)
	req.Header.Set("X-Amz-Date", amzDate)
	if sessionToken != "" {
		req.Header.Set("X-Amz-Security-Token", sessionToken)
	}

	headers := map[string]string{
		"content-type": req.Header.Get("Content-Type"),
		"host":         req.URL.Host,
		"x-amz-date":   amzDate,
		"x-amz-target": req.Header.Get("X-Amz-Target"),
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

	path := req.URL.EscapedPath()
	if path == "" {
		path = "/"
	}
	canonicalReq := strings.Join([]string{
		req.Method,
		path,
		req.URL.RawQuery,
		canonHeaders.String(),
		signedHeaders,
		payloadHash,
	}, "\n")

	reqSum := sha256.Sum256([]byte(canonicalReq))
	scope := fmt.Sprintf("%s/%s/%s/aws4_request", dateStamp, region, service)
	stringToSign := strings.Join([]string{
		"AWS4-HMAC-SHA256",
		amzDate,
		scope,
		hex.EncodeToString(reqSum[:]),
	}, "\n")

	kDate := hmacSHA256([]byte("AWS4"+secretKey), dateStamp)
	kRegion := hmacSHA256(kDate, region)
	kService := hmacSHA256(kRegion, service)
	kSigning := hmacSHA256(kService, "aws4_request")
	sig := hex.EncodeToString(hmacSHA256(kSigning, stringToSign))

	auth := fmt.Sprintf("AWS4-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s",
		accessKey, scope, signedHeaders, sig)
	req.Header.Set("Authorization", auth)
}

func firstNonEmpty(a, b string) string {
	if a != "" {
		return a
	}
	return b
}
