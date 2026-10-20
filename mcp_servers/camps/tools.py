"""find_relief_camps, backed only by officially published camp lists."""

from typing import Any

from mcp.server.mcpserver import MCPServer

from mcp_servers.common.cache import CacheUnavailable, LiveCache, unavailable
from mcp_servers.common.kerala import DISTRICTS, normalise_district

KSDMA_URL = "https://sdma.kerala.gov.in"
MAX_RESULTS = 20


def relief_camps(cache: LiveCache, district: str, taluk: str | None = None) -> dict[str, Any]:
    name = normalise_district(district)
    if name is None:
        return {
            "error": f"{district!r} is not a Kerala district.",
            "valid_districts": sorted(DISTRICTS),
        }
    try:
        feed = cache.load("relief_camps")
    except CacheUnavailable:
        return unavailable("relief camp", KSDMA_URL)

    wanted_taluk = taluk.strip().lower() if taluk else None
    camps = [
        {
            "name": r["name"],
            "taluk": r.get("taluk"),
            "village": r.get("village"),
            "address": r.get("address"),
            "status": r.get("status"),
            "as_of": r.get("as_of"),
            "source_url": r.get("source_url") or feed.source_url,
        }
        for r in feed.records
        if normalise_district(r.get("district", "")) == name
        and (wanted_taluk is None or (r.get("taluk") or "").lower() == wanted_taluk)
    ]
    result: dict[str, Any] = {
        "district": name,
        "taluk": taluk,
        "camps": camps[:MAX_RESULTS],
        "total_listed": len(camps),
        "source": feed.source_name,
        "source_url": feed.source_url,
        **feed.freshness(cache.now()),
    }
    if not camps:
        result["note"] = (
            "No camp is listed for this area in the latest official list. Contact the "
            "taluk office or call 112; do not travel to an unlisted location."
        )
    return result


def register(server: MCPServer, cache: LiveCache) -> None:
    @server.tool(
        description=(
            "Relief camps listed in the latest officially published camp list for a Kerala "
            "district, optionally filtered by taluk. Returns names, status and source URL; "
            "never returns camps that are not on the official list."
        )
    )
    def find_relief_camps(district: str, taluk: str | None = None) -> dict[str, Any]:
        return relief_camps(cache, district, taluk)
