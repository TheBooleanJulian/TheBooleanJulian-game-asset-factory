"""Research contracts: what the research stage is asked, and what it must return."""

from __future__ import annotations

from pydantic import Field, model_validator

from tbj_asset_factory.contracts.common import Confidence, SourceKind, SourceReference, StrictModel
from tbj_asset_factory.contracts.vehicle import BodyType, YearRange
from tbj_asset_factory.core.ids import ASSET_ID_PATTERN


class ResearchRequest(StrictModel):
    asset_id: str = Field(pattern=ASSET_ID_PATTERN, max_length=128)
    manufacturer: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=80)
    generation: str | None = Field(default=None, max_length=40)
    year_range: YearRange | None = None
    body_type: BodyType
    reference_urls: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ResearchFinding(StrictModel):
    statement: str = Field(min_length=1, max_length=500)
    source_ids: list[str] = Field(min_length=1)
    confidence: Confidence


class ResearchResult(StrictModel):
    """Output of a research provider. Every finding must cite a factual (non-generated) source."""

    asset_id: str = Field(pattern=ASSET_ID_PATTERN, max_length=128)
    provider: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=128)
    sources: list[SourceReference] = Field(min_length=1)
    findings: list[ResearchFinding] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _findings_cite_factual_sources(self) -> ResearchResult:
        kinds = {source.source_id: source.kind for source in self.sources}
        for finding in self.findings:
            for source_id in finding.source_ids:
                if source_id not in kinds:
                    raise ValueError(f"finding cites unknown source '{source_id}'")
                if kinds[source_id] is SourceKind.generated:
                    raise ValueError(f"finding cites generated source '{source_id}'; not a factual reference")
        return self
