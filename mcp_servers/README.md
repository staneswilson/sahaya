# sahaya-live MCP server

Live Kerala disaster data as MCP tools. The tools read cached copies of
official feeds from `LIVE_DATA_DIR` (default `data/live/`); they never fetch
the web and never invent values. Every result carries `source_url`,
`fetched_at`, `age_hours` and `stale` (older than 6 hours).

| Tool | Reads | Returns |
|---|---|---|
| `get_district_alerts(district)` | `alerts.json` | colour-coded alert(s) for a Kerala district |
| `get_river_levels(station)` | `river_levels.json` | latest level vs warning/danger level |
| `find_relief_camps(district, taluk?)` | `relief_camps.json` | camps on the official list |
| `estimate_cyclone_intensity(features)` | `CYCLONE_MODEL_ENTRYPOINT` | experimental research estimate, always labelled |

The cache file format is documented in `common/cache.py`. Until the Go
fetchers land (phase 2), the caches are empty and the tools say the data is
unavailable, which is the correct behaviour.

## Run

```bash
uv run python -m mcp_servers.server            # Streamable HTTP on http://0.0.0.0:8001/mcp
uv run python -m mcp_servers.server --stdio    # stdio, for desktop MCP clients
```

Point the API at it with `MCP_SERVER_URL=http://localhost:8001/mcp`.

## Use from a desktop MCP client

Most desktop assistants that support MCP take a JSON entry like this (adjust
the path; on Windows use the full path to `uv.exe` if it is not on PATH):

```json
{
  "mcpServers": {
    "sahaya-live": {
      "command": "uv",
      "args": ["--directory", "/path/to/sahaya", "run", "python", "-m", "mcp_servers.server", "--stdio"],
      "env": { "LIVE_DATA_DIR": "/path/to/sahaya/mcp_servers/tests/fixtures" }
    }
  }
}
```

The fixtures directory holds synthetic data, handy for recording the demo GIF;
say so on screen, since the values are not real.
