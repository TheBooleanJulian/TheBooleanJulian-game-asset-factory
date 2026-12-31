"""Exports the Pydantic contracts as JSON Schema files under schemas/."""

from __future__ import annotations

import json

from pydantic import BaseModel

from tbj_asset_factory.contracts.common import AssetRecord
from tbj_asset_factory.contracts.sprite import SpriteSpec
from tbj_asset_factory.contracts.style import GlobalStyle
from tbj_asset_factory.contracts.vehicle import VehicleSpec

# Relative path under schemas/ -> contract model.
SCHEMA_FILES: dict[str, type[BaseModel]] = {
    "common/asset.schema.json": AssetRecord,
    "common/style.schema.json": GlobalStyle,
    "sprite/sprite.schema.json": SpriteSpec,
    "vehicle/vehicle.schema.json": VehicleSpec,
}


def render_schema(model: type[BaseModel]) -> str:
    """Deterministic JSON text for a model, so committed files can be compared byte for byte."""
    return json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n"
