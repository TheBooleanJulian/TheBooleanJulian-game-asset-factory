from pathlib import Path

import pytest

from tbj_asset_factory.contracts.schema_export import SCHEMA_FILES, render_schema


@pytest.mark.parametrize("relative", sorted(SCHEMA_FILES))
def test_committed_schema_matches_pydantic_contract(repo_root: Path, relative: str) -> None:
    committed = (repo_root / "schemas" / relative).read_text(encoding="utf-8")
    assert committed == render_schema(SCHEMA_FILES[relative]), (
        f"schemas/{relative} is out of date; run `uv run tbj-assets --root . schemas export`"
    )
