import io

import pytest
from PIL import Image

from tbj_asset_factory.config import ConfigError, Settings
from tbj_asset_factory.providers.base import ImageRequest, ProviderError, RetryPolicy, call_with_retries
from tbj_asset_factory.providers.mock import MockImageProvider
from tbj_asset_factory.providers.registry import load_providers

NO_SLEEP = lambda _seconds: None  # noqa: E731


def test_transient_errors_are_retried_until_success() -> None:
    calls = []

    def flaky() -> str:
        calls.append(1)
        if len(calls) < 3:
            raise ProviderError("timeout", provider="test", retryable=True)
        return "ok"

    assert call_with_retries(flaky, RetryPolicy(attempts=3, backoff_seconds=0), sleep=NO_SLEEP) == "ok"
    assert len(calls) == 3


def test_non_retryable_error_is_not_retried() -> None:
    calls = []

    def refused() -> None:
        calls.append(1)
        raise ProviderError("invalid request", provider="test", retryable=False)

    with pytest.raises(ProviderError, match="invalid request"):
        call_with_retries(refused, RetryPolicy(attempts=5), sleep=NO_SLEEP)
    assert len(calls) == 1


def test_gives_up_after_the_configured_attempts() -> None:
    calls = []

    def always_down() -> None:
        calls.append(1)
        raise ProviderError("unavailable", provider="test", retryable=True)

    with pytest.raises(ProviderError):
        call_with_retries(always_down, RetryPolicy(attempts=2, backoff_seconds=0), sleep=NO_SLEEP)
    assert len(calls) == 2


def test_retry_policy_rejects_zero_attempts() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        RetryPolicy(attempts=0)


def test_mock_image_provider_returns_a_png_of_the_requested_size() -> None:
    result = MockImageProvider().generate(
        ImageRequest(asset_id="vehicle_x_y", view="front_ortho", prompt="p", width=300, height=200, seed=1)
    )
    assert result.png.startswith(b"\x89PNG")
    assert Image.open(io.BytesIO(result.png)).size == (300, 200)


def test_unknown_provider_is_a_configuration_error(settings: Settings) -> None:
    (settings.root / "config" / "providers.yaml").write_text(
        "research:\n  provider: nope\nimage_generation:\n  provider: mock\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="no research adapter named 'nope'"):
        load_providers(settings)


def test_default_providers_load(settings: Settings) -> None:
    providers = load_providers(settings)
    assert providers.research.name == "mock"
    assert providers.image.name == "mock"
    assert providers.retry.attempts == 3
