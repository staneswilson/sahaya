# ingest

Go service that fetches permitted official sources on a schedule, keeps a
timestamped raw copy, cleans it, and loads Postgres (and Neo4j in phase 2).

Phase 1 uses the Python downloader in `api/rag/download.py` and hand-maintained
JSON caches in `data/live/`. The Go service lands in phase 2 (week 7).
