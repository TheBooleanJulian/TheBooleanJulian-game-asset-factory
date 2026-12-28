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

## Not yet built

- Job queue, DAG executor, state machine, and the `jobs`, `job_stages` and `artifacts` writers (tables exist)
- Providers, reference sheets, Blender, rendering, QA, export, publishing, API, dashboard
