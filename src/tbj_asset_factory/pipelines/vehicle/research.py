"""Vehicle pipeline, research stage: builds the research request from a specification and calls the provider."""

from __future__ import annotations

from tbj_asset_factory.contracts.research import ResearchRequest, ResearchResult
from tbj_asset_factory.contracts.vehicle import VehicleSpec
from tbj_asset_factory.providers.base import ProviderError, ResearchProvider, RetryPolicy, call_with_retries


def request_from_spec(spec: VehicleSpec) -> ResearchRequest:
    return ResearchRequest(
        asset_id=spec.asset_id,
        manufacturer=spec.manufacturer,
        model=spec.model,
        generation=spec.generation,
        year_range=spec.year_range,
        body_type=spec.body_type,
        reference_urls=[source.url for source in spec.sources if source.url],
        notes=list(spec.notes),
    )


def run_research(provider: ResearchProvider, spec: VehicleSpec, retry: RetryPolicy) -> ResearchResult:
    request = request_from_spec(spec)
    result = call_with_retries(lambda: provider.research(request), retry)
    if result.asset_id != spec.asset_id:
        raise ProviderError(
            f"returned research for '{result.asset_id}' when '{spec.asset_id}' was requested",
            provider=provider.name,
            retryable=False,
        )
    return result
