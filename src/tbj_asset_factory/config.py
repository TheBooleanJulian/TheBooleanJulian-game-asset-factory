"""Repository configuration: config/*.yaml plus environment overrides."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from tbj_asset_factory.core.ids import SEMVER_PATTERN

ROOT_ENV = "TBJ_FACTORY_ROOT"
DATABASE_ENV = "TBJ_FACTORY_DATABASE"


class ConfigError(RuntimeError):
    """Configuration is missing or invalid."""


class _ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FactoryInfo(_ConfigModel):
    name: str = Field(min_length=1)
    version: str = Field(pattern=SEMVER_PATTERN)


class PipelineInfo(_ConfigModel):
    version: str = Field(pattern=SEMVER_PATTERN)


class FactoryConfig(_ConfigModel):
    factory: FactoryInfo
    pipelines: dict[str, PipelineInfo]


class DatabaseConfig(_ConfigModel):
    path: str = Field(min_length=1)


class StorageConfig(_ConfigModel):
    database: DatabaseConfig
    assets_root: str = "assets"
    output_root: str = "output"


@dataclass(frozen=True)
class Settings:
    """Resolved locations and versions for one factory checkout."""

    root: Path
    factory_version: str
    pipeline_versions: Mapping[str, str]
    database_path: Path
    standards_dir: Path
    projects_dir: Path
    assets_dir: Path
    output_dir: Path
    schemas_dir: Path

    def pipeline_version(self, pipeline: str) -> str:
        try:
            return self.pipeline_versions[pipeline]
        except KeyError as exc:
            raise ConfigError(f"no version configured for pipeline '{pipeline}' in config/factory.yaml") from exc

    @classmethod
    def load(cls, root: Path | None = None) -> Settings:
        base = _find_root(root).resolve()
        factory = FactoryConfig.model_validate(read_yaml(base / "config" / "factory.yaml"))
        storage = StorageConfig.model_validate(read_yaml(base / "config" / "storage.yaml"))

        database = os.environ.get(DATABASE_ENV) or storage.database.path
        database_path = Path(database)
        if not database_path.is_absolute():
            database_path = base / database_path

        return cls(
            root=base,
            factory_version=factory.factory.version,
            pipeline_versions={name: info.version for name, info in factory.pipelines.items()},
            database_path=database_path,
            standards_dir=base / "standards",
            projects_dir=base / "projects",
            assets_dir=base / storage.assets_root,
            output_dir=base / storage.output_root,
            schemas_dir=base / "schemas",
        )


def _find_root(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    from_env = os.environ.get(ROOT_ENV)
    if from_env:
        return Path(from_env)
    current = Path.cwd().resolve()
    for candidate in (current, *current.parents):
        if (candidate / "config" / "factory.yaml").is_file():
            return candidate
    raise ConfigError(
        f"could not find config/factory.yaml above {current}; run from the repository or set {ROOT_ENV}"
    )


def read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"missing configuration file: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    return data
