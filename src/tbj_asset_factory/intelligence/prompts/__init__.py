"""Prompt templates. Bump PROMPT_VERSION whenever a template's wording changes; it is part of every output's input hash."""

from __future__ import annotations

from pathlib import Path

from tbj_asset_factory.contracts.sprite import SpriteSpec
from tbj_asset_factory.contracts.vehicle import VehicleSpec
from tbj_asset_factory.pipelines.sprite.specification import SpriteProfile

PROMPT_VERSION = "reference_view@1"
SPRITE_PROMPT_VERSION = "sprite_image@1"
_REFERENCE_VIEW_TEMPLATE = Path(__file__).with_name("reference_view.txt")
_SPRITE_TEMPLATE = Path(__file__).with_name("sprite_image.txt")


def render_reference_prompt(spec: VehicleSpec, view: str, background: str) -> str:
    template = _REFERENCE_VIEW_TEMPLATE.read_text(encoding="utf-8")
    return template.format(
        manufacturer=spec.manufacturer,
        model=spec.model,
        generation=spec.generation or "generation not specified",
        body_type=spec.body_type.value,
        view=view.replace("_", " "),
        background=background,
    ).strip()


def render_sprite_prompt(spec: SpriteSpec, profile: SpriteProfile) -> str:
    template = _SPRITE_TEMPLATE.read_text(encoding="utf-8")
    background = "transparent background" if profile.transparent else f"opaque background {profile.background}"
    return template.format(
        name=spec.name,
        asset_id=spec.asset_id,
        profile=spec.profile,
        width=profile.width,
        height=profile.height,
        background=background,
        description=spec.description,
    ).strip()
