"""Deterministic checks on a built model: triangle budget, wheel count, mirror symmetry, size against researched
dimensions, and material coverage. Findings are recorded; error findings block publication (brief §9).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from tbj_asset_factory.contracts.review import ReviewFinding

SYMMETRY_TOLERANCE_M = 0.001
SIZE_TOLERANCE_FRACTION = 0.05
INTERIOR_SLOT = "interior"
# Blender axis (size index) to the researched dimension it must match: width is X, length is Y, height is Z.
SIZE_AXES = (("X", "width"), ("Y", "length"), ("Z", "height"))


def check_geometry(
    stats: Mapping[str, Any],
    *,
    triangle_budget: tuple[int, int],
    wheel_count: int,
    dimensions: Mapping[str, float],
    material_slots: Iterable[str],
) -> list[ReviewFinding]:
    findings: list[ReviewFinding] = []

    low, high = triangle_budget
    total = int(stats["triangles_total"])
    if not low <= total <= high:
        findings.append(
            _finding("error", "model", f"triangle count {total} is outside the budget {low}-{high}",
                     "adjust segment counts or the detail level in the geometry profile")
        )

    if int(stats["wheel_count"]) != wheel_count:
        findings.append(
            _finding("error", "wheels", f"model has {stats['wheel_count']} wheels, expected {wheel_count}",
                     "check the wheel layout in the wheels module")
        )

    symmetry = float(stats["symmetry_max_error"])
    if symmetry > SYMMETRY_TOLERANCE_M:
        findings.append(
            _finding("error", "symmetry", f"mirror error {symmetry:.4f} m exceeds {SYMMETRY_TOLERANCE_M} m",
                     "the model must be symmetric about the X axis")
        )

    size = stats["size"]
    for index, (axis, key) in enumerate(SIZE_AXES):
        expected = float(dimensions[key])
        actual = float(size[index])
        if abs(actual - expected) > SIZE_TOLERANCE_FRACTION * expected:
            findings.append(
                _finding("error", "size",
                         f"{axis} extent {actual:.3f} m differs from {key} {expected:.3f} m by more than "
                         f"{SIZE_TOLERANCE_FRACTION:.0%}",
                         "check the body and cabin proportions against the researched dimensions")
            )

    used = set(stats["materials_used"])
    for slot in material_slots:
        if slot == INTERIOR_SLOT:
            continue
        if slot not in used:
            findings.append(
                _finding("error", "materials", f"material slot '{slot}' is not used by any part",
                         "assign the slot in the body, cabin or detail modules")
            )
    if INTERIOR_SLOT in set(material_slots):
        findings.append(
            _finding("warning", "interior", "the interior is not modelled yet",
                     "interior modelling arrives with a later milestone")
        )

    return findings


def _finding(severity: str, component: str, issue: str, correction: str) -> ReviewFinding:
    return ReviewFinding(
        severity=severity,  # type: ignore[arg-type]
        component=component,
        issue=issue,
        suggested_correction=correction,
        source="deterministic",
    )
