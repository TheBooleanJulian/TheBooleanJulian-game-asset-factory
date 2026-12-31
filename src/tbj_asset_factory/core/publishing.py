"""Export approved versions and publish them into a game's configured destination.

Publishing is the only operation that writes outside the factory. It requires an approved version whose job is
approved, checks the recorded artifacts and QA report, builds the project-ready bundle (Godot-aware layout and
res:// manifest paths), writes an immutable version folder under the game's factory directory, updates the
project-side index, and records the publication with the destination's git HEAD when available.

The game checkout path is never stored in the repository: it comes from TBJ_DEST_<PROJECT> or --destination.
Dry-run performs every check and reports the plan without writing anywhere or changing state.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.common import AssetStatus
from tbj_asset_factory.core.canonical import content_hash
from tbj_asset_factory.core.clock import utc_now
from tbj_asset_factory.core.exporting import ExportError, ExportInput, GameFile
from tbj_asset_factory.core.ids import is_slug
from tbj_asset_factory.core.project_profiles import load_export_config
from tbj_asset_factory.core.registry import BINDINGS, CategoryBinding
from tbj_asset_factory.core.styles import resolve_for
from tbj_asset_factory.integrations.godot import godot_resource_root
from tbj_asset_factory.storage.jobs import JobStore
from tbj_asset_factory.storage.publications import PublicationStore
from tbj_asset_factory.storage.repository import AssetRepository, AssetView, VersionView

DESTINATION_ENV_PREFIX = "TBJ_DEST_"
INDEX_NAME = "index.json"
INDEX_SCHEMA_VERSION = "1.0"
MANIFEST_NAME = "export_manifest.json"


class PublishError(RuntimeError):
    """The asset cannot be published as requested."""


@dataclass(frozen=True)
class ExportBundle:
    asset_id: str
    version_number: int
    category: str
    project: str
    files: tuple[GameFile, ...]
    bundle_digest: str
    manifest_sha256: str
    godot_resource_root: str | None
    destination_directory: str

    def names(self) -> tuple[str, ...]:
        return tuple(item.name for item in self.files)


@dataclass(frozen=True)
class PublishResult:
    asset_id: str
    version_number: int
    project: str
    status: str  # published | dry_run | already_published
    destination_root: Path | None
    destination_path: str
    files: tuple[str, ...]
    bundle_digest: str
    manifest_sha256: str
    destination_ref: str | None


def destination_env_var(project_slug: str) -> str:
    return f"{DESTINATION_ENV_PREFIX}{project_slug.upper()}"


def resolve_destination(project_slug: str, override: Path | None = None) -> Path:
    raw: str | Path | None = override if override is not None else os.environ.get(destination_env_var(project_slug))
    if not raw:
        raise PublishError(
            f"destination for project '{project_slug}' is not configured; "
            f"set {destination_env_var(project_slug)} or pass --destination"
        )
    path = Path(raw).expanduser().resolve()
    if not path.exists():
        raise PublishError(f"destination {path} does not exist")
    if not path.is_dir():
        raise PublishError(f"destination {path} is not a directory")
    if not (path / ".git").exists():
        raise PublishError(f"{path} has no .git; refusing to publish outside a game repository checkout")
    if not os.access(path, os.W_OK):
        raise PublishError(f"destination {path} is not writable")
    return path


def destination_head(destination: Path) -> str | None:
    """The destination repository's HEAD commit, when git is available and the checkout has one."""
    try:
        completed = subprocess.run(
            ["git", "-C", str(destination), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = completed.stdout.strip()
    if completed.returncode != 0 or not value or any(char not in "0123456789abcdef" for char in value.lower()):
        return None
    return value.lower()


def publish_asset(
    settings: Settings,
    repository: AssetRepository,
    asset_id: str,
    *,
    project: str | None = None,
    dry_run: bool = False,
    destination: Path | None = None,
) -> PublishResult:
    view = repository.get_asset(asset_id)
    if view is None:
        raise PublishError(f"no asset named '{asset_id}'")
    stored = repository.latest_version(asset_id)
    if stored is None:
        raise PublishError(f"no asset named '{asset_id}' (or it has no versions)")
    version = stored.version_number
    project_slug = _resolve_project(view, project)
    publications = PublicationStore(repository.engine)

    if view.status == AssetStatus.published.value:
        existing = publications.find(asset_id, version, project_slug)
        if existing is None:
            raise PublishError(f"{asset_id} v{version} is marked published but has no publication record")
        return PublishResult(
            asset_id=asset_id,
            version_number=version,
            project=project_slug,
            status="already_published",
            destination_root=None,
            destination_path=existing.destination_path,
            files=(),
            bundle_digest=existing.bundle_digest,
            manifest_sha256=existing.manifest_sha256,
            destination_ref=existing.destination_ref,
        )
    if view.status != AssetStatus.approved.value:
        raise PublishError(f"{asset_id} v{version} is {view.status}; only approved versions can be published")

    store = JobStore(repository.engine)
    overview = store.overview(asset_id)
    if (
        overview is None
        or overview.job.version_number != version
        or overview.job.state != AssetStatus.approved.value
    ):
        raise PublishError(f"{asset_id} v{version} has no approved job; approve the version before publishing")

    try:
        style = resolve_for(settings, view.category, project_slug)
        export_config = load_export_config(style)
    except ValueError as exc:
        raise PublishError(str(exc)) from exc
    binding = BINDINGS.get(view.category)
    if binding is None or binding.collect_export is None:
        raise PublishError(f"no export rule is registered for category '{view.category}'")
    version_info = next(item for item in view.versions if item.version_number == version)
    artifacts = tuple(repository.list_artifacts(asset_id, version))
    client = ExportInput(
        settings=settings,
        repository=repository,
        asset_id=asset_id,
        version_number=version,
        category=view.category,
        project=project_slug,
        stored=stored,
        style=style,
        export=export_config,
        artifacts=artifacts,
    )
    try:
        bundle = _assemble_bundle(client, view, version_info, binding)
    except ExportError as exc:
        raise PublishError(str(exc)) from exc

    root = resolve_destination(project_slug, destination)
    base = root / export_config.destination.directory
    relative_target = Path(view.category) / asset_id / f"v{version}"
    target = base / relative_target
    if not target.resolve().is_relative_to(root):
        raise PublishError("destination path escapes the game checkout")
    matches = _existing_version_matches(target, bundle.files)
    if target.exists() and not matches:
        raise PublishError(
            f"destination already contains different files at {(Path(export_config.destination.directory) / relative_target).as_posix()}; "
            "refusing to overwrite them"
        )

    index_path = base / INDEX_NAME
    index_document = _read_index(index_path, project_slug)
    assets = dict(index_document["assets"])
    head = destination_head(root)
    manifest_file = bundle.files[-1]
    entry = {
        "version": version,
        "category": view.category,
        "path": relative_target.as_posix(),
        "manifest": (relative_target / MANIFEST_NAME).as_posix(),
        "manifest_sha256": manifest_file.sha256,
        "bundle_digest": bundle.bundle_digest,
        "published_at": utc_now().isoformat(timespec="seconds") + "Z",
        "destination_ref": head,
    }
    previous = assets.get(asset_id)
    if (
        isinstance(previous, dict)
        and previous.get("version") == version
        and previous.get("manifest_sha256") == manifest_file.sha256
    ):
        entry = previous
    assets[asset_id] = entry
    index_text = (
        json.dumps(
            {"schema_version": INDEX_SCHEMA_VERSION, "project": project_slug, "assets": assets},
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    display_path = (Path(export_config.destination.directory) / relative_target).as_posix()
    names = bundle.names()

    if dry_run:
        return PublishResult(
            asset_id=asset_id,
            version_number=version,
            project=project_slug,
            status="dry_run",
            destination_root=root,
            destination_path=display_path,
            files=names,
            bundle_digest=bundle.bundle_digest,
            manifest_sha256=manifest_file.sha256,
            destination_ref=head,
        )

    job = overview.job
    store.move(job.id, AssetStatus.publishing)
    try:
        if not target.exists():
            _write_version_folder(target, bundle.files)
        _atomic_write_text(index_path, index_text)
        publications.record(
            asset_id=asset_id,
            version_number=version,
            project_slug=project_slug,
            destination_path=display_path,
            bundle_digest=bundle.bundle_digest,
            manifest_sha256=manifest_file.sha256,
            destination_ref=head,
        )
        store.move(job.id, AssetStatus.published)
    except Exception as exc:
        try:
            store.event(job.id, "publish_failed", {"error": str(exc)})
            store.move(job.id, AssetStatus.failed)
        except Exception:
            pass
        if isinstance(exc, PublishError):
            raise
        raise PublishError(f"publishing {asset_id} v{version} failed: {exc}") from exc

    return PublishResult(
        asset_id=asset_id,
        version_number=version,
        project=project_slug,
        status="published",
        destination_root=root,
        destination_path=display_path,
        files=names,
        bundle_digest=bundle.bundle_digest,
        manifest_sha256=manifest_file.sha256,
        destination_ref=head,
    )


def build_export_bundle(
    settings: Settings,
    repository: AssetRepository,
    asset_id: str,
    project_slug: str,
) -> ExportBundle:
    """Build and validate the bundle for an approved version without touching any destination."""
    view = repository.get_asset(asset_id)
    stored = repository.latest_version(asset_id)
    if view is None or stored is None:
        raise PublishError(f"no asset named '{asset_id}' (or it has no versions)")
    try:
        style = resolve_for(settings, view.category, project_slug)
        export_config = load_export_config(style)
    except ValueError as exc:
        raise PublishError(str(exc)) from exc
    binding = BINDINGS.get(view.category)
    if binding is None or binding.collect_export is None:
        raise PublishError(f"no export rule is registered for category '{view.category}'")
    version = stored.version_number
    version_info = next(item for item in view.versions if item.version_number == version)
    client = ExportInput(
        settings=settings,
        repository=repository,
        asset_id=asset_id,
        version_number=version,
        category=view.category,
        project=project_slug,
        stored=stored,
        style=style,
        export=export_config,
        artifacts=tuple(repository.list_artifacts(asset_id, version)),
    )
    try:
        return _assemble_bundle(client, view, version_info, binding)
    except ExportError as exc:
        raise PublishError(str(exc)) from exc


def _assemble_bundle(
    client: ExportInput,
    view: AssetView,
    version_info: VersionView,
    binding: CategoryBinding,
) -> ExportBundle:
    assert binding.collect_export is not None
    _, qa_bytes = client.read_artifact("qa_report", suffix="qa_report.json")
    try:
        qa_report = json.loads(qa_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ExportError(f"qa_report.json is not valid JSON: {exc}") from exc
    if not isinstance(qa_report, dict) or qa_report.get("status") != "pass":
        raise ExportError(f"{client.asset_id} v{client.version_number} did not pass QA; failed QA blocks publication")
    if qa_report.get("asset_id") != client.asset_id or qa_report.get("version_number") != client.version_number:
        raise ExportError("qa_report.json belongs to a different asset or version")

    collected = binding.collect_export(client)
    if not collected.files:
        raise ExportError("the export rule produced no files")
    spec_bytes = (json.dumps(client.stored.spec, indent=2, sort_keys=True) + "\n").encode("utf-8")
    items: list[GameFile] = [
        *collected.files,
        GameFile(name="specification.json", kind="specification", data=spec_bytes),
        GameFile(name="qa_report.json", kind="qa_report", data=qa_bytes),
    ]
    names = [item.name for item in items]
    if len(set(names)) != len(names):
        raise ExportError("the export bundle contains duplicate file names")
    for name in names:
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise ExportError(f"unsafe export file name: {name!r}")

    godot_root = (
        godot_resource_root(client.export.godot.import_root, client.category, client.asset_id, client.version_number)
        if client.export.godot is not None
        else None
    )
    entries = [
        {
            "name": item.name,
            "kind": item.kind,
            "sha256": item.sha256,
            "size_bytes": item.size_bytes,
            "godot_path": f"{godot_root}/{item.name}" if godot_root else None,
        }
        for item in items
    ]
    manifest_payload = {
        "schema_version": "1.0",
        "asset_id": client.asset_id,
        "version": client.version_number,
        "name": view.name,
        "category": client.category,
        "subcategory": view.subcategory,
        "project": client.project,
        "pipeline": {"name": view.pipeline, "version": version_info.pipeline_version},
        "style": {
            "profile": version_info.style_id,
            "version": version_info.style_version,
            "resolved_hash": version_info.resolved_style_hash,
        },
        "spec_hash": version_info.spec_hash,
        "factory": {"name": "tbj-game-asset-factory", "version": client.settings.factory_version},
        "destination": {
            "directory": client.export.destination.directory,
            "formats": list(client.export.formats),
            "thumbnail_px": client.export.thumbnail_px,
        },
        "godot": (
            {"import_root": client.export.godot.import_root, "resource_root": godot_root}
            if client.export.godot is not None
            else None
        ),
        "validation": collected.validation,
        "files": entries,
    }
    manifest_bytes = (json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    manifest_file = GameFile(name=MANIFEST_NAME, kind="export_manifest", data=manifest_bytes)
    files = (*items, manifest_file)
    digest = content_hash({"files": [[item.name, item.sha256] for item in files]})
    return ExportBundle(
        asset_id=client.asset_id,
        version_number=client.version_number,
        category=client.category,
        project=client.project,
        files=files,
        bundle_digest=digest,
        manifest_sha256=manifest_file.sha256,
        godot_resource_root=godot_root,
        destination_directory=client.export.destination.directory,
    )


def _resolve_project(view: AssetView, project: str | None) -> str:
    if view.project is not None:
        if project is not None and project != view.project:
            raise PublishError(f"{view.asset_id} belongs to project '{view.project}', not '{project}'")
        return view.project
    if not project:
        raise PublishError(f"{view.asset_id} is shared (no project); pass --project <slug> to publish it")
    if not is_slug(project):
        raise PublishError(f"invalid project slug '{project}'")
    return project


def _existing_version_matches(target: Path, files: Sequence[GameFile]) -> bool:
    if not target.exists():
        return False
    if not target.is_dir():
        return False
    existing = sorted(path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file())
    if existing != sorted(item.name for item in files):
        return False
    for item in files:
        if (target / item.name).read_bytes() != item.data:
            return False
    return True


def _read_index(index_path: Path, project_slug: str) -> dict[str, Any]:
    if not index_path.exists():
        return {"schema_version": INDEX_SCHEMA_VERSION, "project": project_slug, "assets": {}}
    if not index_path.is_file():
        raise PublishError(f"{index_path} exists and is not a file; refusing to overwrite it")
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PublishError(f"existing index {index_path} cannot be read: {exc}") from exc
    if (
        not isinstance(data, dict)
        or data.get("schema_version") != INDEX_SCHEMA_VERSION
        or data.get("project") != project_slug
        or not isinstance(data.get("assets"), dict)
    ):
        raise PublishError(f"existing {index_path} is not a {project_slug} factory index; refusing to overwrite it")
    return data


def _write_version_folder(target: Path, files: Sequence[GameFile]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=target.parent))
    try:
        for item in files:
            (staging / item.name).write_bytes(item.data)
        staging.rename(target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex}")
    try:
        temporary.write_text(text, encoding="utf-8", newline="\n")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()
