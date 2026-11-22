FROM golang:1.22-alpine AS builder

WORKDIR /src
COPY ingest/go.mod ./ingest/go.mod
WORKDIR /src/ingest
COPY ingest/. .
RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o /out/sahaya-ingest ./cmd/ingest

FROM gcr.io/distroless/static-debian12:nonroot
WORKDIR /app
COPY --from=builder /out/sahaya-ingest /usr/local/bin/sahaya-ingest
COPY data/kerala_admin.json /app/data/kerala_admin.json
COPY data/live_sources.json /app/data/live_sources.json
COPY data/manifest.toml /app/data/manifest.toml
USER nonroot:nonroot
ENTRYPOINT ["/usr/local/bin/sahaya-ingest"]
