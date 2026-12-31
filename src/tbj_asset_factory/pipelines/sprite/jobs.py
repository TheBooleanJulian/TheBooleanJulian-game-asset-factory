"""Sprite job: concept (provider or approved 3D render), compose to the profile canvas, review.

Outputs for one version live in output/<asset>/v<N>/: concept.png, concept.json, sprite.png, manifest.json and
qa_report.json. Outputs are immutable per version: a rerun with the same inputs reuses them; different inputs for
the same version are refused.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

from PIL import Image

from tbj_asset_factory.contracts.common import AssetStatus
from tbj_asset_factory.contracts.review import ReviewFinding, ReviewReport
from tbj_asset_factory.contracts.sprite import SpriteSpec
from tbj_asset_factory.core.canonical import content_hash
from tbj_asset_factory.core.clock import utc_now
from tbj_asset_factory.core.dag import Stage
from tbj_asset_factory.core.jobs import JobContext, JobError, JobOutcome, JobPlan
from tbj_asset_factory.intelligence.prompts import SPRITE_PROMPT_VERSION, render_sprite_prompt
from tbj_asset_factory.pipelines.sprite.specification import load_image_settings, load_profile
from tbj_asset_factory.pipelines.vehicle.reference import OutputConflictError
from tbj_asset_factory.processors.image import png_bytes
from tbj_asset_factory.processors.sprite import compose_sprite
from tbj_asset_factory.providers.base import ImageRequest, call_with_retries
from tbj_asset_factory.storage.repository import ArtifactRecord
from tbj_asset_factory.validators.sprite import check_sprite

__all__ = ["plan_sprite_job"]


def plan_sprite_job(context: JobContext) -> JobPlan:
    settings = context.settings
    repository = context.repository
    asset_id = context.asset_id
    version = context.version_number
    version_dir = context.version_dir
    output_root = settings.output_dir
    spec = context.spec
    if not isinstance(spec, SpriteSpec):
        raise JobError("only sprite specifications have a sprite job pipeline")

    profile = load_profile(context.style, spec.profile)
    image_settings = load_image_settings(context.style)
    derived = spec.derived_from.model_dump(mode="json") if spec.derived_from is not None else None
    if derived is not None:
        image_source: dict[str, Any] = {"kind": "derived", **derived}
    else:
        image_source = {
            "kind": "provider",
            "provider": f"{context.providers.image.name}:{context.providers.image.model}",
        }
    input_hash = content_hash(
        {
            "spec": content_hash(spec.model_dump(mode="json")),
            "style": context.style.content_hash,
            "profile": profile.model_dump(mode="json"),
            "image_settings": image_settings.model_dump(mode="json"),
            "pipeline_version": context.pipeline_version,
            "prompt_version": SPRITE_PROMPT_VERSION,
            "image_source": image_source,
        }
    )

    concept_path = version_dir / "concept.png"
    concept_meta_path = version_dir / "concept.json"
    sprite_path = version_dir / "sprite.png"
    manifest_path = version_dir / "manifest.json"

    def concept() -> None:
        version_dir.mkdir(parents=True, exist_ok=True)
        if spec.derived_from is not None:
            source = spec.derived_from
            if not repository.version_approved(source.asset_id, source.version):
                raise JobError(
                    f"{source.asset_id} v{source.version} is not an approved version; "
                    "a derived sprite needs an approved source asset"
                )
            artifacts = repository.list_artifacts(source.asset_id, source.version)
            candidates = [
                item
                for item in artifacts
                if item.kind == "render" and item.relative_path.endswith(f"/renders/{source.view.value}.png")
            ]
            if not candidates:
                candidates = [
                    item
                    for item in artifacts
                    if item.kind == "reference_view" and item.relative_path.endswith(f"/{source.view.value}.png")
                ]
            if not candidates:
                raise JobError(
                    f"no recorded {source.view.value} view for {source.asset_id} v{source.version}"
                )
            artifact = sorted(candidates, key=lambda item: item.relative_path)[0]
            source_path = (output_root / artifact.relative_path).resolve()
            if not source_path.is_relative_to(output_root.resolve()) or not source_path.is_file():
                raise JobError(f"recorded source file is missing: {artifact.relative_path}")
            data = source_path.read_bytes()
            if hashlib.sha256(data).hexdigest() != artifact.sha256:
                raise JobError(f"recorded source file {artifact.relative_path} changed since it was recorded")
            _require_png(data, artifact.relative_path)
            meta: dict[str, Any] = {
                "source": "derived",
                "asset_id": source.asset_id,
                "version": source.version,
                "view": source.view.value,
                "artifact_path": artifact.relative_path,
                "sha256": artifact.sha256,
            }
        else:
            prompt = render_sprite_prompt(spec, profile)
            seed = int(content_hash({"asset_id": asset_id, "profile": spec.profile})[:8], 16)
            request = ImageRequest(
                asset_id=asset_id,
                view="sprite",
                prompt=prompt,
                width=profile.width,
                height=profile.height,
                seed=seed,
                transparent=profile.transparent,
            )
            result = call_with_retries(lambda: context.providers.image.generate(request), context.providers.retry)
            data = result.png
            _require_png(data, "provider response")
            meta = {
                "source": "provider",
                "provider": result.provider,
                "model": result.model,
                "prompt_version": SPRITE_PROMPT_VERSION,
                "prompt": prompt,
                "seed": seed,
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        _write_file(concept_path, data)
        _write_file(concept_meta_path, (json.dumps(meta, indent=2, sort_keys=True) + "\n").encode("utf-8"))

    def compose() -> None:
        version_dir.mkdir(parents=True, exist_ok=True)
        if manifest_path.is_file():
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            if existing.get("input_hash") != input_hash:
                raise OutputConflictError(
                    f"{asset_id} v{version} already has outputs made from different inputs; register a new version"
                )
            _require_files(output_root, existing["files"])
            repository.record_artifacts(
                asset_id,
                version,
                [ArtifactRecord(**item) for item in existing["files"]],
            )
            return
        if not concept_path.is_file() or not concept_meta_path.is_file():
            raise JobError("concept stage output is missing; run the job again to resume")
        with Image.open(concept_path) as source:
            source.load()
            remove_background = spec.derived_from is not None and profile.transparent
            image = compose_sprite(source, profile, remove_background=remove_background)
        _write_file(sprite_path, png_bytes(image))

        findings = check_sprite(image, profile)
        review_status = "fail" if any(finding.severity == "error" for finding in findings) else "pass"
        source_meta = json.loads(concept_meta_path.read_text(encoding="utf-8"))
        files = [
            _file_record("concept", concept_path, output_root),
            _file_record("concept_meta", concept_meta_path, output_root),
            _file_record("sprite", sprite_path, output_root),
        ]
        manifest = {
            "asset_id": asset_id,
            "version": version,
            "pipeline_version": context.pipeline_version,
            "style": {
                "profile": context.style.style_id,
                "version": context.style.version,
                "resolved_hash": context.style.content_hash,
            },
            "profile": {"name": spec.profile, **profile.model_dump(mode="json")},
            "image_settings": image_settings.model_dump(mode="json"),
            "prompt_version": SPRITE_PROMPT_VERSION,
            "source": source_meta,
            "input_hash": input_hash,
            "review_status": review_status,
            "findings": [finding.model_dump(mode="json") for finding in findings],
            "files": [item.__dict__ for item in files],
            "generated_at": utc_now().isoformat(timespec="seconds") + "Z",
        }
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        repository.record_artifacts(asset_id, version, files)

    def review() -> None:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        _require_files(output_root, manifest["files"])
        findings = [ReviewFinding.model_validate(item) for item in manifest["findings"]]
        status = "fail" if any(finding.severity == "error" for finding in findings) else "pass"
        report = ReviewReport(asset_id=asset_id, version_number=version, status=status, findings=findings)
        path = version_dir / "qa_report.json"
        data = (json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True) + "\n").encode("utf-8")
        _write_file(path, data)
        repository.record_artifacts(
            asset_id,
            version,
            [
                ArtifactRecord(
                    kind="qa_report",
                    relative_path=path.relative_to(output_root).as_posix(),
                    sha256=hashlib.sha256(data).hexdigest(),
                    size_bytes=len(data),
                )
            ],
        )

    def finish() -> JobOutcome:
        qa_status = json.loads((version_dir / "qa_report.json").read_text(encoding="utf-8"))["status"]
        if qa_status == "pass":
            return JobOutcome(
                AssetStatus.awaiting_approval,
                "ready for approval: asset approve <asset_id> --actor <name>",
            )
        return JobOutcome(
            AssetStatus.revision_required,
            f"QA found errors; see {version_dir / 'qa_report.json'}",
        )

    stages = (
        Stage("concept", AssetStatus.researching, concept),
        Stage("compose", AssetStatus.generating, compose, ("concept",)),
        Stage("review", AssetStatus.validating, review, ("compose",)),
    )
    return JobPlan(input_hash=input_hash, stages=stages, finish=finish)


def _write_file(path: Path, data: bytes) -> None:
    if path.exists():
        if path.read_bytes() != data:
            raise OutputConflictError(f"{path.name} already exists with different content; outputs are immutable")
        return
    path.write_bytes(data)


def _require_png(data: bytes, label: str) -> None:
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "PNG":
                raise JobError(f"{label} is not a PNG image")
            image.verify()
    except JobError:
        raise
    except Exception as exc:
        raise JobError(f"{label} is not a readable image: {exc}") from exc


def _file_record(kind: str, path: Path, output_root: Path) -> ArtifactRecord:
    data = path.read_bytes()
    return ArtifactRecord(
        kind=kind,
        relative_path=path.relative_to(output_root).as_posix(),
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
    )


def _require_files(output_root: Path, files: list[dict[str, Any]]) -> None:
    root = output_root.resolve()
    for item in files:
        path = (output_root / item["relative_path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise OutputConflictError(f"output file is missing: {item['relative_path']}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise OutputConflictError(f"output file changed: {item['relative_path']}")
