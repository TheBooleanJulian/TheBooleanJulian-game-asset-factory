import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.sprite import SpriteSpec
from tbj_asset_factory.core.project_profiles import (
    DestinationConfig,
    ExportConfig,
    GodotConfig,
    ProjectProfileError,
    check_export_config,
    load_export_config,
)
from tbj_asset_factory.core.style_resolver import StyleResolutionError
from tbj_asset_factory.core.styles import global_style_hash, load_global_style, resolve_for
from tbj_asset_factory.pipelines.sprite.specification import (
    ImageSettings,
    SpriteProfile,
    check_against_style,
    check_style_profiles,
    describe,
    load_image_settings,
    load_profile,
    to_asset_record,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sprites" / "testmaker_badge.json"
LOCKED = ("visual_identity", "shading", "colour", "lighting", "presentation", "quality")


def _fixture_data() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_valid_sprite_spec_builds_a_sprite_asset_record(settings: Settings) -> None:
    spec = SpriteSpec.model_validate(_fixture_data())
    assert spec.profile == "icon"

    style = resolve_for(settings, "sprite", "straits_run")
    assert check_against_style(spec, style) == []
    record = to_asset_record(spec, "straits_run", style)

    assert record.category == "sprite"
    assert record.subcategory == "icon"
    assert record.production.pipeline == "sprite"
    assert record.deliverables == list(spec.export_targets)
    assert record.metadata["profile"] == "icon"
    assert record.metadata["tags"] == ["test", "ui"]
    assert record.metadata["derived_from"] is None
    assert record.provenance == list(spec.sources)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"asset_id": "ui_test_badge"}, "must start with 'sprite_'"),
        ({"tags": ["test", "Test"]}, "must be lowercase"),
        ({"tags": ["test", "test"]}, "tags must be unique"),
        ({"export_targets": ["image", "image"]}, "export_targets must be unique"),
        ({"derived_from": {"asset_id": "sprite_testmaker_badge", "version": 1, "view": "perspective"}}, "point at the sprite itself"),
        ({"unknown_field": 1}, "Extra inputs are not permitted"),
    ],
)
def test_invalid_sprite_specs_are_rejected(change: dict, message: str) -> None:
    data = _fixture_data()
    if "unknown_field" in change:
        data.update(change)
    else:
        data.update(change)
    if "export_targets" in change:
        data["export_targets"] = change["export_targets"]
    with pytest.raises(ValidationError, match=message):
        SpriteSpec.model_validate(data)


def test_sprite_style_resolves_image_settings_and_profiles(settings: Settings) -> None:
    for project in ("straits_run", "shin_sekai"):
        style = resolve_for(settings, "sprite", project)
        assert check_style_profiles(style) == []
        image = load_image_settings(style)
        assert image == ImageSettings(
            colour_space="sRGB", format="PNG", bit_depth=8, min_canvas_px=16, max_canvas_px=4096
        )
        icon = load_profile(style, "icon")
        assert (icon.width, icon.height, icon.background, icon.padding_percent) == (256, 256, "transparent", 12)
        texture = load_profile(style, "texture")
        assert (texture.width, texture.height, texture.background, texture.padding_percent) == (1024, 1024, "#808080", 0)
        assert texture.background_rgb == (128, 128, 128)
        assert load_profile(style, "sprite").canvas == (512, 512)

    spec = SpriteSpec.model_validate(_fixture_data())
    style = resolve_for(settings, "sprite", "straits_run")
    lines = describe(spec, style)
    assert any("256x256" in line for line in lines)
    assert any("PNG, sRGB, 8-bit" in line for line in lines)


def test_unknown_or_invalid_sprite_profile_is_reported(settings: Settings) -> None:
    style = resolve_for(settings, "sprite", "straits_run")
    data = _fixture_data()
    data["profile"] = "hero_icon"
    problems = check_against_style(SpriteSpec.model_validate(data), style)
    assert problems and "not defined in the resolved style" in problems[0]


def test_profile_defaults_validate_bounds_and_padding() -> None:
    with pytest.raises(ValidationError):
        SpriteProfile.model_validate({"width": 256, "height": 256, "background": "transparent", "padding_percent": 45})
    with pytest.raises(ValidationError):
        SpriteProfile.model_validate({"width": 256, "height": 256, "background": "#12345", "padding_percent": 5})
    with pytest.raises(ValueError, match="no solid background"):
        _ = SpriteProfile.model_validate(
            {"width": 64, "height": 64, "background": "transparent", "padding_percent": 5}
        ).background_rgb


def test_projects_share_global_identity_and_only_refine_export(settings: Settings, factory_root: Path) -> None:
    straits = resolve_for(settings, "sprite", "straits_run")
    shin = resolve_for(settings, "sprite", "shin_sekai")
    assert global_style_hash(load_global_style(settings))
    for section in LOCKED:
        assert straits.sections[section] == shin.sections[section]
    assert straits.sections["image"] == shin.sections["image"]

    project_file = factory_root / "projects" / "shin_sekai.yaml"
    project_file.write_text(
        project_file.read_text(encoding="utf-8").replace("thumbnail_px: 256", "thumbnail_px: 128"),
        encoding="utf-8",
    )
    changed = resolve_for(settings, "sprite", "shin_sekai")
    for section in LOCKED:
        assert straits.sections[section] == changed.sections[section]
    assert straits.sections["image"] == changed.sections["image"]
    assert changed.sections["export"]["thumbnail_px"] == 128
    assert changed.content_hash != straits.content_hash
    assert load_export_config(changed).thumbnail_px == 128


def test_project_layer_cannot_override_image_settings(settings: Settings, factory_root: Path) -> None:
    project_file = factory_root / "projects" / "straits_run.yaml"
    text = project_file.read_text(encoding="utf-8").replace(
        "sections:\n  export:", "sections:\n  image:\n    colour_space: sRGB\n  export:"
    )
    project_file.write_text(text, encoding="utf-8")
    with pytest.raises(StyleResolutionError) as excinfo:
        resolve_for(settings, "sprite", "straits_run")
    assert excinfo.value.issues[0].code == "project_export_only"
    assert excinfo.value.issues[0].section == "image"


def test_export_profile_validation_rejects_unsafe_destinations() -> None:
    for bad in ("/absolute", "../up", "a/../b", "a\\b", "", ".", "a//b"):
        with pytest.raises(ValidationError):
            DestinationConfig.model_validate({"directory": bad})
    for bad in ("res://../x", "http://example/x", "res://", "res://a//b"):
        with pytest.raises(ValidationError):
            GodotConfig.model_validate({"import_root": bad})
    with pytest.raises(ValidationError):
        ExportConfig.model_validate(
            {
                "formats": ["glb", "glb"],
                "destination": {"directory": "public/assets/factory"},
                "godot": {"import_root": "res://assets/factory"},
            }
        )
    with pytest.raises(ValidationError):
        ExportConfig.model_validate({"formats": [], "destination": {"directory": "public/assets/factory"}})


def test_real_projects_have_valid_export_profiles(settings: Settings) -> None:
    for project in ("straits_run", "shin_sekai"):
        for category in ("vehicle", "sprite"):
            style = resolve_for(settings, category, project)
            assert check_export_config(style) == []
            export = load_export_config(style)
            assert export.destination.directory == "public/assets/factory"
            assert export.godot is not None and export.godot.import_root == "res://assets/factory"
            assert set(export.formats) == {"glb", "png"}
    with pytest.raises(ProjectProfileError):
        load_export_config(resolve_for(settings, "sprite"))
