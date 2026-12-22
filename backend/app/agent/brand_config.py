# backend/app/agent/brand_config.py
from functools import lru_cache
import json
from pathlib import Path
from typing import Any


@lru_cache
def _load_brands() -> dict[str, dict[str, Any]]:
    candidates = [
        Path("data/brands.json"),
        Path("../data/brands.json"),
        Path(__file__).resolve().parents[3] / "data" / "brands.json",
    ]
    for path in candidates:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    return {
        "default": {
            "tone": "polite, concise, helpful",
            "allowed_actions": ["reattempt", "address_update", "prepaid", "rto"],
            "languages": ["en", "hinglish", "hi", "ta"],
            "support_contact": "Dellivery Support",
        }
    }


def get_brand_config(brand_name: str | None) -> dict[str, Any]:
    brands = _load_brands()
    default_cfg = brands["default"]
    if not brand_name:
        return default_cfg
    return brands.get(brand_name, default_cfg)


def list_brand_configs() -> dict[str, dict[str, Any]]:
    return _load_brands()