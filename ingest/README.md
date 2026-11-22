# ingest

Go 1.22 ingestion service that fetches permitted official sources on a schedule
(with per-host rate limiting and exponential backoff), archives timestamped raw
copies without deleting older snapshots, cleans/normalises Kerala districts and
alerts, writes atomic `live/*.json` caches (local or S3 via SigV4), and updates
Neo4j and Postgres (marking prior records `superseded_at` rather than deleting).

## Run locally

```bash
cd ingest
go test ./...
go run ./cmd/ingest --once
```

Set `LIVE_FEEDS_CONFIG=data/live_sources.json` (each source stays `permitted: false`
until its terms of use are recorded in `docs/sources.md`). When `AWS_LAMBDA_RUNTIME_API`
is set, the binary automatically serves the AWS Lambda Runtime API for EventBridge-scheduled
runs.
