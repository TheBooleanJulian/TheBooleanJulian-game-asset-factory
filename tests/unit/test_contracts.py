import copy

import pytest
from pydantic import ValidationError

from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.common import AssetRecord
from tbj_asset_factory.contracts.style import GlobalStyle, locked_sections
from tbj_asset_factory.contracts.vehicle import VehicleSpec
from tbj_asset_factory.core.styles import global_style_hash, load_global_style, resolve_for
from tbj_asset_factory.pipelines.vehicle.specification import check_against_style


def _validate(data: dict) -> VehicleSpec:
    return VehicleSpec.model_validate(data)


def _set_dimension(data: dict, name: str, **measurement) -> dict:
    data = copy.deepcopy(data)
    data["dimensions_m"][name] = measurement
    return data


def test_fixture_with_unknown_dimensions_is_valid(honda_spec: dict) -> None:
    spec = _validate(honda_spec)
    assert spec.unknown_dimensions() == ["length", "width", "height", "wheelbase", "track_width"]


def test_known_dimensions_pass_with_provenance(example_spec: dict) -> None:
    spec = _validate(example_spec)
    assert spec.unknown_dimensions() == []
    assert spec.asset_id == "vehicle_test_motors_example_hatch"


def test_asset_id_must_match_manufacturer_model_and_generation(honda_spec: dict) -> None:
    data = copy.deepcopy(honda_spec)
    data["asset_id"] = "vehicle_honda_civic"
    with pytest.raises(ValidationError, match="asset_id should be"):
        _validate(data)


def test_known_value_needs_source(example_spec: dict) -> None:
    data = _set_dimension(example_spec, "length", value=3.9, confidence="medium", source_ids=[])
    with pytest.raises(ValidationError, match="needs at least one source_id"):
        _validate(data)


def test_known_value_needs_confidence(example_spec: dict) -> None:
    data = _set_dimension(example_spec, "length", value=3.9, confidence="unknown", source_ids=["synthetic_values"])
    with pytest.raises(ValidationError, match="needs a confidence rating"):
        _validate(data)


def test_null_value_must_be_marked_unknown(honda_spec: dict) -> None:
    data = _set_dimension(honda_spec, "length", value=None, confidence="high", source_ids=[])
    with pytest.raises(ValidationError, match="must have confidence 'unknown'"):
        _validate(data)


def test_generated_images_cannot_be_dimension_sources(example_spec: dict) -> None:
    data = copy.deepcopy(example_spec)
    data["sources"].append({"source_id": "concept_art", "kind": "generated"})
    data = _set_dimension(data, "width", value=1.7, confidence="low", source_ids=["concept_art"])
    with pytest.raises(ValidationError, match="generated images are not factual references"):
        _validate(data)


def test_wheelbase_must_be_shorter_than_length(example_spec: dict) -> None:
    data = _set_dimension(example_spec, "wheelbase", value=4.5, confidence="medium", source_ids=["synthetic_values"])
    with pytest.raises(ValidationError, match="wheelbase must be shorter than length"):
        _validate(data)


def test_reference_views_must_be_the_six_required(honda_spec: dict) -> None:
    data = copy.deepcopy(honda_spec)
    data["reference_views"] = data["reference_views"][:-1]
    with pytest.raises(ValidationError, match="six required views"):
        _validate(data)


def test_required_material_slot_is_enforced(honda_spec: dict) -> None:
    data = copy.deepcopy(honda_spec)
    data["material_slots"] = ["glass", "rubber"]
    with pytest.raises(ValidationError, match="missing required slot"):
        _validate(data)


def test_unknown_fields_are_rejected(honda_spec: dict) -> None:
    data = copy.deepcopy(honda_spec)
    data["dimensons_m"] = {}
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _validate(data)


def test_asset_record_category_must_match_asset_id() -> None:
    with pytest.raises(ValidationError, match="does not match asset_id prefix"):
        AssetRecord.model_validate(
            {
                "asset_id": "vehicle_honda_civic",
                "name": "Honda Civic",
                "category": "prop",
                "style": {"profile": "tbj_game_style", "version": "1.0.0"},
                "production": {"pipeline": "vehicle"},
                "deliverables": ["glb"],
            }
        )


def test_global_style_file_is_valid_and_locked_sections_are_its_visual_identity(settings: Settings) -> None:
    style = load_global_style(settings)
    assert style.style_id == "tbj_game_style"
    assert locked_sections() == {"visual_identity", "shading", "colour", "lighting", "presentation", "quality"}


def test_global_style_rejects_overridable_locked_section(settings: Settings) -> None:
    data = load_global_style(settings).model_dump(mode="json")
    data["override_policy"] = {"overridable_sections": ["colour"]}
    with pytest.raises(ValidationError, match="cannot also be listed as overridable"):
        GlobalStyle.model_validate(data)


def test_vehicle_profile_resolves_and_budget_is_checked(settings: Settings, honda_spec: dict) -> None:
    style = resolve_for(settings, "vehicle", "straits_run")
    spec = _validate(honda_spec)
    assert check_against_style(spec, style) == []
    assert style.sections["export"]["formats"] == ["glb", "png"]
    assert global_style_hash(load_global_style(settings))


def test_unknown_geometry_profile_is_reported(settings: Settings, honda_spec: dict) -> None:
    style = resolve_for(settings, "vehicle")
    data = copy.deepcopy(honda_spec)
    data["geometry_profile"] = "hero-car"
    problems = check_against_style(_validate(data), style)
    assert problems and "not defined in the resolved style" in problems[0]
