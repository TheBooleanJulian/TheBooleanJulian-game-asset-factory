"""Reads config/providers.yaml and builds the configured adapters."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from tbj_asset_factory.config import ConfigError, Settings, read_yaml
from tbj_asset_factory.core.ids import SLUG_PATTERN
from tbj_asset_factory.providers.base import ImageProvider, ResearchProvider, RetryPolicy
from tbj_asset_factory.providers.mock import MockImageProvider, MockResearchProvider


class _Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(pattern=SLUG_PATTERN, max_length=64)


class _Retries(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attempts: int = Field(default=3, ge=1, le=10)
    backoff_seconds: float = Field(default=0.5, ge=0, le=60)


class ProvidersConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    research: _Choice
    image_generation: _Choice
    retries: _Retries = Field(default_factory=_Retries)


RESEARCH_ADAPTERS: dict[str, type[ResearchProvider]] = {"mock": MockResearchProvider}  # type: ignore[type-abstract]
IMAGE_ADAPTERS: dict[str, type[ImageProvider]] = {"mock": MockImageProvider}  # type: ignore[type-abstract]


@dataclass(frozen=True)
class ProviderSet:
    research: ResearchProvider
    image: ImageProvider
    retry: RetryPolicy


def load_providers(settings: Settings) -> ProviderSet:
    config = ProvidersConfig.model_validate(read_yaml(settings.root / "config" / "providers.yaml"))

    research_name = config.research.provider
    image_name = config.image_generation.provider
    if research_name not in RESEARCH_ADAPTERS:
        raise ConfigError(f"no research adapter named '{research_name}' (available: {', '.join(RESEARCH_ADAPTERS)})")
    if image_name not in IMAGE_ADAPTERS:
        raise ConfigError(f"no image adapter named '{image_name}' (available: {', '.join(IMAGE_ADAPTERS)})")

    return ProviderSet(
        research=RESEARCH_ADAPTERS[research_name](),
        image=IMAGE_ADAPTERS[image_name](),
        retry=RetryPolicy(attempts=config.retries.attempts, backoff_seconds=config.retries.backoff_seconds),
    )
