import copy
import json
from pathlib import Path

import yaml

from tbj_asset_factory.cli.main import main


def _write_specs(root: Path, example: dict, count: int) -> list[str]:
    folder = root / "batch_specs"
    folder.mkdir(exist_ok=True)
    names = []
    for index in range(1, count + 1):
        data = copy.deepcopy(example)
        data["model"] = f"Hatch {index:02d}"
        data["asset_id"] = f"vehicle_test_motors_hatch_{index:02d}"
        name = f"batch_specs/hatch_{index:02d}.json"
        (root / name).write_text(json.dumps(data), encoding="utf-8")
        names.append(name)
    return names


def _write_manifest(root: Path, batch_id: str, specs: list[str]) -> Path:
    path = root / f"{batch_id}.yaml"
    path.write_text(
        yaml.safe_dump({"batch_id": batch_id, "project": "straits_run", "items": [{"spec": s} for s in specs]}),
        encoding="utf-8",
    )
    return path


def test_ten_vehicle_batch_produces_every_version_and_is_idempotent(
    factory_root: Path, example_spec: dict, capsys
) -> None:
    root = ["--root", str(factory_root)]
    assert main([*root, "init"]) == 0
    specs = _write_specs(factory_root, example_spec, 10)
    manifest = _write_manifest(factory_root, "ten_hatches", specs)

    assert main([*root, "batch", "submit", str(manifest)]) == 0
    report = json.loads((factory_root / "output" / "batches" / "ten_hatches.json").read_text(encoding="utf-8"))
    assert report["counts"] == {"generated": 10, "cached": 0, "review_failed": 0, "failed": 0}
    assert all(item["elapsed_seconds"] >= 0 for item in report["items"])

    for index in range(1, 11):
        asset = f"vehicle_test_motors_hatch_{index:02d}"
        assert (factory_root / "output" / asset / "v1" / "reference" / "reference_sheet.png").is_file()

    capsys.readouterr()
    assert main([*root, "batch", "submit", str(manifest)]) == 0
    rerun = json.loads((factory_root / "output" / "batches" / "ten_hatches.json").read_text(encoding="utf-8"))
    assert rerun["counts"]["cached"] == 10
    assert rerun["counts"]["generated"] == 0


def test_bad_items_are_reported_and_do_not_stop_the_batch(factory_root: Path, example_spec: dict, capsys) -> None:
    root = ["--root", str(factory_root)]
    assert main([*root, "init"]) == 0
    good = _write_specs(factory_root, example_spec, 3)

    broken = copy.deepcopy(example_spec)
    broken["asset_id"] = "vehicle_test_motors_broken"
    broken["model"] = "Broken"
    broken["material_slots"] = ["glass"]
    (factory_root / "batch_specs" / "broken.json").write_text(json.dumps(broken), encoding="utf-8")

    manifest = _write_manifest(
        factory_root,
        "mixed",
        [good[0], "batch_specs/broken.json", "batch_specs/missing.json", "../outside.json", good[1], good[2]],
    )

    assert main([*root, "batch", "submit", str(manifest)]) == 1
    report = json.loads((factory_root / "output" / "batches" / "mixed.json").read_text(encoding="utf-8"))
    assert report["counts"] == {"generated": 3, "cached": 0, "review_failed": 0, "failed": 3}

    failures = {item["spec"]: item["message"] for item in report["items"] if item["status"] == "failed"}
    assert "missing required slot" in failures["batch_specs/broken.json"]
    assert "batch_specs/missing.json" in failures
    assert "must stay inside the batch folder" in failures["../outside.json"]


def test_reference_generate_command_uses_latest_version(factory_root: Path, example_spec: dict, capsys) -> None:
    root = ["--root", str(factory_root)]
    assert main([*root, "init"]) == 0
    spec_path = factory_root / "hatch.json"
    spec_path.write_text(json.dumps(example_spec), encoding="utf-8")
    assert main([*root, "asset", "register", str(spec_path), "--project", "straits_run"]) == 0
    capsys.readouterr()

    assert main([*root, "reference", "generate", "vehicle_test_motors_example_hatch"]) == 0
    assert "generated: vehicle_test_motors_example_hatch v1, 9 file(s)" in capsys.readouterr().out
    assert main([*root, "reference", "generate", "vehicle_test_motors_example_hatch"]) == 0
    assert "cached" in capsys.readouterr().out
    assert main([*root, "reference", "generate", "vehicle_nobody"]) == 1
