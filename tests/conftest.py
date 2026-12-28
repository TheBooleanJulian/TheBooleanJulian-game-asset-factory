"""Shared fixtures. Tests never touch the real repository's database and never call external services."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tbj_asset_factory.config import DATABASE_ENV, ROOT_ENV, Settings

REPO_ROOT = Path(__file__).resolve().parents[1]
INPUT_FOLDERS = ("config", "standards", "projects", "schemas")


@pytest.fixture(autouse=True)
def _isolate_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(DATABASE_ENV, raising=False)
    monkeypatch.delenv(ROOT_ENV, raising=False)


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def factory_root(tmp_path: Path) -> Path:
    """A throwaway copy of the configuration, standards and projects, so runs write only into tmp_path."""
    root = tmp_path / "factory"
    root.mkdir()
    for folder in INPUT_FOLDERS:
        shutil.copytree(REPO_ROOT / folder, root / folder)
    return root


@pytest.fixture
def settings(factory_root: Path) -> Settings:
    return Settings.load(factory_root)


def load_fixture(name: str) -> dict:
    return json.loads((REPO_ROOT / "tests" / "fixtures" / "vehicles" / name).read_text(encoding="utf-8"))


@pytest.fixture
def honda_spec() -> dict:
    return load_fixture("honda_freed_gb.json")


@pytest.fixture
def example_spec() -> dict:
    return load_fixture("test_motors_example_hatch.json")
