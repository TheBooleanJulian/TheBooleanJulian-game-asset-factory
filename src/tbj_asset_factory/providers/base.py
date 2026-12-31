"""Provider interfaces, structured errors and bounded retries."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, TypeVar

from tbj_asset_factory.contracts.research import ResearchRequest, ResearchResult

T = TypeVar("T")


class ProviderError(RuntimeError):
    """A provider call failed. `retryable` says whether trying again might help."""

    def __init__(self, message: str, *, provider: str, retryable: bool) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.retryable = retryable


@dataclass(frozen=True)
class ImageRequest:
    asset_id: str
    view: str
    prompt: str
    width: int
    height: int
    seed: int
    # 2D sprite requests: return RGBA on a transparent background instead of an opaque reference view.
    transparent: bool = False


@dataclass(frozen=True)
class ImageResult:
    png: bytes
    provider: str
    model: str


class ImageProvider(Protocol):
    name: str
    model: str

    def generate(self, request: ImageRequest) -> ImageResult: ...


class ResearchProvider(Protocol):
    name: str
    model: str

    def research(self, request: ResearchRequest) -> ResearchResult: ...


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3
    backoff_seconds: float = 0.5

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError("attempts must be at least 1")
        if self.backoff_seconds < 0:
            raise ValueError("backoff_seconds cannot be negative")


def call_with_retries(
    operation: Callable[[], T],
    policy: RetryPolicy,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Run `operation`, retrying only retryable ProviderErrors, up to policy.attempts times."""
    for attempt in range(1, policy.attempts + 1):
        try:
            return operation()
        except ProviderError as exc:
            if not exc.retryable or attempt == policy.attempts:
                raise
            sleep(policy.backoff_seconds * attempt)
    raise AssertionError("unreachable: the loop always returns or raises")
