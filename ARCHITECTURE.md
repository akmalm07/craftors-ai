# Architecture

The Next.js App Router supplies the landing page, dashboard, builder, hardware and print modes, and settings. Browser requests stay on the same origin. Next rewrites `/api/*` to FastAPI. The close-to-geometry state stays in React for a single workspace, while the API stores project state.

## Server boundaries

| Module | Responsibility |
| --- | --- |
| `api.py`, `db.py` | Cookie sessions, project authorization, projects, immutable revisions, uploads, downloads, and job admission |
| `schema.py`, `designs.py` | Versioned IR, validated operations, reference design families, and local commands |
| `providers.py` | Streaming vendor adapters, tool call collection, and usage |
| `runner.py` | Durable database queue, progress, cancellation, bounded provider retries and repair, and publication |
| `geometry.py` | CAD compilation, mesh checks, geometry exports, and print preparation in a subprocess |
| `catalog.py` | Generic hardware metadata, wiring checks, and bill of materials |

PostgreSQL is the Compose database. SQLite is available for native single-instance development. Alembic creates the schema before the API starts. A queued job records the starting revision. The worker claims it atomically, validates and compiles the candidate into a private artifact directory, then checks project head and cancellation before publishing. Failed and cancelled work leaves the head unchanged. A restore moves the project head to an existing revision. A subsequent edit branches from that revision.

A file-backed artifact store uses a shared volume. Project-scoped content keys include geometry inputs and compiler version. A placement-only change can reuse the local component mesh while regenerating the assembly. The API checks project membership and revision manifests before streaming files. A single database queue is sufficient for the bounded worker and avoids a separate broker.

The CAD process receives a narrow environment, validated JSON, and server-assigned file paths. Compose runs services as a non-root user and applies container memory and process limits. CAD has a wall-clock deadline and Linux CPU and output-size limits. Uploaded native CAD is still a parser trust boundary. Keep public uploads behind additional infrastructure isolation and admission controls.

## API map

| Endpoint | Purpose |
| --- | --- |
| `GET /api/auth/session`, `POST /api/auth/{guest,register,login,logout}` | Read or manage current session |
| `PATCH /api/settings` | Save provider, model, measurement display, and appearance |
| `GET/POST /api/projects`, `GET/PATCH/DELETE /api/projects/{project}` | List, create, read, rename, or delete |
| `POST /api/projects/{project}/duplicate` | Branch the current design into a private project |
| `POST /api/projects/{project}/jobs` | Run a prompt or typed engineering operations |
| `GET /api/jobs/{job}/events`, `POST /api/jobs/{job}/cancel` | Stream progress or cancel |
| `POST /api/projects/{project}/import?filename=…` | Upload an 8 MiB-or-smaller STEP, STL, or standalone OBJ |
| `GET /api/projects/{project}/revisions/{revision}`, `POST …/restore`, `GET …/compare` | Read, restore, and compare revisions |
| `GET …/revisions/{revision}/assets/{component}/{format}` | Fetch actual design artifacts |
| `GET …/revisions/{revision}/documentation/{csv,json}` | Export BOM or design data |
| `POST …/revisions/{revision}/print/{component}` | Analyze orientation and optionally download oriented STL or 3MF |
| `GET /api/catalog` | Read hardware reference metadata |

See the running instance's Swagger documentation for the full request and response contracts.

