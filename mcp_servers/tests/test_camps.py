from mcp_servers.camps.tools import relief_camps


def test_camps_by_district_and_taluk(fresh_cache) -> None:
    result = relief_camps(fresh_cache, "Thrissur", "chalakudy")
    assert [c["name"] for c in result["camps"]] == ["Test Camp A (school hall)"]
    assert result["camps"][0]["source_url"] == "https://example.gov.in/camps"
    assert result["total_listed"] == 1


def test_camps_whole_district(fresh_cache) -> None:
    assert relief_camps(fresh_cache, "trichur")["total_listed"] == 2


def test_no_camps_listed_points_to_officials(fresh_cache, empty_cache) -> None:
    result = relief_camps(fresh_cache, "Wayanad")
    assert result["camps"] == []
    assert "do not travel to an unlisted location" in result["note"]
    assert relief_camps(empty_cache, "Thrissur")["available"] is False
