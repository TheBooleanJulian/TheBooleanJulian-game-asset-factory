"""Sprite pipeline, specification stage.

Checks a sprite specification against the resolved 2D style (image settings and profiles) and builds the
category-independent asset record. The 2D settings come from standards/2d/dimension.yaml and the sprite category
layer; a project layer can only change export settings.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import Field, ValidationError, model_validator

from tbj_asset_factory.contracts.common import AssetRecord, ProductionPolicy, StrictModel, StyleRef
from tbj_asset_factory.contracts.sprite import SpriteSpec
from tbj_asset_factory.core.style_resolver import ResolvedStyle
from tbj_asset_factory.processors.image import RGB, hex_to_rgb

CATEGORY = "sprite"
PIPELINE = "sprite"
BACKGROUND_PATTERN = r"^(transparent|#[0-9A-Fa-f]{6})$"
TRANSPARENT = "transparent"


class ImageSettings(StrictModel):
    colour_space: Literal["sRGB"]
    format: Literal["PNG"]
    bit_depth: Literal[8]
    min_canvas_px: int = Field(ge=8, le=4096)
    max_canvas_px: int = Field(ge=8, le=8192)

    @model_validator(mode="after")
    def _ordered(self) -> ImageSettings:
        if self.min_canvas_px > self.max_canvas_px:
            raise ValueError("min_canvas_px must not exceed max_canvas_px")
        return self


class SpriteProfile(StrictModel):
    width: int = Field(ge=8, le=4096)
    height: int = Field(ge=8, le=4096)
    background: str = Field(pattern=BACKGROUND_PATTERN)
    padding_percent: float = Field(ge=0, le=40)

    @property
    def transparent(self) -> bool:
        return self.background == TRANSPARENT

    @property
    def background_rgb(self) -> RGB:
        if self.transparent:
            raise ValueError("a transparent profile has no solid background colour")
        return hex_to_rgb(self.background)

    @property
    def canvas(self) -> tuple[int, int]:
        return (self.width, self.height)

    def padding_px(self) -> tuple[int, int]:
        return (
            round(self.width * self.padding_percent / 100),
            round(self.height * self.padding_percent / 100),
        )

    @property
    def content_box(self) -> tuple[int, int]:
        pad_x, pad_y = self.padding_px()
        box = (self.width - 2 * pad_x, self.height - 2 * pad_y)
        if box[0] <= 0 or box[1] <= 0:
            raise ValueError("padding leaves no room for the sprite content")
        return box

    @property
    def content_rect(self) -> tuple[int, int, int, int]:
        """The allowed content area as (left, top, right, bottom)."""
        pad_x, pad_y = self.padding_px()
        return (pad_x, pad_y, self.width - pad_x, self.height - pad_y)


def _image_section(style: ResolvedStyle) -> Mapping[str, Any]:
    section = style.sections.get("image")
    return section if isinstance(section, dict) else {}


def _profiles(style: ResolvedStyle) -> Mapping[str, Any]:
    profiles = _image_section(style).get("profiles")
    return profiles if isinstance(profiles, dict) else {}


def load_image_settings(style: ResolvedStyle) -> ImageSettings:
    section = style.sections.get("image")
    if not isinstance(section, dict):
        raise ValueError("the resolved style has no 'image' section for this category")
    data = {key: value for key, value in section.items() if key != "profiles"}
    return ImageSettings.model_validate(data)


def load_profile(style: ResolvedStyle, profile_id: str) -> SpriteProfile:
    """Validated image profile within the image settings' canvas limits."""
    settings = load_image_settings(style)
    profile = SpriteProfile.model_validate(_profiles(style)[profile_id])
    if not (settings.min_canvas_px <= profile.width <= settings.max_canvas_px):
        raise ValueError(
            f"width {profile.width} is outside {settings.min_canvas_px}..{settings.max_canvas_px} px"
        )
    if not (settings.min_canvas_px <= profile.height <= settings.max_canvas_px):
        raise ValueError(
            f"height {profile.height} is outside {settings.min_canvas_px}..{settings.max_canvas_px} px"
        )
    _ = profile.content_box  # raises ValueError when padding leaves no content area
    return profile


def check_style_profiles(style: ResolvedStyle) -> list[str]:
    """The image settings and every image profile in the resolved style must be well formed."""
    problems: list[str] = []
    try:
        settings = load_image_settings(style)
    except (ValidationError, ValueError) as exc:
        return [f"image settings are invalid: {_first_error(exc)}"]
    profiles = _profiles(style)
    if not profiles:
        return ["no image profiles are defined in the image section"]
    for profile_id in profiles:
        try:
            profile = SpriteProfile.model_validate(profiles[profile_id])
            if not (settings.min_canvas_px <= profile.width <= settings.max_canvas_px):
                raise ValueError(f"width {profile.width} is outside {settings.min_canvas_px}..{settings.max_canvas_px} px")
            if not (settings.min_canvas_px <= profile.height <= settings.max_canvas_px):
                raise ValueError(f"height {profile.height} is outside {settings.min_canvas_px}..{settings.max_canvas_px} px")
            _ = profile.content_box
        except (ValidationError, ValueError) as exc:
            problems.append(f"image profile '{profile_id}' is invalid: {_first_error(exc)}")
    return problems


def check_against_style(spec: SpriteSpec, style: ResolvedStyle) -> list[str]:
    profiles = _profiles(style)
    if spec.profile not in profiles:
        known = ", ".join(sorted(profiles)) or "none"
        return [f"image profile '{spec.profile}' is not defined in the resolved style (known: {known})"]
    try:
        load_profile(style, spec.profile)
    except (ValidationError, ValueError) as exc:
        return [f"image profile '{spec.profile}' is invalid: {_first_error(exc)}"]
    return []


def describe(spec: SpriteSpec, style: ResolvedStyle) -> list[str]:
    profile = load_profile(style, spec.profile)
    background = "transparent" if profile.transparent else profile.background
    lines = [
        f"image profile {spec.profile}: {profile.width}x{profile.height} px, {background}, "
        f"padding {profile.padding_percent:g}%",
    ]
    try:
        settings = load_image_settings(style)
        lines.append(f"output: {settings.format}, {settings.colour_space}, {settings.bit_depth}-bit")
    except (ValidationError, ValueError):
        pass
    if spec.derived_from is not None:
        source = spec.derived_from
        lines.append(f"source image: {source.asset_id} v{source.version} ({source.view.value} view)")
    if spec.notes:
        lines.append(f"notes: {len(spec.notes)}")
    return lines


def to_asset_record(spec: SpriteSpec, project: str | None, style: ResolvedStyle) -> AssetRecord:
    return AssetRecord(
        asset_id=spec.asset_id,
        name=spec.name,
        category=CATEGORY,
        subcategory=spec.profile,
        project=project,
        style=StyleRef(profile=style.style_id, version=style.version),
        production=ProductionPolicy(pipeline=PIPELINE),
        deliverables=list(spec.export_targets),
        metadata={
            "profile": spec.profile,
            "description": spec.description,
            "tags": list(spec.tags),
            "derived_from": spec.derived_from.model_dump(mode="json") if spec.derived_from else None,
        },
        provenance=list(spec.sources),
    )


def _first_error(exc: ValidationError | ValueError) -> str:
    if isinstance(exc, ValidationError):
        return str(exc.errors()[0]["msg"])
    return str(exc)
