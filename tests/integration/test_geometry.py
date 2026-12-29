"""Runs real Blender. Skipped unless Blender is configured with TBJ_BLENDER or is on PATH."""

import json
import os
import shutil
from pathlib import Path

import pytest

from tbj_asset_factory.cli.main import main

pytestmark = pytest.mark.skipif(
    not (os.environ.get("TBJ_BLENDER") or shutil.which("blender")),
    reason="Blender not configured (set TBJ_BLENDER to the blender executable)",
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "vehicles" / "testmaker_block.json"
ASSET = "vehicle_testmaker_block"


def test_geometry_build_passes_checks_is_cached_and_feeds_references(factory_root: Path, capsys) -> None:
    root = ["--root", str(factory_root)]
    spec_path = factory_root / "testmaker_block.json"
    spec_path.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")

    assert main([*root, "init"]) == 0
    assert main([*root, "asset", "register", str(spec_path), "--project", "straits_run"]) == 0
    assert main([*root, "geometry", "build", ASSET]) == 0

    geometry = factory_root / "output" / ASSET / "v1" / "geometry"
    assert (geometry / "model.blend").is_file()
    assert (geometry / "model.glb").stat().st_size > 0
    report = json.loads((geometry / "geometry_report.json").read_text(encoding="utf-8"))
    assert report["review_status"] == "pass", report["findings"]
    assert report["stats"]["wheel_count"] == 4
    assert report["stats"]["symmetry_max_error"] < 0.001
    assert sorted(p.name for p in (geometry / "renders").glob("*.png")) == sorted(
        f"{view}.png"
        for view in ("front_ortho", "rear_ortho", "left_ortho", "right_ortho", "top_ortho", "perspective")
    )

    capsys.readouterr()
    assert main([*root, "geometry", "build", ASSET]) == 0
    assert capsys.readouterr().out.startswith("cached:")

    assert main([*root, "reference", "generate", ASSET, "--from-renders"]) == 0
    reference = factory_root / "output" / ASSET / "v1" / "reference" / "reference_sheet.png"
    assert reference.is_file()
