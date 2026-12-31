# Architecture (as implemented)

This describes what exists now. The target design is in the implementation brief.

## Boundaries

```
cli/  ──►  core/registry  ──►  pipelines/<category>/specification
              │                       │
              ▼                       ▼
         core/styles  ──►  core/style_resolver (pure)      contracts/ (Pydantic, source of truth)
              │
              ▼
         storage/repository  ──►  storage/tables (SQLAlchemy)  ──►  SQLite (Alembic-managed)
```

- **contracts/** holds every Pydantic model. Nothing else defines a schema. `schemas/` is generated from it.
- **core/style_resolver.py** merges layers and has no I/O, so precedence and rejection rules are tested directly.
- **core/styles.py** reads `standards/` and `projects/` and calls the resolver.
- **core/registry.py** is the only place that knows about categories. A category is one `CategoryBinding`
  (spec model, specification check, asset-record builder, style check, description). Orchestration code does not
  change when a category is added.
- **pipelines/vehicle/specification.py** is the vehicle pipeline's first stage. Later stages are added beside it.
- **storage/repository.py** is the only code that writes asset rows. It never updates or deletes `asset_versions`.
- **cli/main.py** parses arguments and prints. It contains no business rules.

## Style precedence

`global` → `dimension` (`standards/3d/dimension.yaml`) → `category` (`standards/categories/vehicle.yaml`)
→ `project` (`projects/<slug>.yaml`).

- Global sections are locked. A lower layer that names one gets a `locked_section` issue.
- A lower layer may only name sections in `override_policy.overridable_sections`. Anything else gets `not_overridable`.
- Two layers of the same kind get `duplicate_layer`.
- Where a later layer replaces a value, the change is recorded as an override with its layer and path.
- The effective style hash is stored on every asset version, so a version can be traced to the exact style it used.

## Versioning and idempotency

- An asset id is stable. Its name, category, subcategory, project and pipeline cannot change after creation.
- A version is an immutable row: the specification JSON, its hash, the global style version and hash, the resolved
  style hash and the pipeline version.
- Registering identical inputs returns the existing version. Changing any input creates the next version number.
- A style version is registered once with its content hash. Reusing a version number with different content is
  refused, so an approved output can never be silently re-based on different rules.

## Storage

- SQLite through SQLAlchemy. Schema comes only from Alembic migrations; `storage/migrations/versions/0001_initial.py`.
- A test checks that migrations and the ORM tables produce identical schemas.
- Foreign keys are enabled on every connection.
- `asset_versions`, `job_events` and `approvals` have triggers that reject updates and deletes.
- Timestamps are naive UTC.
- Only environment variable names are stored for providers, never values (the table exists; nothing writes to it yet).

## Milestone 1 additions

- **providers/**: `base.py` holds the interfaces (`ResearchProvider`, `ImageProvider`), `ProviderError` with a
  `retryable` flag, and `call_with_retries` (bounded attempts, backoff). `mock.py` is the only adapter.
  `registry.py` reads `config/providers.yaml`. Pipelines never import an SDK.
- **intelligence/prompts/**: versioned prompt template (`PROMPT_VERSION`). The version is part of every output's
  input hash.
- **processors/image.py** (Pillow): fit a view into a box, compose the sheet, fingerprint pixels.
- **validators/image.py**: deterministic checks that return `ReviewFinding`s. They never decide publication.
- **pipelines/vehicle/research.py** and **reference.py**: research call, then six views, sheet, review, manifest.
- **core/production.py** and **core/batch.py**: one submission end to end; a batch that records each item's status.

Outputs for one version live in `output/<asset_id>/v<N>/`:

```
research.json   reference/<view>.png x6   reference/reference_sheet.png   review.json   manifest.json
```

`manifest.json` holds the input hash and the file list with SHA-256 digests. A rerun with the same inputs returns the
existing files (`cached`). A rerun whose inputs differ is refused, because outputs for a version never change.
Every file is also recorded in the `artifacts` table against the asset version.

Batch reports go to `output/batches/<batch_id>.json`. They are not stored in the database yet; a `batches` table
arrives with the job system in Milestone 3.

## Milestone 2 additions

- **blender/runner.py**: finds Blender (`TBJ_BLENDER`, then PATH) and runs a script in factory-startup mode with a
  JSON parameter file and a timeout. Failures come back as `BlenderError` with the end of the log.
- **blender/scripts/**: `build_vehicle.py` assembles the model and exports `.blend` and `.glb`; `render_views.py`
  renders the six views with Cycles on the CPU. Both import geometry from **blender/modules/** (body, wheels, details).
- **pipelines/vehicle/geometry.py**: refuses unresearched dimensions, builds and renders, then runs the checks in
  **validators/geometry.py**. Outputs go under `output/<asset>/v<N>/geometry/` with `geometry_report.json`.
- **providers/render.py**: `RenderedViewProvider` serves the renders through the existing `ImageProvider` interface,
  so the reference stage is unchanged.

The geometry cache key covers the Blender scripts, modules and material library, so changing any of them gives
new outputs for a new version, never a silent reuse.

Outputs for a version are immutable: rerunning with the same inputs returns `cached`; different inputs for the same
version are refused. The `artifacts` table rejects a changed hash for an existing path.

## Milestone 3 additions

- **core/state.py**: the allowed moves between `AssetStatus` values. Every change to a job or asset goes through it.
- **core/dag.py**: a stage graph (dependency order, cycle and unknown-name checks). `execute_stages` records each
  attempt, reuses stages that already succeeded with the same input hash, and stops at the first failure.
- **storage/jobs.py**: the only writer of `jobs`, `job_stages`, `job_events` and `approvals`. Events and approvals are
  append-only. A job is identified by its version and input hash, so the same inputs resume the same job.
- **core/vehicle_jobs.py**: research → geometry → reference → review. Review writes `qa_report.json`. The job ends at
  `awaiting_approval` (QA passed) or `revision_required` (QA errors). Stage outputs stay on disk, so a reused stage
  is read from its files, not rerun.

Jobs run synchronously from the CLI. There is no background worker yet, and batch runs still use the M1 path.

## Milestone 4 additions

- **dashboard/server.py**: `ThreadingHTTPServer` from the standard library (no new dependency), bound to 127.0.0.1
  only. GET only: every other method gets 405. A request is refused unless its Host header is a loopback name on
  this port. Files are served only when the database records them as an artifact.
- **dashboard/api.py**: read-only JSON from the repository and job store.
- **dashboard/static/**: one HTML page and one script. Dark theme by default, light via `prefers-color-scheme`,
  colours and type from `thebooleanjulian-branding` tokens. Content is inserted as text, never as HTML.

Approvals and retries are not on the web. A route that changes state needs an authentication decision first.

## Milestone 5 additions

- **pipelines/sprite/**: the sprite specification (`SpriteSpec`, checked against the resolved profile and image
  settings), the concept → compose → review job and the sprite export rule. Composition uses Pillow only. `derived_from`
  renders a sprite from a recorded view of an approved 3D asset, so icons match the model.
- **core/jobs.py**: the generic job runner. A category binding supplies `plan_job` (input hash, stage graph, finish).
  `job run` and `publish` dispatch through `BINDINGS`, so orchestration does not name a category.
- **core/exporting.py**: `ExportInput` reads recorded artifacts only after checking their SHA-256. A binding's
  `collect_export` returns the game-facing files. Two rules exist: `pipelines/vehicle/export.py` and
  `pipelines/sprite/export.py`.
- **core/project_profiles.py**: the `export` section of a project layer (formats, destination folder, Godot import
  root, thumbnail size). Paths are relative; the checkout location is never in the repository.
- **core/publishing.py**: builds the bundle (game files, `specification.json`, `qa_report.json`, and
  `export_manifest.json` with checksums and `res://` paths), validates the destination, writes the version folder once,
  updates `index.json` atomically and records the publication. Dry-run stops before any write.
- **integrations/godot/glb.py**: static GLB inspection (header, JSON chunk, counts, bounds). It does not run Godot.
- **storage/publications.py** and migration `0002_publications`: append-only publication records, with the destination
  checkout's git HEAD when available.

Publishing is refused unless the asset is `approved`, its job is `approved` and its QA report is `pass`.

## Not yet built

- Background workers; batch runs through the job system
- Vision review and a real Godot import check (the GLB is inspected statically)

- Background workers; batch runs through the job system
- Dashboard approvals and retries (command line only)
- Real providers (only mock adapters exist)
