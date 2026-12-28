"""Review contracts: structured findings from deterministic checks (and, later, vision review)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from tbj_asset_factory.contracts.common import StrictModel
from tbj_asset_factory.core.ids import ASSET_ID_PATTERN


class ReviewFinding(StrictModel):
    severity: Literal["info", "warning", "error"]
    component: str = Field(min_length=1, max_length=64)
    issue: str = Field(min_length=1, max_length=500)
    evidence: str | None = Field(default=None, max_length=500)
    suggested_correction: str | None = Field(default=None, max_length=500)
    source: Literal["deterministic", "vision"] = "deterministic"


class ReviewReport(StrictModel):
    asset_id: str = Field(pattern=ASSET_ID_PATTERN, max_length=128)
    version_number: int = Field(ge=1)
    status: Literal["pass", "fail"]
    findings: list[ReviewFinding] = Field(default_factory=list)

    @model_validator(mode="after")
    def _status_follows_errors(self) -> ReviewReport:
        expected = "fail" if any(f.severity == "error" for f in self.findings) else "pass"
        if self.status != expected:
            raise ValueError(f"status must be '{expected}' for these findings")
        return self
