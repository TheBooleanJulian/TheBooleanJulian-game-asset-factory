import json
from pathlib import Path

from tbj_asset_factory.cli.main import main


def test_end_to_end_cli_flow(factory_root: Path, honda_spec: dict, capsys) -> None:
    root = ["--root", str(factory_root)]
    spec_path = factory_root / "honda.json"
    spec_path.write_text(json.dumps(honda_spec), encoding="utf-8")

    assert main([*root, "init"]) == 0
    assert (factory_root / "data" / "factory.db").exists()
    assert (factory_root / "assets" / "inbox").is_dir()

    assert main([*root, "styles", "validate"]) == 0
    assert main([*root, "asset", "validate", str(spec_path)]) == 0

    assert main([*root, "asset", "register", str(spec_path), "--project", "straits_run"]) == 0
    assert main([*root, "asset", "register", str(spec_path), "--project", "straits_run"]) == 0

    capsys.readouterr()
    assert main([*root, "asset", "show", "vehicle_honda_freed_gb"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["asset_id"] == "vehicle_honda_freed_gb"
    assert [v["version"] for v in shown["versions"]] == [1]

    assert main([*root, "asset", "list"]) == 0
    assert main([*root, "schemas", "export"]) == 0


def test_register_before_init_gives_clear_error(factory_root: Path, honda_spec: dict, capsys) -> None:
    spec_path = factory_root / "honda.json"
    spec_path.write_text(json.dumps(honda_spec), encoding="utf-8")

    assert main(["--root", str(factory_root), "asset", "register", str(spec_path)]) == 1
    assert "run `tbj-assets init` first" in capsys.readouterr().err


def test_invalid_specification_exits_nonzero_with_location(factory_root: Path, honda_spec: dict, capsys) -> None:
    honda_spec["material_slots"] = ["glass"]
    spec_path = factory_root / "bad.json"
    spec_path.write_text(json.dumps(honda_spec), encoding="utf-8")

    assert main(["--root", str(factory_root), "asset", "validate", str(spec_path)]) == 1
    assert "missing required slot" in capsys.readouterr().err
