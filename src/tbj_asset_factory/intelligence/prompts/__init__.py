"""Prompt templates. Bump PROMPT_VERSION whenever a template's wording changes; it is part of every output's input hash."""

from __future__ import annotations

from pathlib import Path

from tbj_asset_factory.contracts.vehicle import VehicleSpec

PROMPT_VERSION = "reference_view@1"
_REFERENCE_VIEW_TEMPLATE = Path(__file__).with_name("reference_view.txt")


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
