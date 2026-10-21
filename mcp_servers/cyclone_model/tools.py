"""estimate_cyclone_intensity: the author's published research model, exposed as a tool.

The model itself lives outside this repo. Point CYCLONE_MODEL_ENTRYPOINT at a
callable "package.module:function" that takes a dict of numeric features and
returns a dict (for example {"intensity_category": "...", "max_wind_kt": 85}).
Every result is labelled experimental, and the tool refuses to run without
a configured model rather than guessing.
"""

import importlib
import math
import os
from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import MCPServer

LABEL = (
    "EXPERIMENTAL research model output. This is not an official forecast. "
    "Follow IMD cyclone bulletins (https://mausam.imd.gov.in) and KSDMA instructions."
)

Model = Callable[[dict[str, float]], dict[str, Any]]


def load_model(entrypoint: str | None) -> Model | None:
    if not entrypoint:
        return None
    module_name, _, func_name = entrypoint.partition(":")
    if not func_name:
        raise ValueError("CYCLONE_MODEL_ENTRYPOINT must look like 'package.module:function'")
    return getattr(importlib.import_module(module_name), func_name)


def estimate(model: Model | None, features: dict[str, float]) -> dict[str, Any]:
    if model is None:
        return {"available": False, "label": LABEL, "message": "No research model is configured."}
    bad = [k for k, v in features.items() if not isinstance(v, int | float) or not math.isfinite(v)]
    if bad or not features:
        return {
            "available": True,
            "label": LABEL,
            "error": f"features must be finite numbers; invalid: {bad or 'none given'}",
        }
    try:
        output = model(features)
    except Exception as exc:  # the model is third-party code; report, never crash the server
        return {"available": True, "label": LABEL, "error": f"model failed: {exc}"}
    return {"available": True, "label": LABEL, "experimental": True, "estimate": output}


def register(server: MCPServer, model: Model | None = None) -> None:
    model = model if model is not None else load_model(os.environ.get("CYCLONE_MODEL_ENTRYPOINT"))

    @server.tool(
        description=(
            "EXPERIMENTAL research model that estimates cyclone intensity from numeric "
            "features. Not an official forecast; only use when the user explicitly asks for "
            "the research model, and always repeat its label."
        )
    )
    def estimate_cyclone_intensity(features: dict[str, float]) -> dict[str, Any]:
        return estimate(model, features)
