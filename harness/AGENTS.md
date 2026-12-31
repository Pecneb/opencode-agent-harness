# Repository Contract

## Layering (FastAPI + SQLAlchemy + PostGIS)
- `src/app/api/` — thin routers only. Parse request, call service, return Pydantic schema. No DB sessions or SQL here.
- `src/app/services/` — business logic and transaction orchestration.
- `src/app/repositories/` — SQLAlchemy/GeoAlchemy2 queries only.
- `src/app/models/` — ORM models. Every `Geometry` column MUST specify an explicit `srid` (e.g. `4326`).
- `src/app/schemas/` — Pydantic v2 request/response DTOs.
- `migrations/` — Alembic revisions. Never modify an already-applied migration.

## ML / GIS & Infra
- Pin CRS explicitly in GIS pipelines (no implicit CRS assumptions).
- Separate `deploy/compose/` (local) and `deploy/k3s/{dev,prod}/` overlays. Never commit secrets.

## Verification Gate (must pass before review)
- `ruff check . && ruff format --check .`
- `mypy --strict src`
- `pytest -q`
