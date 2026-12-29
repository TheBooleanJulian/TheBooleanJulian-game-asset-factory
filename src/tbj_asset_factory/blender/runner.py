"""Blender background runner.

Finds the Blender executable (TBJ_BLENDER, or Blender on PATH), runs one of the scripts in blender/scripts/ with a JSON
parameter file, and reads back the JSON result the script writes. Scripts run in a fresh factory-startup session with
a timeout, and their failures come back as BlenderError with the end of the log.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BLENDER_ENV = "TBJ_BLENDER"
SCRIPTS_DIR = Path(__file__).resolve().parent / "scripts"
DEFAULT_TIMEOUT_SECONDS = 900


class BlenderError(RuntimeError):
    """Blender is missing, or a script failed or timed out."""


def find_blender() -> Path:
    configured = os.environ.get(BLENDER_ENV)
    if configured:
        path = Path(configured)
        if path.is_file():
            return path
        raise BlenderError(f"{BLENDER_ENV} points to '{configured}', which is not a file")
    found = shutil.which("blender")
    if found:
        return Path(found)
    raise BlenderError(f"Blender not found. Install Blender or set {BLENDER_ENV} to the blender executable")


@dataclass(frozen=True)
class BlenderRunner:
    executable: Path
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS

    @classmethod
    def locate(cls) -> BlenderRunner:
        return cls(executable=find_blender())

    def version(self) -> str:
        completed = subprocess.run(
            [str(self.executable), "-b", "--factory-startup", "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
        for line in completed.stdout.splitlines():
            if line.startswith("Blender "):
                return line.split()[1]
        raise BlenderError("could not read the Blender version")

    def run(self, script: str, params: dict[str, Any], work_dir: Path) -> dict[str, Any]:
        """Run blender/scripts/<script>.py. The script writes its JSON result to the path given in params."""
        work_dir.mkdir(parents=True, exist_ok=True)
        result_path = work_dir / f"{script}.result.json"
        params_path = work_dir / f"{script}.params.json"
        if result_path.exists():
            result_path.unlink()

        payload = {**params, "result_path": str(result_path)}
        params_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

        command = [
            str(self.executable),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(SCRIPTS_DIR / f"{script}.py"),
            "--",
            "--params",
            str(params_path),
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise BlenderError(f"{script} timed out after {self.timeout_seconds} seconds") from exc

        if completed.returncode != 0 or not result_path.is_file():
            tail = "\n".join((completed.stdout + completed.stderr).splitlines()[-20:])
            raise BlenderError(f"{script} failed (exit code {completed.returncode}):\n{tail}")
        return json.loads(result_path.read_text(encoding="utf-8"))
