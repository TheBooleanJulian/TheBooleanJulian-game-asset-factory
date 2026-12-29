"""Vehicle pipeline, geometry stage: Blender model, glTF export, checks and reference renders.

Specifications with unknown dimensions are refused: geometry is never guessed. Outputs for one version live in
output/<asset>/v<N>/geometry/. A rerun with the same inputs returns the existing outputs; changed inputs for the same
version are refused, as for reference sheets.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from PIL import Image

from tbj_asset_factory.blender.runner import BlenderRunner
from tbj_asset_factory.contracts.review import ReviewFinding
from tbj_asset_factory.contracts.vehicle import DIMENSION_FIELDS, VehicleSpec
from tbj_asset_factory.core.canonical import content_hash
from tbj_asset_factory.core.clock import utc_now
from tbj_asset_factory.pipelines.vehicle.reference import OutputConflictError, ReferenceFile, _files_intact
from tbj_asset_factory.pipelines.vehicle.specification import GeometryProfile
from tbj_asset_factory.validators.geometry import check_geometry
from tbj_asset_factory.validators.image import check_views

PACKAGE_DIR = Path(__file__).resolve().parents[2]  # tbj_asset_factory
SOURCE_DIR = PACKAGE_DIR.parent  # src, put on Blender's path so the scripts can import the modules
BLENDER_DIR = PACKAGE_DIR / "blender"
LIBRARY_PATH = BLENDER_DIR / "materials" / "library.json"


class GeometryError(RuntimeError):
    """The specification cannot be modelled as it stands."""


@dataclass(frozen=True)
class GeometryOutcome:
    asset_id: str
    version_number: int
    status: Literal["generated", "cached"]
    review_status: Literal["pass", "fail"]
    input_hash: str
    files: tuple[ReferenceFile, ...]
    findings: tuple[ReviewFinding, ...]
    renders_dir: Path


def require_dimensions(spec: VehicleSpec) -> dict[str, float]:
    missing = spec.unknown_dimensions()
    if missing:
        raise GeometryError(
            f"{spec.asset_id}: dimensions not researched yet ({', '.join(missing)}); geometry is not guessed"
        )
    if spec.wheels.count != 4:
        raise GeometryError(f"{spec.asset_id}: the builder models four wheels, the specification asks for {spec.wheels.count}")
    return {name: float(getattr(spec.dimensions_m, name).value) for name in DIMENSION_FIELDS}


def generate_geometry(
    *,
    runner: BlenderRunner,
    output_root: Path,
    asset_id: str,
    version_number: int,
    spec: VehicleSpec,
    profile: GeometryProfile,
    pipeline_version: str,
    box: tuple[int, int],
    background: list[float],
    views: list[str],
) -> GeometryOutcome:
    dims = require_dimensions(spec)
    radius = profile.wheel_radius_fraction_of_height * dims["height"]
    wheel_width = profile.wheel_width_fraction_of_radius * radius
    blender_version = runner.version()

    input_hash = content_hash(
        {
            "spec": content_hash(spec.model_dump(mode="json")),
            "dimensions": dims,
            "profile": profile.model_dump(mode="json"),
            "pipeline_version": pipeline_version,
            "blender_version": blender_version,
            "blender_sources": _blender_sources_hash(),
            "box": list(box),
            "background": background,
            "views": views,
        }
    )

    geom_dir = output_root / asset_id / f"v{version_number}" / "geometry"
    report_path = geom_dir / "geometry_report.json"
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report["input_hash"] != input_hash:
            raise OutputConflictError(
                f"{asset_id} v{version_number} already has geometry made from different inputs; register a new version"
            )
        files = tuple(ReferenceFile(**item) for item in report["files"])
        if not _files_intact(output_root, files):
            raise OutputConflictError(f"{asset_id} v{version_number}: geometry report exists but files changed or are missing")
        findings = tuple(ReviewFinding.model_validate(item) for item in report["findings"])
        return GeometryOutcome(asset_id, version_number, "cached", report["review_status"], input_hash, files, findings, geom_dir / "renders")

    geom_dir.mkdir(parents=True, exist_ok=True)
    blend_path = geom_dir / "model.blend"
    glb_path = geom_dir / "model.glb"
    renders_dir = geom_dir / "renders"

    stats = runner.run(
        "build_vehicle",
        {
            "package_root": str(SOURCE_DIR),
            "library_path": str(LIBRARY_PATH),
            "dimensions": dims,
            "wheel_radius": radius,
            "wheel_width": wheel_width,
            "wheel_segments": profile.wheels.radial_segments,
            "blend_path": str(blend_path),
            "glb_path": str(glb_path),
        },
        geom_dir,
    )
    rendered = runner.run(
        "render_views",
        {
            "blend_path": str(blend_path),
            "out_dir": str(renders_dir),
            "views": views,
            "width": box[0],
            "height": box[1],
            "background": background,
        },
        geom_dir,
    )

    findings = check_geometry(
        stats,
        triangle_budget=(profile.triangle_budget.min, profile.triangle_budget.max),
        wheel_count=profile.wheels.count,
        dimensions=dims,
        material_slots=[slot.value for slot in spec.material_slots],
    )
    images: dict[str, Image.Image] = {}
    for item in rendered["renders"]:
        with Image.open(item["path"]) as image:
            images[item["view"]] = image.convert("RGB")
    findings += check_views(images, box)
    review_status: Literal["pass", "fail"] = "fail" if any(f.severity == "error" for f in findings) else "pass"

    written = [
        _file("model_blend", blend_path, output_root),
        _file("model_glb", glb_path, output_root),
        _file("geometry_stats", geom_dir / "build_vehicle.result.json", output_root),
        *(_file("render", Path(item["path"]), output_root) for item in rendered["renders"]),
    ]
    report: dict[str, Any] = {
        "asset_id": asset_id,
        "version": version_number,
        "pipeline_version": pipeline_version,
        "blender_version": blender_version,
        "input_hash": input_hash,
        "dimensions_m": dims,
        "review_status": review_status,
        "findings": [finding.model_dump(mode="json") for finding in findings],
        "stats": stats,
        "files": [item.__dict__ for item in written],
        "generated_at": utc_now().isoformat(timespec="seconds") + "Z",
    }
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    written.append(_file("geometry_report", report_path, output_root))

    return GeometryOutcome(
        asset_id, version_number, "generated", review_status, input_hash, tuple(written), tuple(findings), renders_dir
    )


def _blender_sources_hash() -> str:
    """Hash of every script, module and material file that shapes the model or its renders."""
    digest = hashlib.sha256()
    for path in sorted(BLENDER_DIR.rglob("*")):
        if path.is_file() and path.suffix in {".py", ".json"}:
            digest.update(path.relative_to(BLENDER_DIR).as_posix().encode("utf-8"))
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _file(kind: str, path: Path, output_root: Path) -> ReferenceFile:
    data = path.read_bytes()
    return ReferenceFile(kind=kind, relative_path=path.relative_to(output_root).as_posix(), sha256=_sha256(data), size_bytes=len(data))


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
