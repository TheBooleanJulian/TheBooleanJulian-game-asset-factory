# Implementation plan

Tracks the milestones in the implementation brief. `[x]` done and tested, `[~]` partly done, `[ ]` not started.

## Milestone 0: Foundation

- [x] Repository, uv project, Python 3.13 pin
- [x] Configuration loading (`config/*.yaml`, `TBJ_FACTORY_ROOT`, `TBJ_FACTORY_DATABASE`)
- [x] Pydantic contracts for the universal asset record, style and vehicle specification
- [x] JSON Schema exported from the contracts (`schemas/`), checked by a test
- [x] Global style with explicit inheritance: global → dimension → category → project
- [x] Conflicting and invalid overrides reported (locked sections, non-overridable sections, duplicate layers)
- [x] Asset identity and immutable asset versions (SQLite, SQLAlchemy, Alembic)
- [x] Append-only triggers on `asset_versions`, `job_events` and `approvals`
- [x] Idempotent registration: identical input does not create a duplicate version
- [x] CLI skeleton: `init`, `styles validate`, `asset validate|register|show|list`, `schemas export`
- [x] Tests run with no external credentials
- [ ] Mock providers: deferred to Milestone 1, where the first stage calls a provider

Acceptance (brief §15): register and retrieve an asset, validate a vehicle specification, load and validate the
style, create an immutable version, run tests without credentials. **All met.** `uv run pytest`: 51 passed.

## Milestone 1: Vehicle reference pipeline

- [ ] Vehicle research input format and research output contract
- [ ] Prompt templates and provider interface, with a mock provider
- [ ] Fixed reference-sheet composition (Pillow)
- [ ] Image processing and naming
- [ ] Batch submission
- [ ] Visual review outputs

Blocked on: choosing a research/image provider (brief §11 requires evaluating cost and API before integrating).
Until then the pipeline runs against fixtures.

## Milestone 2: Procedural Blender vehicle generator

- [ ] Blender background execution wrapper (Blender not installed on the development machine)
- [ ] Body-shell, wheel, window, light and detail modules
- [ ] Material library and camera/render templates
- [ ] `.blend` and `.glb` export
- [ ] Geometry validation
- [ ] Godot GLB import check

## Milestone 3: Orchestration and QA

- [ ] Persistent job queue and DAG executor
- [ ] State machine (the `AssetStatus` values in `contracts/common.py` are the states)
- [ ] Stage checkpoints, input hashing, retry without rerunning successful stages
- [ ] Technical validators and visual QA findings
- [ ] Human approval and batch processing

## Milestone 4: Dashboard

- [ ] Asset browser, job monitoring, preview, approvals, retries, version history (API client only)

## Milestone 5: 2D and multi-game integration

- [ ] First 2D pipeline
- [ ] Godot export integration
- [ ] Publishing to STRAITS RUN and SHIN SEKAI (destinations configured outside the repository)

## Open decisions

| Topic | Options | Current choice |
| --- | --- | --- |
| Licence | Proprietary, AGPL (as thebooleanjulian-world), MIT | None chosen; repository is private |
| Palette, materials, lighting and camera files | Brief §5 references `palette.yaml` and `materials.yaml` | Not created. Their values are not invented; `style.yaml` omits the references |
| Autonomy default for new vehicles | `assisted` or `supervised` | `assisted` (safest) |
| Brief example `autonomy: human_approval` | Not one of the three levels in brief §8.4 | Mapped to `assisted` |
| Asset id rule | Id must equal `vehicle_<manufacturer>_<model>[_<generation>]` | Enforced; change if you prefer free-form ids |
| Style override policy | Which sections lower layers may set | `geometry`, `export` only |
| Dimension layer file | Brief names only geometry files | `standards/<dim>/dimension.yaml` |
| Category profiles location | Brief places budgets under `standards/3d/` | `standards/categories/<category>.yaml` |
| Game destinations | Local paths or environment variables | Not implemented (Milestone 5) |
| CI | GitHub Actions for pytest | Not added in Milestone 0 |
