from mcp_servers.alerts.tools import district_alerts, river_levels, river_status


def test_district_alert_with_alias_and_freshness(fresh_cache) -> None:
    result = district_alerts(fresh_cache, "trichur")
    assert result["district"] == "Thrissur"
    # The bad "purple" record is dropped; only valid colour levels are reported.
    assert [a["level"] for a in result["alerts"]] == ["red"]
    assert result["alerts"][0]["source_url"] == "https://example.gov.in/alerts/thrissur"
    assert result["stale"] is False and result["age_hours"] == 1.0


def test_alert_falls_back_to_feed_url(fresh_cache) -> None:
    (alert,) = district_alerts(fresh_cache, "Idukki")["alerts"]
    assert alert["source_url"] == "https://example.gov.in/alerts"


def test_no_alert_is_not_reported_as_all_clear(fresh_cache) -> None:
    result = district_alerts(fresh_cache, "Wayanad")
    assert result["alerts"] == []
    assert "does not guarantee there is none" in result["note"]


def test_stale_alerts_are_flagged(stale_cache) -> None:
    result = district_alerts(stale_cache, "Thrissur")
    assert result["stale"] is True
    assert "may be out of date" in result["freshness_note"]


def test_unknown_district_and_missing_data(fresh_cache, empty_cache) -> None:
    assert "valid_districts" in district_alerts(fresh_cache, "Chennai")
    result = district_alerts(empty_cache, "Thrissur")
    assert result["available"] is False
    assert "sdma.kerala.gov.in" in result["message"]


def test_river_levels_by_river_name(fresh_cache) -> None:
    result = river_levels(fresh_cache, "chalakudy")
    (station,) = result["stations"]
    assert station["station"] == "Arangali"
    assert station["status"] == "above danger level"
    assert station["source_url"] == "https://example.gov.in/rivers"


def test_river_levels_unknown_station(fresh_cache, empty_cache) -> None:
    result = river_levels(fresh_cache, "Nile")
    assert result["known_stations"] == ["Arangali", "Neeleswaram"]
    assert river_levels(empty_cache, "Periyar")["available"] is False


def test_river_status_thresholds() -> None:
    assert river_status(7.0, 7.1, 8.1) == "below warning level"
    assert river_status(7.1, 7.1, 8.1) == "above warning level"
    assert river_status(9.0, None, 8.1) == "above danger level"
    assert river_status(9.0, None, None) == "below warning level"
