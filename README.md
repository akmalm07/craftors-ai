# Craftors.ai

The engineering workflow, manufacturer sources, benchmark commands, and current validation coverage are documented in [ENGINEERING_UPGRADE.md](ENGINEERING_UPGRADE.md).

Craftors is an AI-assisted hardware design workspace. Describe a prototype, edit its parametric geometry, place reference electronics, compare revisions, and download CAD or print files.

## Run with Docker Compose

Requires Docker Desktop or Docker Engine with Compose.

```sh
docker compose up --build
```

Open [Craftors](http://localhost:3000). Compose migrates PostgreSQL and builds all five example projects on the first run. Subsequent starts preserve projects and artifacts in Docker volumes. The web service binds to loopback. To use a different local port, set both `CRAFTORS_WEB_PORT` and `CRAFTORS_PUBLIC_ORIGIN` in your environment.

Open **Workspace → Projects** to browse the examples. Use **Make a copy** to edit an example in a private guest project. A new project also creates a guest session when necessary. Register from Settings to attach guest projects to an email and password.

## AI and local commands

Example projects and manual controls work without provider credentials. **Local commands** interpret a small, documented vocabulary and run the same engineering operations as the AI builder. Start with “Build a desktop phone stand” and follow with “Make it 20 mm wider.”

To enable live AI, copy `.env.example` to `.env`, set one provider key and model, and recreate the API and worker services. In the project's conversation panel, choose **AI provider**. Settings lists configured providers. The application keeps credentials on the server. See [AI_ENGINE.md](AI_ENGINE.md).

## Native development

Use Python 3.12 and Node.js 24 or a Next.js-compatible Node.js release. SQLite is the default outside Compose. On PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\alembic upgrade head
.\.venv\Scripts\python -m craftors.seed
$env:CRAFTORS_EMBED_WORKER = "1"
$env:CRAFTORS_PUBLIC_ORIGIN = "http://localhost:3000"
.\.venv\Scripts\python -m uvicorn craftors.api:app --port 8787
```

In a second terminal:

```powershell
npm ci
$env:CRAFTORS_API_ORIGIN = "http://127.0.0.1:8787"
npm run dev -- --port 3000
```

On macOS and Linux, use `python3.12 -m venv .venv`, executables under `.venv/bin`, and export the same variables. Use separate worker and API processes for deployments. The API Swagger UI and OpenAPI schema are served through the frontend at [API docs](http://localhost:3000/api/docs) and [OpenAPI JSON](http://localhost:3000/api/openapi.json).

## Landing video

The looping hero video (`public/media/build-reel.mp4`, `.webm` and poster) is recorded from the scripted build
animation at `/reel` (`components/build-reel.tsx`). Every frame is a pure function of time, so the recording is
deterministic. With the web app, API and seeded examples running, regenerate it after changing the examples or the
animation:

```powershell
$env:FFMPEG = "ffmpeg"   # path to ffmpeg.exe if it is not on PATH
node scripts/record-build-reel.mjs
```

## Deployment

Deploy the web, API, worker, and migration containers as separate processes from the two Dockerfiles. Run migrations and seed before admitting traffic. Route browser requests through the same HTTPS origin as Next.js, set `CRAFTORS_PUBLIC_ORIGIN` to that origin, and set `CRAFTORS_ENV=production` for secure session cookies. Next.js must be built with the intended internal API destination if it differs from Compose. Share the artifact volume between the API and worker and back it up with PostgreSQL. The API, PostgreSQL, and worker should remain internal. See [ARCHITECTURE.md](ARCHITECTURE.md) and [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) for public deployment constraints.

## Documentation

- [Architecture and API](ARCHITECTURE.md)
- [AI engine](AI_ENGINE.md)
- [CAD engine and formats](CAD_ENGINE.md)
- [Hardware engine](HARDWARE_ENGINE.md)
- [Dependency evaluation](OPEN_SOURCE.md)
- [Testing](TESTING.md)
- [Known limitations](KNOWN_LIMITATIONS.md)
- [Development milestones](DEVELOPMENT_PLAN.md)

