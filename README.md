# TBJ Game Asset Factory

Standardised 2D and 3D game asset production for TheBooleanJulian's games (STRAITS RUN and SHIN SEKAI).
Assets are specified, validated, versioned and then published into each game's repository.

**Status: Milestone 0 (foundation).** Specifications, style inheritance, immutable asset versions and the CLI work
and are tested. No geometry, rendering, AI generation or publishing exists yet. See `docs/implementation-plan.md`.

## Setup

Requires [uv](https://docs.astral.sh/uv/). The Python version is pinned in `.python-version` (3.13).

```bash
uv sync --all-groups
```

## Test

No API keys or Blender are needed.

```bash
uv run pytest
```

## Use

Run from the repository (the CLI finds `config/factory.yaml` by walking up from the current folder), or pass `--root`.

```bash
uv run tbj-assets init                                   # folders, database, projects
uv run tbj-assets styles validate                        # resolve every style combination
uv run tbj-assets asset validate path/to/spec.json       # check a vehicle specification
uv run tbj-assets asset register path/to/spec.json --project straits_run
uv run tbj-assets asset show vehicle_honda_freed_gb
uv run tbj-assets asset list
uv run tbj-assets schemas export                         # regenerate schemas/ from the contracts
```

Exit code is 0 on success and 1 on any validation or storage error.

`tests/fixtures/vehicles/honda_freed_gb.json` is a starting specification with every researched dimension left null, as the brief requires. Replace the placeholder source before any production run.

## Configuration

| Item | Where | Notes |
| --- | --- | --- |
| Factory and pipeline versions | `config/factory.yaml` | Recorded on every asset version. |
| Database path | `config/storage.yaml`, overridden by `TBJ_FACTORY_DATABASE` | SQLite; `data/` is git-ignored. |
| Repository root | `TBJ_FACTORY_ROOT` or `--root` | Otherwise auto-detected. |
| Global style | `standards/global/style.yaml` | Locked visual identity. |
| Dimension layer | `standards/3d/dimension.yaml` | Units and axes for 3D. |
| Category profile | `standards/categories/vehicle.yaml` | Geometry budgets and wheel profile. |
| Project layer | `projects/<slug>.yaml` | Export settings only. |

No secrets are used. `.env.example` lists optional variables; the factory does not load `.env` automatically.

## Layout

```
config/            factory, storage settings
standards/         global style, dimension and category layers
projects/          per-game layers (STRAITS RUN, SHIN SEKAI)
schemas/           JSON Schema exported from the Pydantic contracts (generated)
src/tbj_asset_factory/
  contracts/       Pydantic contracts (source of truth)
  core/            ids, hashing, style resolution, registry
  pipelines/       category pipelines (vehicle: specification stage)
  storage/         SQLAlchemy tables, Alembic migrations, repository
  cli/             tbj-assets
tests/             unit and integration tests; fixtures under tests/fixtures
docs/              architecture, implementation plan, style guide
```

## Dependencies

| Package | Why |
| --- | --- |
| pydantic | Contracts and validation; generates the JSON Schema files. |
| PyYAML | Human-authored config and standards. |
| SQLAlchemy | Persistence, as the brief specifies, so PostgreSQL stays reachable later. |
| Alembic | Migrations from the first schema, as the brief recommends. |
| pytest (dev) | Tests. |

Pillow, OpenCV, FastAPI and provider SDKs are not added yet; they arrive with the milestones that need them.

## Licence

Not yet decided. Do not publish this repository publicly until one is chosen.

Built by TheBooleanJulian
