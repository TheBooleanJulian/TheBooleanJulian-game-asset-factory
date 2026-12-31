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

- [x] Vehicle research input format and research output contract (`contracts/research.py`)
- [x] Prompt templates (`intelligence/prompts`, versioned) and provider interfaces with retries (`providers/base.py`)
- [x] Mock providers (`providers/mock.py`): placeholder images and no factual claims
- [x] Fixed reference-sheet composition (Pillow): fixed canvas, grid, margins, labels, neutral background
- [x] Image processing and deterministic naming (`processors/image.py`, `output/<asset>/v<N>/reference/`)
- [x] Batch submission (`batch submit`, YAML manifest; one failing item does not stop the batch)
- [x] Visual review outputs: deterministic findings (size, blank view, duplicate view, sheet size) in `review.json`
- [x] Outputs recorded as `artifacts` rows against the asset version, with a manifest
- [ ] Vision-model review: deferred until a vision provider is chosen (advisory only, per brief §9G)

Acceptance: a batch of 10 vehicle specifications produces consistent sheets; required views and file dimensions are
validated; outputs are tied to the asset version; provenance is recorded. **Met** in
`tests/integration/test_batch.py` (10 items, rerun is cached, 3 bad items reported without stopping the rest).

Still blocked on a real provider: brief §11 requires evaluating cost and API before integrating one. Until then every
image is a placeholder.

## Milestone 2: Procedural Blender vehicle generator

- [x] Blender background execution wrapper (`blender/runner.py`, Blender 5.x via `TBJ_BLENDER` or PATH)
- [x] Body-shell, wheel, light and detail modules (`blender/modules/`). Window glass is a cabin material slot, not a separate mesh.
- [x] Material library (`blender/materials/library.json`, neutral placeholders) and camera/render templates (`blender/scripts/render_views.py`)
- [x] `.blend` and `.glb` export (`geometry build`)
- [x] Geometry validation (`validators/geometry.py`): triangle budget, wheel count, mirror symmetry, size against researched dimensions, material coverage
- [ ] Godot GLB import check: not done. Godot is not installed on the development machine.

Acceptance: a vehicle with researched dimensions builds, exports and passes checks; a specification with unknown dimensions is refused, never guessed. Reference views then come from the renders (`reference generate --from-renders`). Tested in `tests/integration/test_geometry.py` (runs when Blender is configured) and `tests/unit/test_geometry_checks.py`.

Limits: the tyres are solid cylinders, so the rims are hidden inside them. The wheel radius and width are modelling proportions in `standards/categories/vehicle.yaml`, not researched facts.

## Milestone 3: Orchestration and QA

- [x] Persistent job queue and DAG executor: jobs and stages are stored in SQLite; `core/dag.py` runs a stage graph in dependency order. Jobs run from the CLI (`job run`), not from a background worker.
- [x] State machine (`core/state.py`): the `AssetStatus` values, with only the listed moves allowed. Assets and jobs move together.
- [x] Stage checkpoints, input hashing, retry without rerunning successful stages: a stage that succeeded with the same job input hash is reused; a failed job resumes from its first unsuccessful stage.
- [x] Technical validators and QA findings: geometry and reference findings are combined into `qa_report.json` (deterministic only). Vision QA is still not built.
- [x] Human approval (`asset approve` / `asset reject`, actor and reason recorded in `approvals`). Batch processing still runs the M1 path; it is not yet routed through jobs.

Acceptance: a vehicle job runs research, geometry, reference and review; a QA failure ends at `revision_required`; a stage
failure ends at `failed` and a rerun reuses the stages that succeeded; approval is refused unless the job is awaiting it.
Tested in `tests/unit/test_state_machine.py`, `tests/integration/test_orchestration.py` and, with Blender,
`tests/integration/test_vehicle_job.py`.

## Milestone 4: Dashboard

