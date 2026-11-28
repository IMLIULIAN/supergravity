"""Externalized selector loader with optional user overrides in ~/.supergravity/selectors.yaml."""
from __future__ import annotations

from copy import deepcopy
from importlib import resources
from pathlib import Path
from typing import Any

import yaml


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = deepcopy(value)
    return merged


def load_selectors(override_path: Path | None = None) -> dict[str, Any]:
    """Load bundled selectors.yaml and merge optional user overrides."""
    raw = resources.files("supergravity.core").joinpath("selectors.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(raw) or {}
    if override_path and override_path.is_file():
        try:
            user_data = yaml.safe_load(override_path.read_text(encoding="utf-8")) or {}
            if isinstance(user_data, dict):
                data = _deep_merge(data, user_data)
        except Exception:
            pass
    return data
