"""tbj-assets command-line interface. Business logic lives in core/ and storage/; this module parses and prints."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from tbj_asset_factory.blender.runner import BlenderError, BlenderRunner
from tbj_asset_factory.config import ConfigError, Settings
from tbj_asset_factory.contracts.schema_export import SCHEMA_FILES, render_schema
from tbj_asset_factory.core.registry import (
    BINDINGS,
    RegistryError,
    register_submission,
    validate_submission,
)
from tbj_asset_factory.core.batch import load_manifest, run_batch
from tbj_asset_factory.core.production import ProductionError, produce_geometry, produce_latest_reference
from tbj_asset_factory.pipelines.vehicle.geometry import GeometryError
from tbj_asset_factory.pipelines.vehicle.reference import OutputConflictError
from tbj_asset_factory.core.jobs import JobError, run_asset_job
from tbj_asset_factory.core.project_profiles import check_export_config
from tbj_asset_factory.core.publishing import PublishError, publish_asset
from tbj_asset_factory.core.state import InvalidTransition
from tbj_asset_factory.dashboard.server import DEFAULT_PORT
from tbj_asset_factory.providers.render import RenderedViewProvider
from tbj_asset_factory.storage.jobs import JobStore, JobStoreError
from tbj_asset_factory.core.style_resolver import StyleResolutionError
from tbj_asset_factory.core.styles import (
    StyleFileError,
    available_categories,
    available_projects,
    global_style_hash,
    load_global_style,
    load_projects,
    resolve_for,
)
from tbj_asset_factory.providers.registry import load_providers
from tbj_asset_factory.storage.database import create_sqlite_engine, migrate
from tbj_asset_factory.storage.repository import AssetRepository, ProjectSnapshot, RepositoryError

ASSET_FOLDERS = ("inbox", "working", "approved", "rejected", "archive")


class CliError(Exception):
    """A user-facing error with a clear message."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tbj-assets", description="TBJ Game Asset Factory")
    parser.add_argument("--root", type=Path, default=None, help="repository root (default: auto-detect)")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("init", help="create folders, migrate the database and sync projects")

    styles = commands.add_parser("styles", help="style configuration")
    styles.add_subparsers(dest="action", required=True).add_parser("validate", help="resolve and check every style combination")

    asset = commands.add_parser("asset", help="asset specifications and records")
    actions = asset.add_subparsers(dest="action", required=True)
    validate = actions.add_parser("validate", help="validate a specification file")
    validate.add_argument("spec", type=Path)
    register = actions.add_parser("register", help="record a specification as an immutable asset version")
    register.add_argument("spec", type=Path)
    register.add_argument("--project", default=None, help="project slug, e.g. straits_run")
    show = actions.add_parser("show", help="show an asset and its versions")
    show.add_argument("asset_id")
    actions.add_parser("list", help="list registered assets")
    approve = actions.add_parser("approve", help="approve the latest version (it must be awaiting approval)")
    approve.add_argument("asset_id")
    approve.add_argument("--actor", required=True, help="who approves, e.g. a name or initials")
    approve.add_argument("--reason", default=None)
    reject = actions.add_parser("reject", help="send the latest version back for revision")
    reject.add_argument("asset_id")
    reject.add_argument("--actor", required=True)
    reject.add_argument("--reason", required=True)

    dashboard = commands.add_parser("dashboard", help="read-only local dashboard")
    dashboard_serve = dashboard.add_subparsers(dest="action", required=True).add_parser(
        "serve", help="serve the dashboard on 127.0.0.1 (loopback only)"
    )
    dashboard_serve.add_argument("--port", type=int, default=DEFAULT_PORT)

    publish = commands.add_parser("publish", help="export an approved version into its game's configured destination")
    publish.add_argument("asset_id")
    publish.add_argument("--project", default=None, help="project slug for shared assets")
    publish.add_argument("--dry-run", action="store_true", help="check and report what would be written, without writing")
    publish.add_argument(
        "--destination",
        type=Path,
        default=None,
        help="game checkout to publish into (default: the project's TBJ_DEST_<PROJECT> environment variable)",
    )

    job = commands.add_parser("job", help="orchestrated asset run for a category pipeline (vehicle, sprite)")
    job_actions = job.add_subparsers(dest="action", required=True)
    job_run = job_actions.add_parser("run", help="run or resume the job for an asset's latest version")
    job_run.add_argument("asset_id")
    job_status = job_actions.add_parser("status", help="show the latest job and its stages")
    job_status.add_argument("asset_id")

    reference = commands.add_parser("reference", help="reference views and sheets")
    reference_actions = reference.add_subparsers(dest="action", required=True)
    generate = reference_actions.add_parser("generate", help="produce references for an asset's latest version")
    generate.add_argument("asset_id")
    generate.add_argument(
        "--from-renders",
        action="store_true",
        help="use the views rendered by 'geometry build' instead of the mock image provider",
    )

    geometry = commands.add_parser("geometry", help="Blender model, glTF export, checks and renders")
    geometry_build = geometry.add_subparsers(dest="action", required=True).add_parser(
        "build", help="build, export and check the model for an asset's latest version"
    )
    geometry_build.add_argument("asset_id")

    batch = commands.add_parser("batch", help="batch runs")
    batch_actions = batch.add_subparsers(dest="action", required=True)
    submit = batch_actions.add_parser("submit", help="register and produce every spec listed in a batch manifest")
    submit.add_argument("manifest", type=Path)

    commands.add_parser("schemas", help="export JSON Schema files").add_subparsers(
        dest="action", required=True
    ).add_parser("export", help="write schemas/ from the Pydantic contracts")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = Settings.load(args.root)
        return _dispatch(args, settings)
    except (
        ConfigError,
        ProductionError,
        StyleFileError,
        StyleResolutionError,
        RegistryError,
        RepositoryError,
        GeometryError,
        OutputConflictError,
        BlenderError,
        JobStoreError,
        JobError,
        PublishError,
        InvalidTransition,
        CliError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except ValidationError as exc:
        print(f"error: {_format_validation(exc)}", file=sys.stderr)
        return 1


def _dispatch(args: argparse.Namespace, settings: Settings) -> int:
    if args.command == "init":
        return _init(settings)
    if args.command == "styles":
        return _styles_validate(settings)
    if args.command == "asset":
        if args.action == "validate":
            return _asset_validate(settings, args.spec)
        if args.action == "register":
            return _asset_register(settings, args.spec, args.project)
        if args.action == "show":
            return _asset_show(settings, args.asset_id)
        if args.action == "list":
            return _asset_list(settings)
        if args.action in ("approve", "reject"):
            decision = "approved" if args.action == "approve" else "rejected"
            return _asset_decide(settings, args.asset_id, decision, args.actor, args.reason)
    if args.command == "dashboard" and args.action == "serve":
        return _dashboard_serve(settings, args.port)
    if args.command == "publish":
        return _publish(settings, args.asset_id, args.project, args.dry_run, args.destination)
    if args.command == "job":
        if args.action == "run":
            return _job_run(settings, args.asset_id)
        if args.action == "status":
            return _job_status(settings, args.asset_id)
    if args.command == "reference" and args.action == "generate":
        return _reference_generate(settings, args.asset_id, args.from_renders)
    if args.command == "geometry" and args.action == "build":
        return _geometry_build(settings, args.asset_id)
    if args.command == "batch" and args.action == "submit":
        return _batch_submit(settings, args.manifest)
    if args.command == "schemas":
        return _schemas_export(settings)
    raise CliError(f"unknown command: {args.command}")


def _reference_generate(settings: Settings, asset_id: str, from_renders: bool) -> int:
    repository = _open_repository(settings)
    providers = load_providers(settings)
    if from_renders:
        stored = repository.latest_version(asset_id)
        if stored is None:
            raise CliError(f"no asset named '{asset_id}' (or it has no versions)")
        geometry_dir = settings.output_dir / asset_id / f"v{stored.version_number}" / "geometry"
        report_path = geometry_dir / "geometry_report.json"
        if not report_path.is_file():
            raise CliError(f"no geometry for {asset_id} v{stored.version_number}; run 'geometry build {asset_id}' first")
        blender_version = json.loads(report_path.read_text(encoding="utf-8"))["blender_version"]
        providers = replace(
            providers,
            image=RenderedViewProvider(geometry_dir / "renders", blender_version=blender_version),
        )
    asset, version, status, files = produce_latest_reference(settings, repository, providers, asset_id)
    print(f"{status}: {asset} v{version}, {files} file(s) in {settings.output_dir / asset / f'v{version}'}")
    return 1 if status == "review_failed" else 0


def _dashboard_serve(settings: Settings, port: int) -> int:
    from tbj_asset_factory.dashboard.server import make_server

    try:
        server = make_server(settings, port)
    except RuntimeError as exc:
        raise CliError(str(exc)) from exc
    address = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"dashboard (read-only, loopback only): {address}  Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _publish(settings: Settings, asset_id: str, project: str | None, dry_run: bool, destination: Path | None) -> int:
    repository = _open_repository(settings)
    result = publish_asset(
        settings,
        repository,
        asset_id,
        project=project,
        dry_run=dry_run,
        destination=destination,
    )
    root = f"{result.destination_root}/" if result.destination_root else ""
    if result.status == "already_published":
        print(
            f"already published: {result.asset_id} v{result.version_number} to {result.project} "
            f"at {result.destination_path}"
        )
        return 0
    verb = "would publish" if result.status == "dry_run" else "published"
    prefix = "dry-run: " if result.status == "dry_run" else ""
    print(f"{prefix}{verb}: {result.asset_id} v{result.version_number} to {result.project} at {root}{result.destination_path}")
    print(f"  files: {', '.join(result.files)}")
    print(f"  destination ref: {result.destination_ref or 'none'}")
    return 0


def _job_run(settings: Settings, asset_id: str) -> int:
    repository = _open_repository(settings)
    providers = load_providers(settings)
    result = run_asset_job(settings, repository, providers, asset_id)
    print(f"{result.state}: {result.asset_id} v{result.version_number}. {result.message}")
    if result.ran or result.reused:
        print(f"ran: {', '.join(result.ran) or '-'}; reused: {', '.join(result.reused) or '-'}")
    return 0 if result.state in ("awaiting_approval", "approved", "published") else 1


def _job_status(settings: Settings, asset_id: str) -> int:
    repository = _open_repository(settings)
    overview = JobStore(repository.engine).overview(asset_id)
    if overview is None:
        raise CliError(f"no job for asset '{asset_id}'; run 'job run {asset_id}' first")
    job = overview.job
    print(f"{job.state}: {asset_id} v{job.version_number} (job {job.id}, inputs {job.input_hash[:12]})")
    for stage in overview.stages:
        detail = f" - {stage.error}" if stage.error else ""
        print(f"  {stage.name}: {stage.status} (attempt {stage.attempt}){detail}")
    return 0


def _asset_decide(settings: Settings, asset_id: str, decision: str, actor: str, reason: str | None) -> int:
    repository = _open_repository(settings)
    stored = repository.latest_version(asset_id)
    if stored is None:
        raise CliError(f"no asset named '{asset_id}' (or it has no versions)")
    state = JobStore(repository.engine).decide(asset_id, stored.version_number, decision, actor, reason)
    print(f"{state}: {asset_id} v{stored.version_number} ({decision} by {actor.strip()})")
    return 0


def _geometry_build(settings: Settings, asset_id: str) -> int:
    repository = _open_repository(settings)
    runner = BlenderRunner.locate()
    version, status, files = produce_geometry(settings, repository, runner, asset_id)
    print(f"{status}: {asset_id} v{version}, {files} file(s) in {settings.output_dir / asset_id / f'v{version}' / 'geometry'}")
    return 1 if status == "review_failed" else 0


def _batch_submit(settings: Settings, manifest_path: Path) -> int:
    if not manifest_path.is_file():
        raise CliError(f"no such batch manifest: {manifest_path}")
    manifest = load_manifest(manifest_path)
    repository = _open_repository(settings)
    providers = load_providers(settings)
    report = run_batch(
        settings=settings,
        repository=repository,
        providers=providers,
        manifest=manifest,
        base_dir=manifest_path.parent,
    )
    for item in report["items"]:
        version = f"v{item['version']}" if item["version"] else "-"
        detail = item["message"] or f"{item['asset_id'] or ''} {version}".strip()
        print(f"{item['status']:<14} {item['spec']}  {detail}")
    counts = report["counts"]
    print("totals: " + ", ".join(f"{name} {counts[name]}" for name in counts))
    print(f"report: {settings.output_dir / 'batches' / (manifest.batch_id + '.json')}")
    return 0 if counts["failed"] == 0 and counts["review_failed"] == 0 else 1


def _init(settings: Settings) -> int:
    for folder in ASSET_FOLDERS:
        (settings.assets_dir / folder).mkdir(parents=True, exist_ok=True)

    engine = create_sqlite_engine(settings.database_path)
    migrate(engine)
    projects = load_projects(settings)
    AssetRepository(engine).sync_projects(_snapshots(projects))
    engine.dispose()

    print(f"database ready: {settings.database_path}")
    print(f"projects synced: {len(projects)}")
    print(f"asset folders: {settings.assets_dir}")
    return 0


def _styles_validate(settings: Settings) -> int:
    style = load_global_style(settings)
    print(f"global style {style.style_id} {style.version} (hash {global_style_hash(style)[:12]})")

    categories = available_categories(settings)
    if not categories:
        raise CliError("no category profiles found in standards/categories/")

    failures = 0
    for category in categories:
        binding = BINDINGS.get(category)
        for project in [None, *available_projects(settings)]:
            resolved = resolve_for(settings, category, project)
            label = f"{category} + {project or 'no project'}"
            print(f"OK {label}: hash {resolved.content_hash[:12]}, {len(resolved.overrides)} override(s)")
            for override in resolved.overrides:
                print(f"  override {override.path} ({override.layer}): {override.previous!r} -> {override.value!r}")
            if binding is not None:
                for problem in binding.check_style(resolved):
                    print(f"  invalid: {problem}")
                    failures += 1
            if project is not None:
                for problem in check_export_config(resolved):
                    print(f"  invalid: {problem}")
                    failures += 1

    return 1 if failures else 0


def _asset_validate(settings: Settings, spec_path: Path) -> int:
    validated = validate_submission(settings, _read_json(spec_path))
    print(f"OK {validated.record.asset_id} ({validated.record.name})")
    print(f"  style {validated.style.style_id} {validated.style.version}, pipeline {validated.record.production.pipeline} {validated.pipeline_version}")
    for note in validated.notes:
        print(f"  {note}")
    return 0


def _asset_register(settings: Settings, spec_path: Path, project: str | None) -> int:
    data = _read_json(spec_path)
    repository = _open_repository(settings)
    result = register_submission(settings, repository, data, project)
    if result.version_created:
        kind = "new asset" if result.asset_created else "new version"
        print(f"recorded {result.asset_id} version {result.version_number} ({kind}), spec hash {result.spec_hash[:12]}")
    else:
        print(f"unchanged: {result.asset_id} version {result.version_number} already matches this specification")
    return 0


def _asset_show(settings: Settings, asset_id: str) -> int:
    view = _open_repository(settings).get_asset(asset_id)
    if view is None:
        raise CliError(f"no asset named '{asset_id}'")
    print(json.dumps(view.to_dict(), indent=2))
    return 0


def _asset_list(settings: Settings) -> int:
    summaries = _open_repository(settings).list_assets()
    if not summaries:
        print("no assets registered")
    for summary in summaries:
        version = f"v{summary.latest_version}" if summary.latest_version else "-"
        print(f"{summary.asset_id}\t{version}\t{summary.status}\t{summary.project or 'shared'}")
    return 0


def _schemas_export(settings: Settings) -> int:
    for relative, model in SCHEMA_FILES.items():
        path = settings.schemas_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(render_schema(model))
        print(f"wrote schemas/{relative}")
    return 0


def _open_repository(settings: Settings) -> AssetRepository:
    if not settings.database_path.exists():
        raise CliError("database is not initialised; run `tbj-assets init` first")
    repository = AssetRepository(create_sqlite_engine(settings.database_path))
    if not repository.schema_ready():
        raise CliError("database is not initialised; run `tbj-assets init` first")
    return repository


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise CliError(f"no such file: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CliError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise CliError(f"{path}: the specification must be a JSON object")
    return data


def _snapshots(projects: Sequence[Any]) -> list[ProjectSnapshot]:
    return [
        ProjectSnapshot(
            slug=project.name,
            display_name=project.display_name or project.name,
            export=project.sections.get("export", {}),
        )
        for project in projects
    ]


def _format_validation(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "(root)"
        parts.append(f"{location}: {error['msg']}")
    return "; ".join(parts)


if __name__ == "__main__":
    sys.exit(main())