- [x] Asset browser, job monitoring, preview and version history: read-only, served by `dashboard serve` on 127.0.0.1 only (`dashboard/`).
- [ ] Approvals and retries in the dashboard: not built. They are changes, so they need an authentication decision first. Use `asset approve`, `asset reject` and `job run` on the command line. 
Acceptance: the page lists assets, shows each job and its stages, previews recorded renders, and lists every version's files. Requests from another host name, and any write method, are refused. Tested in `tests/integration/test_dashboard.py`.

## Milestone 5: 2D and multi-game integration

- [x] First 2D pipeline: sprite specification (`contracts/sprite.py`), 2D style layers (`standards/2d/`,
  `standards/categories/sprite.yaml`), concept → compose → review job (`pipelines/sprite/`), deterministic 2D checks
  (`validators/sprite.py`) and Pillow processing (`processors/sprite.py`). A sprite can be rendered from a recorded
  view of an approved 3D asset (`derived_from`).
- [x] Generic job runner (`core/jobs.py`): each category supplies a job plan. `job run` dispatches on the category, so
  the vehicle and sprite pipelines share one runner.
- [x] Godot export integration: per-category export rules (`pipelines/*/export.py`, `core/exporting.py`), GLB inspection
  without Godot (`integrations/godot/glb.py`) and `res://` paths in each manifest.
- [x] Project export profiles (`projects/*.yaml`, `core/project_profiles.py`): formats, destination folder, Godot import
  root and thumbnail size. A project layer may set `export` only (`project_export_only`).
- [x] Publishing to STRAITS RUN and SHIN SEKAI (`core/publishing.py`, `tbj-assets publish`): approved versions only,
  dry-run, one immutable version folder, atomic `index.json`, refusal to overwrite unrelated files, append-only
  `publications` table recording the destination's git HEAD. Checkout paths come from `TBJ_DEST_<PROJECT>` or
  `--destination`, never from the repository.
- [ ] Real Godot import check: not done. Godot is not installed; the export runs a static GLB check only.
- [ ] Real 2D image provider: mock only. The brief §11 evaluation is still pending.

Acceptance (brief §15): both games publish approved assets into their own checkouts independently; project layers cannot
change the global style (`project_export_only`); a new category was added in a test by registering one binding, with no
change to orchestration (`tests/integration/test_category_extension.py`). Met, within the limits above. Tested in
`tests/unit/test_sprite_*.py`, `tests/unit/test_godot_glb.py`, `tests/integration/test_sprite_pipeline.py` and
`tests/integration/test_publishing.py`. With Blender configured, `uv run pytest` passes 190 tests.

Publishing was demonstrated only into temporary git checkouts. Publishing into the real game repositories has not been
done and needs explicit approval.

## Open decisions

| Topic | Options | Current choice |
| --- | --- | --- |
| Licence | Proprietary, AGPL (as thebooleanjulian-world), MIT | AGPL-3.0-only plus a commercial licence (`LICENSE`, `COMMERCIAL-LICENSE.md`) |
| Palette, materials, lighting and camera files | Brief §5 references `palette.yaml` and `materials.yaml` | Not created. Their values are not invented; `style.yaml` omits the references |
| Autonomy default for new vehicles | `assisted` or `supervised` | `assisted` (safest) |
| Brief example `autonomy: human_approval` | Not one of the three levels in brief §8.4 | Mapped to `assisted` |
| Asset id rule | Id must equal `vehicle_<manufacturer>_<model>[_<generation>]` | Enforced; change if you prefer free-form ids |
| Style override policy | Which sections lower layers may set | Category layers: `geometry`, `reference`, `image`, `export`. Project layers: `export` only |
| Dimension layer file | Brief names only geometry files | `standards/<dim>/dimension.yaml` |
| Category profiles location | Brief places budgets under `standards/3d/` | `standards/categories/<category>.yaml` |
| Game destinations | Local paths or environment variables | Environment variables `TBJ_DEST_<PROJECT>`, or `--destination`; no path is stored in the repository |
| Godot import check | Install Godot headless to import GLBs, or keep the static check | Static check only; Godot is not installed |
| Publish into the real game repositories | Run now, or wait for explicit approval | Not done; needs approval |
| CI | GitHub Actions for pytest | Not added in Milestone 0 |
