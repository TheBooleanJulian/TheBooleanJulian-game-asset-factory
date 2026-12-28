import pytest

from tbj_asset_factory.core.canonical import canonical_json, content_hash
from tbj_asset_factory.core.ids import category_of, is_slug, slugify


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Honda", "honda"),
        ("Corolla Altis", "corolla_altis"),
        ("  Test-Motors  ", "test_motors"),
        ("GB", "gb"),
    ],
)
def test_slugify_builds_id_tokens(text: str, expected: str) -> None:
    assert slugify(text) == expected


def test_category_is_first_segment_of_asset_id() -> None:
    assert category_of("vehicle_honda_civic") == "vehicle"


@pytest.mark.parametrize(("value", "valid"), [("straits_run", True), ("Straits", False), ("3d", False), ("", False)])
def test_slug_rules(value: str, valid: bool) -> None:
    assert is_slug(value) is valid


def test_hash_ignores_key_order() -> None:
    assert content_hash({"a": 1, "b": [1, 2]}) == content_hash({"b": [1, 2], "a": 1})


def test_hash_changes_when_value_changes() -> None:
    assert content_hash({"a": 1}) != content_hash({"a": 2})


def test_canonical_json_is_compact_and_sorted() -> None:
    assert canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'
