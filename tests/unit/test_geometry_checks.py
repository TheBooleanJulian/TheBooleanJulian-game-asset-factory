import json
from dataclasses import replace
from pathlib import Path

import pytest

from tbj_asset_factory.blender.runner import BlenderError, BlenderRunner
from tbj_asset_factory.contracts.vehicle import VehicleSpec
from tbj_asset_factory.pipelines.vehicle.geometry import GeometryError, require_dimensions
from tbj_asset_factory.providers.base import ImageRequest, ProviderError
from tbj_asset_factory.providers.render import RenderedViewProvider
from tbj_asset_factory.validators.geometry import check_geometry

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "vehicles"
DIMENSIONS = {"length": 4.3, "width": 1.7, "height": 1.6, "wheelbase": 2.7, "track_width": 1.5}
SLOTS = ["body_paint", "glass", "rubber", "headlight", "taillight", "chrome_trim", "interior"]


def good_stats() -> dict:
    return {
        "triangles_total": 650,
        "wheel_count": 4,
        "symmetry_max_error": 0.0,
        "size": [1.7, 4.3, 1.6],
        "materials_used": ["body_paint", "chrome_trim", "glass", "headlight", "rubber", "taillight"],
    }


def run(stats: dict, **overrides):
    kwargs = {"triangle_budget": (400, 800), "wheel_count": 4, "dimensions": DIMENSIONS, "material_slots": SLOTS}
    kwargs.update(overrides)
    return check_geometry(stats, **kwargs)


def errors(findings) -> list:
    return [finding for finding in findings if finding.severity == "error"]


def test_good_model_passes_with_only_the_interior_warning() -> None:
    findings = run(good_stats())
    assert errors(findings) == []
    assert [(f.severity, f.component) for f in findings] == [("warning", "interior")]


def test_triangle_budget_is_enforced_both_ways() -> None:
    assert [f.component for f in errors(run({**good_stats(), "triangles_total": 900}))] == ["model"]
    assert [f.component for f in errors(run({**good_stats(), "triangles_total": 300}))] == ["model"]


def test_wheel_count_must_match_the_profile() -> None:
    assert [f.component for f in errors(run({**good_stats(), "wheel_count": 3}))] == ["wheels"]


def test_mirror_asymmetry_fails() -> None:
    assert [f.component for f in errors(run({**good_stats(), "symmetry_max_error": 0.01}))] == ["symmetry"]


def test_size_must_match_researched_dimensions_within_five_percent() -> None:
    assert errors(run({**good_stats(), "size": [1.7, 4.3 * 1.04, 1.6]})) == []
    findings = errors(run({**good_stats(), "size": [1.7, 4.3 * 1.10, 1.6]}))
    assert [f.component for f in findings] == ["size"]


def test_unused_material_slot_fails() -> None:
    stats = {**good_stats(), "materials_used": ["body_paint", "rubber", "chrome_trim", "headlight", "taillight"]}
    findings = errors(run(stats))
    assert [f.component for f in findings] == ["materials"]
    assert "glass" in findings[0].issue


def test_unresearched_dimensions_are_refused() -> None:
    spec = VehicleSpec.model_validate(json.loads((FIXTURES / "honda_freed_gb.json").read_text(encoding="utf-8")))
    with pytest.raises(GeometryError, match="not researched"):
        require_dimensions(spec)


def test_researched_dimensions_are_returned() -> None:
    spec = VehicleSpec.model_validate(json.loads((FIXTURES / "testmaker_block.json").read_text(encoding="utf-8")))
    assert require_dimensions(spec) == DIMENSIONS


def test_rendered_provider_serves_the_view_and_refuses_a_missing_one(tmp_path: Path) -> None:
    (tmp_path / "front_ortho.png").write_bytes(b"png-bytes")
    provider = RenderedViewProvider(tmp_path, blender_version="5.3.1")
    request = ImageRequest(asset_id="vehicle_a_b", view="front_ortho", prompt="", width=10, height=10, seed=1)

    result = provider.generate(request)
    assert result.png == b"png-bytes"
    assert result.model == "blender-5.3.1"

    with pytest.raises(ProviderError, match="no render for view 'rear_ortho'"):
        provider.generate(replace(request, view="rear_ortho"))


def test_missing_blender_path_is_reported(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TBJ_BLENDER", str(tmp_path / "missing.exe"))
    with pytest.raises(BlenderError, match="not a file"):
        BlenderRunner.locate()
