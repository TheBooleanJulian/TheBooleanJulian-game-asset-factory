"""Pure style inheritance: global -> dimension -> category -> project, with explicit precedence.

No file I/O here. core/styles.py loads the layers; this module merges them and reports problems.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbj_asset_factory.contracts.style import PRECEDENCE, LayerDocument
from tbj_asset_factory.core.canonical import content_hash


@dataclass(frozen=True)
class StyleIssue:
    layer: str
    section: str
    code: str
    message: str


# Project layers carry a game's export settings only. They may not refine geometry or image rules.
PROJECT_OVERRIDABLE = frozenset({"export"})


class StyleResolutionError(ValueError):
    """One or more layers tried to change something they may not change."""

    def __init__(self, issues: Sequence[StyleIssue]) -> None:
        self.issues = tuple(issues)
        super().__init__("; ".join(f"{issue.layer}: {issue.message}" for issue in self.issues))


@dataclass(frozen=True)
class OverrideRecord:
    """A value set by a lower layer that replaced a different earlier value."""

    layer: str
    path: str
    previous: Any
    value: Any


@dataclass(frozen=True)
class ResolvedStyle:
    style_id: str
    version: str
    sections: Mapping[str, Any]
    provenance: Mapping[str, str]
    overrides: tuple[OverrideRecord, ...]
    layers: tuple[str, ...]

    @property
    def content_hash(self) -> str:
        """Identifies the exact effective style. Recorded on every asset version."""
        return content_hash({"style_id": self.style_id, "version": self.version, "sections": self.sections})


def resolve_style(
    *,
    style_id: str,
    version: str,
    global_sections: Mapping[str, Mapping[str, Any]],
    overridable: frozenset[str],
    layers: Sequence[LayerDocument],
) -> ResolvedStyle:
    """Merge the layers over the global style.

    Global sections are locked. A layer may only add or refine sections listed in `overridable`.
    Any other attempt is reported as a StyleIssue and nothing is returned.
    """
    issues: list[StyleIssue] = []

    ordered = sorted(layers, key=lambda layer: PRECEDENCE.index(layer.layer))
    seen: set[str] = set()
    for layer in ordered:
        if layer.layer.value in seen:
            issues.append(
                StyleIssue(f"{layer.layer.value}:{layer.name}", "", "duplicate_layer", "only one layer of each kind may apply")
            )
        seen.add(layer.layer.value)

    effective: dict[str, Any] = {name: copy.deepcopy(dict(body)) for name, body in global_sections.items()}
    provenance: dict[str, str] = {name: "global" for name in global_sections}
    overrides: list[OverrideRecord] = []
    locked = frozenset(global_sections)

    for layer in ordered:
        label = f"{layer.layer.value}:{layer.name}"
        for section, body in layer.sections.items():
            if section in locked:
                issues.append(
                    StyleIssue(
                        label,
                        section,
                        "locked_section",
                        f"'{section}' is part of the global visual identity and cannot be overridden",
                    )
                )
            elif section not in overridable:
                issues.append(
                    StyleIssue(label, section, "not_overridable", f"'{section}' is not an overridable section")
                )
            elif layer.layer.value == "project" and section not in PROJECT_OVERRIDABLE:
                issues.append(
                    StyleIssue(
                        label,
                        section,
                        "project_export_only",
                        f"project layers may only set export settings; '{section}' belongs to the category layer",
                    )
                )
            else:
                target = effective.setdefault(section, {})
                _merge(target, body, section, label, overrides)
                provenance[section] = label

    if issues:
        raise StyleResolutionError(issues)

    return ResolvedStyle(
        style_id=style_id,
        version=version,
        sections=effective,
        provenance=provenance,
        overrides=tuple(overrides),
        layers=tuple(f"{layer.layer.value}:{layer.name}" for layer in ordered),
    )


def _merge(target: dict[str, Any], incoming: Mapping[str, Any], path: str, layer: str, overrides: list[OverrideRecord]) -> None:
    for key, value in incoming.items():
        here = f"{path}.{key}"
        current = target.get(key)
        if isinstance(value, Mapping) and isinstance(current, dict):
            _merge(current, value, here, layer, overrides)
            continue
        if key in target and target[key] != value:
            overrides.append(OverrideRecord(layer=layer, path=here, previous=target[key], value=value))
        target[key] = copy.deepcopy(value)
