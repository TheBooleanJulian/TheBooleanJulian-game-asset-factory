import pytest

from tbj_asset_factory.contracts.style import LayerDocument
from tbj_asset_factory.core.style_resolver import StyleResolutionError, resolve_style

GLOBAL = {"colour": {"contrast": "medium"}, "shading": {"default": "flat"}}
OVERRIDABLE = frozenset({"geometry", "export"})


def _layer(kind: str, name: str, sections: dict, dimension: str | None = None) -> LayerDocument:
    data = {"layer": kind, "name": name, "sections": sections}
    if dimension is not None:
        data["dimension"] = dimension
    return LayerDocument.model_validate(data)


def _resolve(*layers: LayerDocument):
    return resolve_style(
        style_id="tbj_game_style",
        version="1.0.0",
        global_sections=GLOBAL,
        overridable=OVERRIDABLE,
        layers=list(layers),
    )


def test_precedence_is_global_then_dimension_then_category_then_project() -> None:
    resolved = _resolve(
        _layer("project", "straits_run", {"export": {"formats": ["glb"]}}),
        _layer("category", "vehicle", {"geometry": {"profiles": {"vehicle-default": {}}}}, dimension="3d"),
        _layer("dimension", "3d", {"geometry": {"units": "metres"}}),
    )

    assert resolved.layers == ("dimension:3d", "category:vehicle", "project:straits_run")
    assert resolved.sections["geometry"] == {"units": "metres", "profiles": {"vehicle-default": {}}}
    assert resolved.provenance["geometry"] == "category:vehicle"
    assert resolved.provenance["export"] == "project:straits_run"
    assert resolved.provenance["colour"] == "global"


def test_later_layer_overrides_are_recorded() -> None:
    resolved = _resolve(
        _layer("dimension", "3d", {"geometry": {"dimension_tolerance_percent": 5}}),
        _layer("category", "vehicle", {"geometry": {"dimension_tolerance_percent": 2}}, dimension="3d"),
    )

    assert resolved.sections["geometry"]["dimension_tolerance_percent"] == 2
    assert len(resolved.overrides) == 1
    override = resolved.overrides[0]
    assert (override.layer, override.path, override.previous, override.value) == (
        "category:vehicle",
        "geometry.dimension_tolerance_percent",
        5,
        2,
    )


def test_project_cannot_override_locked_global_section() -> None:
    with pytest.raises(StyleResolutionError) as excinfo:
        _resolve(_layer("project", "straits_run", {"colour": {"contrast": "high"}}))

    issue = excinfo.value.issues[0]
    assert issue.code == "locked_section"
    assert issue.layer == "project:straits_run"
    assert issue.section == "colour"


def test_layer_cannot_introduce_a_non_overridable_section() -> None:
    with pytest.raises(StyleResolutionError) as excinfo:
        _resolve(_layer("category", "vehicle", {"lighting": {"model": "flat"}}, dimension="3d"))

    assert excinfo.value.issues[0].code == "not_overridable"


def test_project_layer_cannot_override_category_sections() -> None:
    with pytest.raises(StyleResolutionError) as excinfo:
        _resolve(_layer("project", "straits_run", {"geometry": {"units": "feet"}}))

    issue = excinfo.value.issues[0]
    assert issue.code == "project_export_only"
    assert issue.layer == "project:straits_run"
    assert issue.section == "geometry"


def test_duplicate_layer_kind_is_rejected() -> None:
    with pytest.raises(StyleResolutionError) as excinfo:
        _resolve(
            _layer("category", "vehicle", {}, dimension="3d"),
            _layer("category", "prop", {}, dimension="3d"),
        )

    assert excinfo.value.issues[0].code == "duplicate_layer"


def test_content_hash_changes_with_effective_style() -> None:
    base = _resolve(_layer("category", "vehicle", {"geometry": {"units": "metres"}}, dimension="3d"))
    changed = _resolve(_layer("category", "vehicle", {"geometry": {"units": "feet"}}, dimension="3d"))

    assert base.content_hash != changed.content_hash
    assert base.content_hash == _resolve(
        _layer("category", "vehicle", {"geometry": {"units": "metres"}}, dimension="3d")
    ).content_hash


def test_resolution_does_not_mutate_inputs() -> None:
    layer = _layer("category", "vehicle", {"geometry": {"units": "metres"}}, dimension="3d")
    _resolve(layer)
    assert layer.sections == {"geometry": {"units": "metres"}}
    assert GLOBAL == {"colour": {"contrast": "medium"}, "shading": {"default": "flat"}}
