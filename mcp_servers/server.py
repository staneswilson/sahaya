"""The sahaya-live MCP server: alerts, river levels, relief camps, cyclone research model.

Run over Streamable HTTP (what the API and the deployed service use):
    python -m mcp_servers.server            # http://0.0.0.0:8001/mcp
Run over stdio (for a desktop MCP client):
    python -m mcp_servers.server --stdio
"""

import argparse
import os

from mcp.server.mcpserver import MCPServer

from mcp_servers.alerts import tools as alerts
from mcp_servers.camps import tools as camps
from mcp_servers.common.cache import LiveCache
from mcp_servers.cyclone_model import tools as cyclone_model

INSTRUCTIONS = (
    "Official Kerala disaster data. Every result includes a source_url and when the data "
    "was fetched; data older than 6 hours is marked stale. Report values exactly as "
    "returned, cite the source_url, and never fill gaps with guesses."
)


def build_server(cache: LiveCache | None = None, cyclone=None) -> MCPServer:
    cache = cache or LiveCache.from_env()
    server = MCPServer("sahaya-live", instructions=INSTRUCTIONS, version="0.1.0")
    alerts.register(server, cache)
    camps.register(server, cache)
    cyclone_model.register(server, cyclone)
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Sahaya live-data MCP server")
    parser.add_argument("--stdio", action="store_true", help="serve over stdio")
    args = parser.parse_args()

    server = build_server()
    if args.stdio:
        server.run("stdio")
    else:
        server.run(
            "streamable-http",
            host=os.environ.get("MCP_HOST", "0.0.0.0"),
            port=int(os.environ.get("MCP_PORT", "8001")),
            stateless_http=True,
            json_response=True,
        )


if __name__ == "__main__":
    main()
