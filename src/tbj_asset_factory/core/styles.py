"""Loads style inputs from standards/ and projects/ and resolves them for a category and project."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.style import META_KEYS, GlobalStyle, LayerDocument, LayerKind
from tbj_asset_factory.core.canonical import content_hash
from tbj_asset_factory.core.ids import is_slug
from tbj_asset_factory.core.style_resolver import ResolvedStyle, resolve_style


class StyleFileError(ValueError):
    """A style or project file is missing, unreadable or structurally invalid."""


def read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise StyleFileError(f"missing file: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise StyleFileError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise StyleFileError(f"{path}: top level must be a mapping")
    return data


def load_global_style(settings: Settings) -> GlobalStyle:
    path = settings.standards_dir / "global" / "style.yaml"
    try:
        return GlobalStyle.model_validate(read_yaml(path))
    except ValidationError as exc:
        raise StyleFileError(f"{path}: {_summarise(exc)}") from exc


def global_style_hash(style: GlobalStyle) -> str:
    return content_hash(style.model_dump(mode="json"))


def load_layer(path: Path, expected: LayerKind) -> LayerDocument:
    try:
        document = LayerDocument.model_validate(read_yaml(path))
    except ValidationError as exc:
        raise StyleFileError(f"{path}: {_summarise(exc)}") from exc
    if document.layer is not expected:
        raise StyleFileError(f"{path}: expected a {expected.value} layer, found {document.layer.value}")
    expected_name = path.parent.name if expected is LayerKind.dimension else path.stem
    if document.name != expected_name:
        raise StyleFileError(f"{path}: name '{document.name}' must match '{expected_name}'")
    return document


def available_categories(settings: Settings) -> list[str]:
    return sorted(path.stem for path in (settings.standards_dir / "categories").glob("*.yaml"))


def available_projects(settings: Settings) -> list[str]:
    return sorted(path.stem for path in settings.projects_dir.glob("*.yaml"))


def load_projects(settings: Settings) -> list[LayerDocument]:
    return [load_layer(settings.projects_dir / f"{slug}.yaml", LayerKind.project) for slug in available_projects(settings)]


def resolve_for(settings: Settings, category: str, project: str | None = None) -> ResolvedStyle:
    """Effective style for one category, optionally refined by one project's export settings."""
    if not is_slug(category):
        raise StyleFileError(f"invalid category name '{category}'")
    if project is not None and not is_slug(project):
        raise StyleFileError(f"invalid project name '{project}'")

    style = load_global_style(settings)
    category_doc = load_layer(settings.standards_dir / "categories" / f"{category}.yaml", LayerKind.category)
    dimension_doc = load_layer(
        settings.standards_dir / category_doc.dimension / "dimension.yaml", LayerKind.dimension
    )

    layers = [dimension_doc, category_doc]
    if project is not None:
        layers.append(load_layer(settings.projects_dir / f"{project}.yaml", LayerKind.project))

    global_sections = {key: value for key, value in style.model_dump(mode="json").items() if key not in META_KEYS}
    return resolve_style(
        style_id=style.style_id,
        version=style.version,
        global_sections=global_sections,
        overridable=frozenset(style.override_policy.overridable_sections),
        layers=layers,
    )


def _summarise(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "(root)"
        parts.append(f"{location}: {error['msg']}")
    return "; ".join(parts)
