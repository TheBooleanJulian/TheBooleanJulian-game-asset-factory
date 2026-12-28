"""Identifier rules shared by contracts, storage and the CLI."""

from __future__ import annotations

import re

SLUG_PATTERN = r"^[a-z][a-z0-9_]*$"
# Geometry profile ids may use hyphens, e.g. "vehicle-default".
PROFILE_ID_PATTERN = r"^[a-z][a-z0-9_-]*$"
LAYER_NAME_PATTERN = r"^[a-z0-9][a-z0-9_]*$"
ASSET_ID_PATTERN = r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$"
SEMVER_PATTERN = r"^\d+\.\d+\.\d+$"

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def slugify(text: str) -> str:
    """Turn a human name into an id token: 'Corolla Altis' -> 'corolla_altis'."""
    return _NON_ALNUM.sub("_", text.strip().lower()).strip("_")


def category_of(asset_id: str) -> str:
    """The category is the first segment of an asset id: 'vehicle_honda_civic' -> 'vehicle'."""
    return asset_id.split("_", 1)[0]


def is_slug(value: str) -> bool:
    return re.fullmatch(SLUG_PATTERN, value) is not None
