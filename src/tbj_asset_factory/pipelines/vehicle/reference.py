"""Vehicle pipeline, reference stage.

Six orthographic views from the image provider, each fitted to a fixed box, composed into one sheet on a fixed
canvas, then checked deterministically. Outputs are written under output/<asset>/v<N>/ with a manifest. The
manifest's input hash makes reruns with the same inputs return the existing files.
"""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from PIL import Image
from pydantic import Field, model_validator

from tbj_asset_factory.contracts.common import StrictModel
from tbj_asset_factory.contracts.research import ResearchResult
from tbj_asset_factory.contracts.review import ReviewFinding, ReviewReport
from tbj_asset_factory.contracts.vehicle import REQUIRED_REFERENCE_VIEWS, ReferenceView, VehicleSpec
from tbj_asset_factory.core.canonical import content_hash
from tbj_asset_factory.core.clock import utc_now
from tbj_asset_factory.core.style_resolver import ResolvedStyle
from tbj_asset_factory.intelligence.prompts import PROMPT_VERSION, render_reference_prompt
from tbj_asset_factory.processors.image import RGB, compose_sheet, fit_to_box, hex_to_rgb, png_bytes
from tbj_asset_factory.providers.base import ImageProvider, ImageRequest, RetryPolicy, call_with_retries
from tbj_asset_factory.validators.image import check_sheet, check_views

BACKGROUND_PATTERN = r"^#[0-9A-Fa-f]{6}$"


class OutputConflictError(RuntimeError):
    """Outputs already exist for this version and were made from different inputs. Register a new version."""


class ReferenceLayout(StrictModel):
    canvas_width: int = Field(ge=512, le=8192)
    canvas_height: int = Field(ge=512, le=8192)
    margin_px: int = Field(ge=0, le=512)
    columns: int = Field(ge=1, le=6)
    rows: int = Field(ge=1, le=6)
    label_height_px: int = Field(ge=16, le=256)
    background: str = Field(pattern=BACKGROUND_PATTERN)
    view_order: list[ReferenceView]

    @model_validator(mode="after")
    def _layout_is_consistent(self) -> ReferenceLayout:
        if len(self.view_order) != len(set(self.view_order)) or set(self.view_order) != REQUIRED_REFERENCE_VIEWS:
            raise ValueError("view_order must list each of the six required views exactly once")
        if self.columns * self.rows != len(self.view_order):
            raise ValueError("columns x rows must equal the number of views")
        if self.view_box[0] <= 0 or self.view_box[1] <= 0:
            raise ValueError("margins and label height leave no room for the views")
        return self

    @property
    def canvas(self) -> tuple[int, int]:
        return (self.canvas_width, self.canvas_height)

    @property
    def cell_width(self) -> int:
        return (self.canvas_width - self.margin_px * (self.columns + 1)) // self.columns

    @property
    def cell_height(self) -> int:
        return (self.canvas_height - self.margin_px * (self.rows + 1)) // self.rows

    @property
    def view_box(self) -> tuple[int, int]:
        return (self.cell_width, self.cell_height - self.label_height_px)

    @property
    def background_rgb(self) -> RGB:
        return hex_to_rgb(self.background)


def load_layout(style: ResolvedStyle) -> ReferenceLayout:
    section = style.sections.get("reference")
    if not isinstance(section, dict):
        raise ValueError("the resolved style has no 'reference' section for this category")
    return ReferenceLayout.model_validate(section)


def check_layout(style: ResolvedStyle) -> list[str]:
    try:
        load_layout(style)
    except (ValueError, KeyError) as exc:
        return [f"reference layout is invalid: {exc}"]
    return []


@dataclass(frozen=True)
class ReferenceFile:
    kind: str
    relative_path: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class ReferenceOutcome:
    asset_id: str
    version_number: int
    status: Literal["generated", "cached"]
    review_status: Literal["pass", "fail"]
    input_hash: str
    files: tuple[ReferenceFile, ...]
    findings: tuple[ReviewFinding, ...]


