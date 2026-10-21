from mcp_servers.cyclone_model.tools import LABEL, estimate, load_model


def fake_model(features: dict[str, float]) -> dict:
    return {"max_wind_kt": features["pressure_drop_hpa"] * 2}


def test_unconfigured_model_refuses() -> None:
    result = estimate(None, {"pressure_drop_hpa": 30})
    assert result["available"] is False
    assert result["label"] == LABEL


def test_every_result_is_labelled_experimental() -> None:
    result = estimate(fake_model, {"pressure_drop_hpa": 30.0})
    assert result["estimate"] == {"max_wind_kt": 60.0}
    assert result["experimental"] is True
    assert "not an official forecast" in result["label"]


def test_bad_features_and_model_errors_are_reported() -> None:
    assert "invalid" in estimate(fake_model, {"pressure_drop_hpa": float("nan")})["error"]
    assert "none given" in estimate(fake_model, {})["error"]
    assert "model failed" in estimate(fake_model, {"other": 1.0})["error"]


def test_load_model_from_entrypoint() -> None:
    assert load_model(None) is None
    assert load_model("math:sqrt")(4) == 2
