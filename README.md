# TBJ Game Asset Factory

Standardised 2D and 3D game asset production for TheBooleanJulian's games (STRAITS RUN and SHIN SEKAI).
Assets are specified, validated, versioned and then published into each game's repository.

**Status: Milestone 5 (2D pipeline, export and publishing).** Vehicles (Blender) and sprites (2D) run as orchestrated
jobs with QA and human approval. Approved versions export a project-ready bundle and publish into each game's checkout,
with a dry-run, a project index and a publication record. Research and the image provider are still mock placeholders.
The Godot check is a static GLB inspection (Godot is not installed here). The dashboard is read-only.
See `docs/implementation-plan.md`.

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
uv run tbj-assets geometry build vehicle_testmaker_block      # Blender model, .blend, .glb, checks, six renders
uv run tbj-assets reference generate vehicle_testmaker_block --from-renders   # sheet from those renders
uv run tbj-assets job run vehicle_testmaker_block              # research, geometry, reference, review (stops at awaiting_approval)
uv run tbj-assets job status vehicle_testmaker_block          # latest job, stage by stage
uv run tbj-assets asset approve vehicle_testmaker_block --actor NAME   # or: asset reject ... --actor NAME --reason TEXT
uv run tbj-assets job run sprite_testmaker_badge          # 2D: concept, compose, review (stops at awaiting_approval)
uv run tbj-assets publish vehicle_testmaker_block --dry-run   # check the publish plan; writes nothing
uv run tbj-assets publish vehicle_testmaker_block         # write an approved version into the game checkout
uv run tbj-assets dashboard serve                             # read-only page at http://127.0.0.1:8765/ (loopback only)
uv run tbj-assets reference generate vehicle_honda_freed_gb   # six views + sheet from the mock provider
uv run tbj-assets batch submit path/to/batch.yaml        # register and produce every spec in a manifest
uv run tbj-assets schemas export                         # regenerate schemas/ from the contracts
```

A batch manifest lists spec files relative to the manifest's own folder:

```yaml
batch_id: spring_hatches
project: straits_run
items:
  - spec: specs/hatch_01.json
  - spec: specs/hatch_02.json
```

Each run writes `output/batches/<batch_id>.json` with a status per item (`generated`, `cached`, `review_failed` or
`failed`), the elapsed time, and any error message. Exit code is 0 only if every item is `generated` or `cached`.

Exit code is 0 on success and 1 on any validation or storage error.

`tests/fixtures/vehicles/honda_freed_gb.json` is a starting specification with every researched dimension left null, as the brief requires. Replace the placeholder source before any production run.

## Configuration

| Item | Where | Notes |
| --- | --- | --- |
| Factory and pipeline versions | `config/factory.yaml` | Recorded on every asset version. |
| Database path | `config/storage.yaml`, overridden by `TBJ_FACTORY_DATABASE` | SQLite; `data/` is git-ignored. |
| Repository root | `TBJ_FACTORY_ROOT` or `--root` | Otherwise auto-detected. |
| Global style | `standards/global/style.yaml` | Locked visual identity. |
| Dimension layer (3D) | `standards/3d/dimension.yaml` | Units and axes for 3D. |
| Dimension layer (2D) | `standards/2d/dimension.yaml` | Colour space, PNG, 8-bit, canvas limits for 2D. |
| Category profile | `standards/categories/vehicle.yaml` | Geometry budgets and wheel profile. |
| Project layer | `projects/<slug>.yaml` | Export settings only: formats, destination folder, Godot import root, thumbnail size. |
| Game checkout | `TBJ_DEST_STRAITS_RUN`, `TBJ_DEST_SHIN_SEKAI`, or `publish --destination` | Local path to each game's git checkout. Never stored in the repository. |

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
  pipelines/       category pipelines (vehicle and sprite: specification, job stages, export)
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
| Pillow | Image processing for reference views and sheets (brief §2). |
| pytest (dev) | Tests. |

OpenCV, FastAPI and provider SDKs are not added yet; they arrive with the milestones that need them.

## Screenshots

The asset browser (`dashboard serve`), with demo data only: the approved `vehicle_testmaker_block` job.

![Asset browser](docs/screenshots/dashboard.png)

## Licence

Dual licensed:

- **Open source:** [GNU Affero General Public License v3](LICENSE) (AGPL-3.0-only), free for everyone.
- **Commercial:** a separate licence for organisations that cannot meet AGPL terms. See [COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md).

Built by TheBooleanJulian