def generate_reference(
    *,
    output_root: Path,
    asset_id: str,
    version_number: int,
    spec: VehicleSpec,
    research: ResearchResult,
    style: ResolvedStyle,
    layout: ReferenceLayout,
    pipeline_version: str,
    image_provider: ImageProvider,
    retry: RetryPolicy,
) -> ReferenceOutcome:
    version_dir = output_root / asset_id / f"v{version_number}"
    manifest_path = version_dir / "manifest.json"
    input_hash = content_hash(
        {
            "spec": content_hash(spec.model_dump(mode="json")),
            "research": research.model_dump(mode="json"),
            "style": style.content_hash,
            "layout": layout.model_dump(mode="json"),
            "pipeline_version": pipeline_version,
            "prompt_version": PROMPT_VERSION,
            "image_provider": f"{image_provider.name}:{image_provider.model}",
        }
    )

    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest["input_hash"] != input_hash:
            raise OutputConflictError(
                f"{asset_id} v{version_number} already has outputs made from different inputs; register a new version"
            )
        files = tuple(ReferenceFile(**item) for item in manifest["files"])
        if not _files_intact(output_root, files):
            raise OutputConflictError(f"{asset_id} v{version_number}: manifest exists but output files changed or are missing")
        findings = tuple(ReviewFinding.model_validate(item) for item in manifest["findings"])
        return ReferenceOutcome(asset_id, version_number, "cached", manifest["review_status"], input_hash, files, findings)

    ref_dir = version_dir / "reference"
    ref_dir.mkdir(parents=True, exist_ok=True)
    written: list[ReferenceFile] = []

    def write(kind: str, path: Path, data: bytes) -> None:
        path.write_bytes(data)
        written.append(
            ReferenceFile(kind=kind, relative_path=path.relative_to(output_root).as_posix(), sha256=_sha256(data), size_bytes=len(data))
        )

    write("research", version_dir / "research.json", (json.dumps(research.model_dump(mode="json"), indent=2, sort_keys=True) + "\n").encode("utf-8"))

    box = layout.view_box
    views: dict[str, Image.Image] = {}
    for view in layout.view_order:
        request = ImageRequest(
            asset_id=asset_id,
            view=view.value,
            prompt=render_reference_prompt(spec, view.value, layout.background),
            width=box[0],
            height=box[1],
            seed=int(content_hash({"asset_id": asset_id, "view": view.value})[:8], 16),
        )
        result = call_with_retries(lambda request=request: image_provider.generate(request), retry)
        raw = Image.open(io.BytesIO(result.png))
        raw.load()
        views[view.value] = fit_to_box(raw, box, layout.background_rgb)

    for name, image in views.items():
        write("reference_view", ref_dir / f"{name}.png", png_bytes(image))

    sheet = compose_sheet(
        views,
        [view.value for view in layout.view_order],
        canvas=layout.canvas,
        margin=layout.margin_px,
        columns=layout.columns,
        rows=layout.rows,
        label_height=layout.label_height_px,
        background=layout.background_rgb,
    )
    write("reference_sheet", ref_dir / "reference_sheet.png", png_bytes(sheet))

    findings = [*check_views(views, box), *check_sheet(sheet, layout.canvas)]
    report = ReviewReport(asset_id=asset_id, version_number=version_number, status="fail" if any(f.severity == "error" for f in findings) else "pass", findings=findings)
    write("review", version_dir / "review.json", (json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True) + "\n").encode("utf-8"))

    manifest = {
        "asset_id": asset_id,
        "version": version_number,
        "pipeline_version": pipeline_version,
        "style": {"profile": style.style_id, "version": style.version, "resolved_hash": style.content_hash},
        "prompt_version": PROMPT_VERSION,
        "image_provider": {"name": image_provider.name, "model": image_provider.model},
        "input_hash": input_hash,
        "review_status": report.status,
        "findings": [finding.model_dump(mode="json") for finding in findings],
        "files": [asdict(item) for item in written],
        "generated_at": utc_now().isoformat(timespec="seconds") + "Z",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return ReferenceOutcome(asset_id, version_number, "generated", report.status, input_hash, tuple(written), tuple(findings))


def _files_intact(output_root: Path, files: tuple[ReferenceFile, ...]) -> bool:
    for item in files:
        path = output_root / item.relative_path
        if not path.is_file() or _sha256(path.read_bytes()) != item.sha256:
            return False
    return True


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
