"""Godot export conventions: GLB inspection and res:// resource paths."""

from tbj_asset_factory.integrations.godot.glb import GlbError, GlbReport, inspect_glb, parse_glb


def godot_resource_root(import_root: str, category: str, asset_id: str, version: int) -> str:
    """The res:// folder a published version lives in inside a Godot project."""
    return f"{import_root.rstrip('/')}/{category}/{asset_id}/v{version}"


__all__ = ["GlbError", "GlbReport", "godot_resource_root", "inspect_glb", "parse_glb"]
