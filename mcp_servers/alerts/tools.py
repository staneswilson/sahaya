"""get_district_alerts and get_river_levels, backed by cached IMD/KSDMA and CWC data."""

from typing import Any

from mcp.server.mcpserver import MCPServer

from mcp_servers.common.cache import CacheUnavailable, LiveCache, unavailable
from mcp_servers.common.kerala import DISTRICTS, normalise_district

KSDMA_URL = "https://sdma.kerala.gov.in"
CWC_URL = "https://cwc.gov.in"
ALERT_LEVELS = ("green", "yellow", "orange", "red")


def district_alerts(cache: LiveCache, district: str) -> dict[str, Any]:
    name = normalise_district(district)
    if name is None:
        return {
            "error": f"{district!r} is not a Kerala district.",
            "valid_districts": sorted(DISTRICTS),
        }
    try:
        feed = cache.load("alerts")
    except CacheUnavailable:
        return unavailable("alert", KSDMA_URL)

    alerts = [
        {
            "level": r["level"],
            "hazard": r.get("hazard"),
            "valid_for": r.get("valid_for"),
            "issued_at": r.get("issued_at"),
            "issuer": r.get("issuer"),
            "source_url": r.get("source_url") or feed.source_url,
        }
        for r in feed.records
        if normalise_district(r.get("district", "")) == name and r.get("level") in ALERT_LEVELS
    ]
    result: dict[str, Any] = {
        "district": name,
        "alerts": alerts,
        "source": feed.source_name,
        "source_url": feed.source_url,
        **feed.freshness(cache.now()),
    }
    if not alerts:
        # Absence from our copy is not proof that there is no alert.
        result["note"] = (
            f"No alert for {name} is listed in the data fetched at {feed.fetched_at.isoformat()}. "
            f"That does not guarantee there is none; check {feed.source_url}."
        )
    return result


def river_status(level: float, warning: float | None, danger: float | None) -> str:
    if danger is not None and level >= danger:
        return "above danger level"
    if warning is not None and level >= warning:
        return "above warning level"
    return "below warning level"


def river_levels(cache: LiveCache, station: str) -> dict[str, Any]:
    try:
        feed = cache.load("river_levels")
    except CacheUnavailable:
        return unavailable("river level", CWC_URL)

    query = station.strip().lower()
    matches = [
        r
        for r in feed.records
        if query and (query in r.get("station", "").lower() or query in r.get("river", "").lower())
    ]
    if not matches:
        return {
            "error": f"No river station matching {station!r} in the latest data.",
            "known_stations": sorted({r.get("station", "") for r in feed.records}),
            "source_url": feed.source_url,
            **feed.freshness(cache.now()),
        }
    return {
        "stations": [
            {
                "station": r["station"],
                "river": r.get("river"),
                "district": r.get("district"),
                "level_m": r["level_m"],
                "warning_level_m": r.get("warning_level_m"),
                "danger_level_m": r.get("danger_level_m"),
                "status": river_status(
                    r["level_m"], r.get("warning_level_m"), r.get("danger_level_m")
                ),
                "observed_at": r.get("observed_at"),
                "source_url": r.get("source_url") or feed.source_url,
            }
            for r in matches
        ],
        "source": feed.source_name,
        "source_url": feed.source_url,
        **feed.freshness(cache.now()),
    }


def register(server: MCPServer, cache: LiveCache) -> None:
    @server.tool(
        description=(
            "Current official colour-coded weather alert(s) (green/yellow/orange/red) for a "
            "Kerala district, from IMD/KSDMA, with issue time, source URL and data freshness."
        )
    )
    def get_district_alerts(district: str) -> dict[str, Any]:
        return district_alerts(cache, district)

    @server.tool(
        description=(
            "Latest official river level at a gauging station (or all stations on a river) "
            "compared with its warning and danger levels, with observation time and source URL."
        )
    )
    def get_river_levels(station: str) -> dict[str, Any]:
        return river_levels(cache, station)
