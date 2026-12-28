import copy

import pytest
from pydantic import ValidationError

from tbj_asset_factory.config import Settings
from tbj_asset_factory.core.style_resolver import ResolvedStyle
from tbj_asset_factory.core.styles import resolve_for
from tbj_asset_factory.intelligence.prompts import render_reference_prompt
from tbj_asset_factory.contracts.vehicle import VehicleSpec
from tbj_asset_factory.pipelines.vehicle.reference import ReferenceLayout, check_layout, load_layout

VALID = {
    "canvas_width": 2400,
    "canvas_height": 1600,
    "margin_px": 40,
    "columns": 3,
    "rows": 2,
    "label_height_px": 48,
    "background": "#808080",
    "view_order": ["front_ortho", "rear_ortho", "left_ortho", "right_ortho", "top_ortho", "perspective"],
}


def test_vehicle_layout_geometry(settings: Settings) -> None:
    layout = load_layout(resolve_for(settings, "vehicle", "straits_run"))
    assert layout.cell_width == 746
    assert layout.cell_height == 740
    assert layout.view_box == (746, 692)
    assert layout.background_rgb == (128, 128, 128)


def test_view_order_must_name_each_required_view_once() -> None:
    data = copy.deepcopy(VALID)
    data["view_order"] = ["front_ortho", "front_ortho", "left_ortho", "right_ortho", "top_ortho", "perspective"]
    with pytest.raises(ValidationError, match="six required views"):
        ReferenceLayout.model_validate(data)


def test_grid_must_fit_the_views() -> None:
    data = copy.deepcopy(VALID)
    data["columns"] = 2
    with pytest.raises(ValidationError, match="columns x rows"):
        ReferenceLayout.model_validate(data)


def test_margins_cannot_consume_the_canvas() -> None:
    data = copy.deepcopy(VALID)
    data["margin_px"] = 510  # cells 35px tall, less than the 48px label: no room for the view
    with pytest.raises(ValidationError, match="no room"):
        ReferenceLayout.model_validate(data)


def test_background_must_be_hex() -> None:
    data = copy.deepcopy(VALID)
    data["background"] = "neutral_grey"
    with pytest.raises(ValidationError):
        ReferenceLayout.model_validate(data)


def test_check_layout_reports_a_broken_style_section() -> None:
    style = ResolvedStyle(
        style_id="tbj_game_style",
        version="1.1.0",
        sections={"reference": {"canvas_width": 2400}},
        provenance={},
        overrides=(),
        layers=(),
    )
    problems = check_layout(style)
    assert problems and problems[0].startswith("reference layout is invalid")


def test_prompt_names_the_vehicle_view_and_background(honda_spec: dict) -> None:
    spec = VehicleSpec.model_validate(honda_spec)
    prompt = render_reference_prompt(spec, "left_ortho", "#808080")
    assert "Honda Freed" in prompt
    assert "left ortho" in prompt
    assert "#808080" in prompt
    assert render_reference_prompt(spec, "left_ortho", "#808080") == prompt


def test_prompt_handles_missing_generation(example_spec: dict) -> None:
    spec = VehicleSpec.model_validate(example_spec)
    assert "generation not specified" in render_reference_prompt(spec, "front_ortho", "#808080")
