# Style guide: how the style files work

## Files

| File | Layer | Purpose |
| --- | --- | --- |
| `standards/global/style.yaml` | global | Visual identity (locked). Declares what lower layers may override. |
| `standards/3d/dimension.yaml` | dimension | Units, axes and tolerances for all 3D categories. |
| `standards/2d/dimension.yaml` | dimension | Colour space, format, bit depth and canvas limits for all 2D categories. |
| `standards/categories/vehicle.yaml` | category | Geometry profiles and triangle budgets for vehicles. |
| `standards/categories/sprite.yaml` | category | Canvas profiles (`icon`, `sprite`, `texture`) for 2D sprites. |
| `projects/straits_run.yaml`, `projects/shin_sekai.yaml` | project | Export settings for one game: formats, destination folder, Godot import root, thumbnail size. |

Layer files (not the global file) use this shape:

```yaml
layer: category            # dimension | category | project
name: vehicle              # must match the file name (or the folder, for dimension files)
dimension: "3d"            # category files only
sections:
  geometry:
    profiles:
      vehicle-default:
        triangle_budget: {min: 400, target: 600, max: 800}
```

## Rules

1. **Locked sections** are the global sections: `visual_identity`, `shading`, `colour`, `lighting`, `presentation`
   and `quality`. No other layer may set them. This keeps every game and category on one look.
2. **Overridable sections** are listed in `override_policy.overridable_sections` in the global file. Currently
   `geometry`, `reference`, `image` and `export`. A project layer may set `export` only; setting any other section is
   refused with `project_export_only`.
3. Precedence is global, then dimension, then category, then project. Later values win; the change is recorded.
4. Each layer kind may appear at most once in a resolution.
5. Bump `version` in `style.yaml` (semver) whenever the global content changes. The factory refuses to reuse a
   version with different content. Version 1.1.0 added `reference` to the overridable sections. Version 1.2.0 added `image`.
6. A `reference` section (vehicle category) fixes the reference sheet: canvas size, margin, grid, label height,
   background (`#RRGGBB`) and the view order. The six views are required exactly once each.
7. Geometry profile ids may contain hyphens (`vehicle-default`). Other names are lowercase with underscores.

Changing a reference layout after a version is registered is refused for that version: register the specification
again to get a new version.
## 2D image settings

`standards/2d/dimension.yaml` sets the output format for every 2D category: sRGB, PNG, 8-bit, with canvas sides between
16 and 4096 px. The sprite category defines the canvas profiles in its `image.profiles` section. Each profile sets the
width, height, background (`transparent` or `#RRGGBB`) and padding as a percentage of each side. Icons and sprites are
transparent. Textures are opaque on `#808080` with no padding.

A version whose resolved style has since changed refuses to run. Register the specification again to get a new version.

## Checking

```bash
uv run tbj-assets styles validate
```

It resolves every category against every project, prints each override, and reports invalid geometry profiles.
Any error exits with code 1.
