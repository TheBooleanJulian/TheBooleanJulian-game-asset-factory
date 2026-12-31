"""Project export profiles: destination layout, Godot import conventions and export formats.

A project layer may only set the `export` section (enforced by core/style_resolver.py), so these settings never
fork the global visual identity. The game checkout path itself is never stored in the repository: it comes from
the environment (TBJ_DEST_<PROJECT>) or a CLI override at publish time.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationError, field_validator

from tbj_asset_factory.contracts.common import StrictModel
from tbj_asset_factory.core.style_resolver import ResolvedStyle

FORMATS = ("glb", "png")
GODOT_IMPORT_ROOT_PATTERN = r"^res://[A-Za-z0-9_.\-/]+$"


class DestinationConfig(StrictModel):
    """Where a game keeps published factory assets, relative to the game checkout root."""

    directory: str = Field(min_length=1, max_length=200)

    @field_validator("directory")
    @classmethod
    def _safe_relative_path(cls, value: str) -> str:
        if not value or value.startswith("/") or value.endswith("/") or "\\" in value:
            raise ValueError("destination.directory must be a relative path without '.', '..' or empty segments")
        parts = value.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise ValueError("destination.directory must be a relative path without '.', '..' or empty segments")
        return value


class GodotConfig(StrictModel):
    """Godot import conventions. Paths in the project-side manifest use this res:// root."""

    import_root: str = Field(pattern=GODOT_IMPORT_ROOT_PATTERN, max_length=200)

    @field_validator("import_root")
    @classmethod
    def _clean_import_root(cls, value: str) -> str:
        path = value[len("res://") :].rstrip("/")
        if not path or ".." in path.split("/") or any(part in ("", ".") for part in path.split("/")):
            raise ValueError("godot.import_root must be a plain res:// folder without '.', '..' or empty segments")
        return "res://" + path


class ExportConfig(StrictModel):
    formats: list[Literal["glb", "png"]] = Field(min_length=1)
    metres_per_unit: float | None = Field(default=None, gt=0)
    destination: DestinationConfig
    godot: GodotConfig | None = None
    thumbnail_px: int = Field(default=256, ge=32, le=1024)

    @field_validator("formats")
    @classmethod
    def _unique_formats(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("formats must be unique")
        return value


class ProjectProfileError(ValueError):
    """The project's export profile is missing or malformed."""


def load_export_config(style: ResolvedStyle) -> ExportConfig:
    section = style.sections.get("export")
    if not isinstance(section, dict):
        raise ProjectProfileError("the resolved style has no 'export' section for this project")
    try:
        return ExportConfig.model_validate(section)
    except ValidationError as exc:
        raise ProjectProfileError(_summarise(exc)) from exc


def check_export_config(style: ResolvedStyle) -> list[str]:
    try:
        load_export_config(style)
    except ProjectProfileError as exc:
        return [f"export profile is invalid: {exc}"]
    return []


def _summarise(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "(root)"
        parts.append(f"{location}: {error['msg']}")
    return "; ".join(parts)
