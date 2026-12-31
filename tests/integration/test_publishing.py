"""Publishing: export bundles, Godot layout, destinations, project index, publication records."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from sqlalchemy.exc import DBAPIError
from sqlalchemy import text

from tbj_asset_factory.cli.main import main
from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.common import AssetStatus as S
from tbj_asset_factory.contracts.review import ReviewReport
from tbj_asset_factory.core.publishing import PublishError, publish_asset
from tbj_asset_factory.integrations.godot import parse_glb
from tbj_asset_factory.processors.image import png_bytes
from tbj_asset_factory.storage.database import create_sqlite_engine
from tbj_asset_factory.storage.jobs import JobStore
from tbj_asset_factory.storage.publications import PublicationStore
from tbj_asset_factory.storage.repository import ArtifactRecord, AssetRepository

SPRITE_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sprites" / "testmaker_badge.json"
VEHICLE_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "vehicles" / "testmaker_block.json"
ASSET = "sprite_testmaker_badge"
VEHICLE = "vehicle_testmaker_block"
ROOT_DEST = "public/assets/factory"


@pytest.fixture
def root(factory_root: Path) -> list[str]:
    args = ["--root", str(factory_root)]
    assert main([*args, "init"]) == 0
    return args


def _open(factory_root: Path) -> tuple[Settings, AssetRepository]:
    settings = Settings.load(factory_root)
    return settings, AssetRepository(create_sqlite_engine(settings.database_path))


def _register(factory_root: Path, root: list[str], data: dict, project: str | None) -> None:
    path = factory_root / f"{data['asset_id']}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    args = [*root, "asset", "register", str(path)]
    if project is not None:
        args.extend(["--project", project])
    assert main(args) == 0


def _sprite_data(**changes) -> dict:
    data = json.loads(SPRITE_FIXTURE.read_text(encoding="utf-8"))
    data.update(changes)
    return data


def _approve_sprite(
    root: list[str],
    factory_root: Path,
    *,
    project: str | None = "straits_run",
    asset_id: str = ASSET,
    name: str = "Testmaker Badge",
    approve: bool = True,
) -> tuple[Settings, AssetRepository, dict]:
    data = _sprite_data(asset_id=asset_id, name=name)
    _register(factory_root, root, data, project)
    assert main([*root, "job", "run", asset_id]) == 0
    if approve:
        assert main([*root, "asset", "approve", asset_id, "--actor", "tester"]) == 0
    settings, repository = _open(factory_root)
    return settings, repository, data


def _destination(tmp_path: Path, name: str) -> Path:
    destination = tmp_path / name
    destination.mkdir()
    (destination / ".git").mkdir()
    return destination


@contextmanager
def _image(path: Path) -> Iterator[Image.Image]:
    with Image.open(path) as opened:
        opened.load()
        yield opened.copy()


def _make_glb() -> bytes:
    document = {
        "asset": {"version": "2.0", "generator": "publishing-test"},
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "body"}],
        "meshes": [{"name": "body", "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}],
        "materials": [{"name": "body_paint"}, {"name": "glass"}, {"name": "rubber"}],
        "accessors": [
            {"componentType": 5126, "count": 3, "type": "VEC3", "min": [-1.0, 0.0, -2.0], "max": [1.0, 1.5, 2.0]},
            {"componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
        "buffers": [{"byteLength": 4}],
    }
    encoded = json.dumps(document).encode("utf-8")
    encoded += b" " * ((4 - len(encoded) % 4) % 4)
    binary = b"\x00\x00\x00\x00"
    body = (
        struct.pack("<I4s", len(encoded), b"JSON")
        + encoded
        + struct.pack("<I4s", len(binary), b"BIN\x00")
        + binary
    )
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def _record(settings: Settings, repository: AssetRepository, asset_id: str, kind: str, relative_path: str, data: bytes) -> None:
    path = settings.output_dir / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    repository.record_artifacts(
        asset_id,
        1,
        [
            ArtifactRecord(
                kind=kind,
                relative_path=relative_path,
                sha256=hashlib.sha256(data).hexdigest(),
                size_bytes=len(data),
            )
        ],
    )


def _synthetic_approved_vehicle(
    settings: Settings, repository: AssetRepository, *, glb: bytes | None = None
) -> None:
    store = JobStore(repository.engine)
    job = store.open_job(VEHICLE, 1, "synthetic-vehicle-inputs")
    for state in (S.researching, S.generating, S.validating, S.awaiting_approval):
        store.move(job.id, state)
    assert store.decide(VEHICLE, 1, "approved", "tester", "synthetic") == "approved"

    _record(settings, repository, VEHICLE, "model_glb", f"{VEHICLE}/v1/geometry/model.glb", glb or _make_glb())
    _record(settings, repository, VEHICLE, "model_blend", f"{VEHICLE}/v1/geometry/model.blend", b"BLENDER-v503-test")
    sheet = Image.new("RGB", (400, 300), (128, 128, 128))
    draw = ImageDraw.Draw(sheet)
    draw.rectangle([60, 80, 340, 220], fill=(40, 80, 150))
    draw.rectangle([110, 60, 290, 150], fill=(200, 220, 240))
    _record(settings, repository, VEHICLE, "reference_sheet", f"{VEHICLE}/v1/reference/reference_sheet.png", png_bytes(sheet))
    render = Image.new("RGB", (300, 200), (128, 128, 128))
    ImageDraw.Draw(render).rectangle([50, 60, 250, 150], fill=(40, 80, 150))
    _record(settings, repository, VEHICLE, "render", f"{VEHICLE}/v1/geometry/renders/perspective.png", png_bytes(render))
    report = ReviewReport(asset_id=VEHICLE, version_number=1, status="pass", findings=[])
    qa = (json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True) + "\n").encode("utf-8")
    _record(settings, repository, VEHICLE, "qa_report", f"{VEHICLE}/v1/qa_report.json", qa)


def test_dry_run_then_publish_sprite_through_cli(
    root: list[str], factory_root: Path, tmp_path: Path, monkeypatch, capsys
) -> None:
    settings, repository, _ = _approve_sprite(root, factory_root)
    destination = _destination(tmp_path, "straits-run")
    monkeypatch.setenv("TBJ_DEST_STRAITS_RUN", str(destination))
    capsys.readouterr()

    assert main([*root, "publish", ASSET, "--dry-run"]) == 0
    dry_out = capsys.readouterr().out
    assert f"dry-run: would publish: {ASSET} v1 to straits_run" in dry_out
    assert "export_manifest.json" in dry_out
    assert not (destination / "public").exists()
    assert repository.get_asset(ASSET).status == "approved"
    assert PublicationStore(repository.engine).list_for_asset(ASSET) == []

    assert main([*root, "publish", ASSET]) == 0
    out = capsys.readouterr().out
    assert f"published: {ASSET} v1 to straits_run" in out
    assert f"{destination}" in out
    version_dir = destination / ROOT_DEST / "sprite" / ASSET / "v1"
    assert sorted(path.name for path in version_dir.iterdir()) == sorted(
        [f"{ASSET}.png", "thumbnail.png", "specification.json", "qa_report.json", "export_manifest.json"]
    )
    with _image(version_dir / f"{ASSET}.png") as image:
        assert image.size == (256, 256) and image.mode == "RGBA"
    with _image(version_dir / "thumbnail.png") as thumbnail:
        assert thumbnail.size == (256, 256) and thumbnail.mode == "RGBA"

    manifest = json.loads((version_dir / "export_manifest.json").read_text(encoding="utf-8"))
    assert manifest["asset_id"] == ASSET
    assert manifest["project"] == "straits_run"
    assert manifest["godot"] == {
        "import_root": "res://assets/factory",
        "resource_root": f"res://assets/factory/sprite/{ASSET}/v1",
    }
    entries = {entry["name"]: entry for entry in manifest["files"]}
    assert set(entries) == {f"{ASSET}.png", "thumbnail.png", "specification.json", "qa_report.json"}
    assert entries[f"{ASSET}.png"]["godot_path"] == f"res://assets/factory/sprite/{ASSET}/v1/{ASSET}.png"
    assert manifest["validation"]["image"] == {"width": 256, "height": 256, "mode": "RGBA", "format": "PNG"}
    assert json.loads((version_dir / "qa_report.json").read_text(encoding="utf-8"))["status"] == "pass"
    assert json.loads((version_dir / "specification.json").read_text(encoding="utf-8"))["asset_id"] == ASSET

    index = json.loads((destination / ROOT_DEST / "index.json").read_text(encoding="utf-8"))
    assert index["project"] == "straits_run"
    entry = index["assets"][ASSET]
    assert entry["version"] == 1
    assert entry["path"] == f"sprite/{ASSET}/v1"
    assert entry["manifest"] == f"sprite/{ASSET}/v1/export_manifest.json"
    assert entry["manifest_sha256"] == hashlib.sha256((version_dir / "export_manifest.json").read_bytes()).hexdigest()
    assert entry["bundle_digest"]
    assert entry["destination_ref"] is None

    repository = AssetRepository(create_sqlite_engine(settings.database_path))
    assert repository.get_asset(ASSET).status == "published"
    publications = PublicationStore(repository.engine).list_for_asset(ASSET)
    assert len(publications) == 1
    assert publications[0].project == "straits_run"
    assert publications[0].destination_path == f"{ROOT_DEST}/sprite/{ASSET}/v1"
    assert publications[0].destination_ref is None
    assert publications[0].bundle_digest == entry["bundle_digest"]

    capsys.readouterr()
    assert main([*root, "publish", ASSET]) == 0
    assert f"already published: {ASSET} v1 to straits_run" in capsys.readouterr().out
    assert len(PublicationStore(repository.engine).list_for_asset(ASSET)) == 1


def test_straits_run_and_shin_sekai_publish_independently(
    root: list[str], factory_root: Path, tmp_path: Path, monkeypatch
) -> None:
    straits_destination = _destination(tmp_path, "straits-run")
    shin_destination = _destination(tmp_path, "shin-sekai")
    monkeypatch.setenv("TBJ_DEST_STRAITS_RUN", str(straits_destination))
    monkeypatch.setenv("TBJ_DEST_SHIN_SEKAI", str(shin_destination))

    settings, repository, _ = _approve_sprite(root, factory_root, project="straits_run")
    straits_result = publish_asset(settings, repository, ASSET)
    assert straits_result.status == "published" and straits_result.project == "straits_run"

    shin_asset = "sprite_testmaker_shin_icon"
    settings2, repository2, _ = _approve_sprite(
        root, factory_root, project="shin_sekai", asset_id=shin_asset, name="Testmaker Shin Icon"
    )
    shin_result = publish_asset(settings2, repository2, shin_asset)
    assert shin_result.status == "published" and shin_result.project == "shin_sekai"

    assert (shin_destination / ROOT_DEST / "sprite" / shin_asset / "v1" / f"{shin_asset}.png").is_file()
    assert not (straits_destination / ROOT_DEST / "sprite" / shin_asset).exists()
    assert not (shin_destination / ROOT_DEST / "sprite" / ASSET).exists()
    straits_index = json.loads((straits_destination / ROOT_DEST / "index.json").read_text(encoding="utf-8"))
    shin_index = json.loads((shin_destination / ROOT_DEST / "index.json").read_text(encoding="utf-8"))
    assert set(straits_index["assets"]) == {ASSET}
    assert set(shin_index["assets"]) == {shin_asset}
    assert straits_index["project"] == "straits_run" and shin_index["project"] == "shin_sekai"

    with pytest.raises(PublishError, match="belongs to project 'shin_sekai'"):
        publish_asset(settings2, repository2, shin_asset, project="straits_run")


def test_shared_asset_needs_a_project_argument(
    root: list[str], factory_root: Path, tmp_path: Path, monkeypatch
) -> None:
    settings, repository, _ = _approve_sprite(root, factory_root, project=None)
    destination = _destination(tmp_path, "shared-run")
    monkeypatch.setenv("TBJ_DEST_STRAITS_RUN", str(destination))

    with pytest.raises(PublishError, match="shared"):
        publish_asset(settings, repository, ASSET)
    result = publish_asset(settings, repository, ASSET, project="straits_run")
    assert result.status == "published" and result.project == "straits_run"
    assert (destination / ROOT_DEST / "sprite" / ASSET / "v1" / f"{ASSET}.png").is_file()


def test_missing_or_invalid_destination_is_refused(
    root: list[str], factory_root: Path, tmp_path: Path
) -> None:
    settings, repository, _ = _approve_sprite(root, factory_root)
    with pytest.raises(PublishError, match="is not configured"):
        publish_asset(settings, repository, ASSET)
    with pytest.raises(PublishError, match="does not exist"):
        publish_asset(settings, repository, ASSET, destination=tmp_path / "missing")
    not_a_checkout = tmp_path / "plain-folder"
    not_a_checkout.mkdir()
    with pytest.raises(PublishError, match=r"no \.git"):
        publish_asset(settings, repository, ASSET, destination=not_a_checkout)

    repository = AssetRepository(create_sqlite_engine(settings.database_path))
    assert repository.get_asset(ASSET).status == "approved"
    assert PublicationStore(repository.engine).list_for_asset(ASSET) == []


def test_unapproved_version_cannot_be_published(
    root: list[str], factory_root: Path, tmp_path: Path, monkeypatch
) -> None:
    settings, repository, _ = _approve_sprite(root, factory_root, approve=False)
    destination = _destination(tmp_path, "unapproved-run")
    monkeypatch.setenv("TBJ_DEST_STRAITS_RUN", str(destination))

    with pytest.raises(PublishError, match="only approved versions can be published"):
        publish_asset(settings, repository, ASSET)
    assert not (destination / "public").exists()
    assert repository.get_asset(ASSET).status == "awaiting_approval"


def test_existing_conflicting_files_and_bad_index_are_not_overwritten(
    root: list[str], factory_root: Path, tmp_path: Path
) -> None:
    settings, repository, _ = _approve_sprite(root, factory_root)

    conflict_destination = _destination(tmp_path, "conflict-files")
    target = conflict_destination / ROOT_DEST / "sprite" / ASSET / "v1"
    target.mkdir(parents=True)
    (target / f"{ASSET}.png").write_text("unrelated", encoding="utf-8")
    with pytest.raises(PublishError, match="already contains different files"):
        publish_asset(settings, repository, ASSET, destination=conflict_destination)
    assert (target / f"{ASSET}.png").read_text(encoding="utf-8") == "unrelated"
    assert repository.get_asset(ASSET).status == "approved"
    assert PublicationStore(repository.engine).list_for_asset(ASSET) == []

    bad_index_destination = _destination(tmp_path, "bad-index")
    bad_index = bad_index_destination / ROOT_DEST / "index.json"
    bad_index.parent.mkdir(parents=True)
    bad_index.write_text("{not json", encoding="utf-8")
    with pytest.raises(PublishError, match="cannot be read"):
        publish_asset(settings, repository, ASSET, destination=bad_index_destination)
    assert bad_index.read_text(encoding="utf-8") == "{not json"

    foreign_index_destination = _destination(tmp_path, "foreign-index")
    foreign_index = foreign_index_destination / ROOT_DEST / "index.json"
    foreign_index.parent.mkdir(parents=True)
    foreign_index.write_text(
        json.dumps({"schema_version": "1.0", "project": "someone_else", "assets": {}}), encoding="utf-8"
    )
    with pytest.raises(PublishError, match="not a straits_run factory index"):
        publish_asset(settings, repository, ASSET, destination=foreign_index_destination)


def test_vehicle_bundle_is_validated_and_published_to_the_godot_layout(
    root: list[str], factory_root: Path, tmp_path: Path
) -> None:
    _register(factory_root, root, json.loads(VEHICLE_FIXTURE.read_text(encoding="utf-8")), "straits_run")
    settings, repository = _open(factory_root)
    _synthetic_approved_vehicle(settings, repository)
    destination = _destination(tmp_path, "vehicle-run")

    result = publish_asset(settings, repository, VEHICLE, destination=destination)

    assert result.status == "published"
    version_dir = destination / ROOT_DEST / "vehicle" / VEHICLE / "v1"
    assert sorted(path.name for path in version_dir.iterdir()) == sorted(
        [
            f"{VEHICLE}.glb",
            f"{VEHICLE}.blend",
            f"{VEHICLE}_reference_sheet.png",
            "thumbnail.png",
            "specification.json",
            "qa_report.json",
            "export_manifest.json",
        ]
    )
    report = parse_glb((version_dir / f"{VEHICLE}.glb").read_bytes())
    assert report.generator == "publishing-test"
    assert report.triangle_count == 1
    assert report.material_names == ("body_paint", "glass", "rubber")
    with _image(version_dir / "thumbnail.png") as thumbnail:
        assert thumbnail.size == (256, 256) and thumbnail.mode == "RGB"

    manifest = json.loads((version_dir / "export_manifest.json").read_text(encoding="utf-8"))
    assert manifest["category"] == "vehicle"
    assert manifest["godot"]["resource_root"] == f"res://assets/factory/vehicle/{VEHICLE}/v1"
    assert manifest["validation"]["glb"]["triangles"] == 1
    assert manifest["validation"]["glb"]["materials"] == 3
    entries = {entry["name"]: entry for entry in manifest["files"]}
    assert entries[f"{VEHICLE}.glb"]["godot_path"] == f"res://assets/factory/vehicle/{VEHICLE}/v1/{VEHICLE}.glb"
    assert entries[f"{VEHICLE}.blend"]["kind"] == "model_blend"
    assert (version_dir / f"{VEHICLE}.blend").read_bytes() == b"BLENDER-v503-test"
    assert entries[f"{VEHICLE}_reference_sheet.png"]["kind"] == "reference_sheet"

    repository = AssetRepository(create_sqlite_engine(settings.database_path))
    assert repository.get_asset(VEHICLE).status == "published"


def test_corrupt_glb_blocks_vehicle_publication(
    root: list[str], factory_root: Path, tmp_path: Path
) -> None:
    _register(factory_root, root, json.loads(VEHICLE_FIXTURE.read_text(encoding="utf-8")), "straits_run")
    settings, repository = _open(factory_root)
    _synthetic_approved_vehicle(settings, repository, glb=b"not a glb file")

    destination = _destination(tmp_path, "corrupt-glb-run")
    with pytest.raises(PublishError, match="GLB export validation failed"):
        publish_asset(settings, repository, VEHICLE, destination=destination)
    assert not (destination / ROOT_DEST).exists()
    assert repository.get_asset(VEHICLE).status == "approved"


def test_publications_are_append_only(root: list[str], factory_root: Path, tmp_path: Path) -> None:
    settings, repository, _ = _approve_sprite(root, factory_root)
    destination = _destination(tmp_path, "append-only-run")
    publish_asset(settings, repository, ASSET, destination=destination)

    engine = create_sqlite_engine(settings.database_path)
    with engine.begin() as connection:
        with pytest.raises(DBAPIError, match="append-only"):
            connection.execute(text("UPDATE publications SET destination_path = 'elsewhere'"))
    with engine.begin() as connection:
        with pytest.raises(DBAPIError, match="append-only"):
            connection.execute(text("DELETE FROM publications"))


def test_destination_git_head_is_recorded(
    root: list[str], factory_root: Path, tmp_path: Path
) -> None:
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    settings, repository, _ = _approve_sprite(root, factory_root)
    destination = tmp_path / "git-game"
    destination.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=destination, check=True)
    subprocess.run(
        ["git", "-c", "user.email=tester@example.com", "-c", "user.name=Tester", "commit", "-q", "--allow-empty", "-m", "init"],
        cwd=destination,
        check=True,
    )
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=destination, capture_output=True, text=True, check=True
    ).stdout.strip()

    result = publish_asset(settings, repository, ASSET, destination=destination)

    assert result.destination_ref == head
    publication = PublicationStore(repository.engine).find(ASSET, 1, "straits_run")
    assert publication is not None and publication.destination_ref == head
    index = json.loads((destination / ROOT_DEST / "index.json").read_text(encoding="utf-8"))
    assert index["assets"][ASSET]["destination_ref"] == head


@pytest.mark.skipif(
    not (os.environ.get("TBJ_BLENDER") or shutil.which("blender")),
    reason="Blender not configured (set TBJ_BLENDER to the blender executable)",
)
def test_vehicle_job_publishes_real_blender_export(
    root: list[str], factory_root: Path, tmp_path: Path
) -> None:
    _register(factory_root, root, json.loads(VEHICLE_FIXTURE.read_text(encoding="utf-8")), "straits_run")
    assert main([*root, "job", "run", VEHICLE]) == 0
    assert main([*root, "asset", "approve", VEHICLE, "--actor", "tester"]) == 0
    settings, repository = _open(factory_root)
    destination = _destination(tmp_path, "blender-run")

    result = publish_asset(settings, repository, VEHICLE, destination=destination)

    assert result.status == "published"
    glb_path = destination / ROOT_DEST / "vehicle" / VEHICLE / "v1" / f"{VEHICLE}.glb"
    report = parse_glb(glb_path.read_bytes())
    assert report.mesh_count >= 4
    assert report.material_count >= 3
    assert 400 <= report.triangle_count <= 800
    assert report.bounds_min is not None and report.bounds_max is not None
    manifest = json.loads((glb_path.parent / "export_manifest.json").read_text(encoding="utf-8"))
    assert manifest["validation"]["glb"]["triangles"] == report.triangle_count
    assert manifest["godot"]["resource_root"] == f"res://assets/factory/vehicle/{VEHICLE}/v1"
