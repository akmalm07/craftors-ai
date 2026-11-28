# Testing Craftors

Start the complete application and seed its examples before running the browser suite. For a Compose stack on the default port:

```sh
npm ci
npx playwright install chromium
npm run test:e2e
npm run typecheck
```

Set `CRAFTORS_E2E_URL` when testing an alternate address. Browser traces, screenshots, and failure context go to `output/playwright/`.

Run the backend suite from the repository root with the Python environment activated:

```sh
python -m pytest -q
```

Pytest creates a temporary SQLite database, applies the migration, and exercises real worker subprocesses and CAD files. Provider test events and the streaming HTTP transport fixture are deterministic. The fixture sends tool-call deltas through the real provider adapter, commits a real CAD revision, verifies the GLB header, and checks token and cost accounting.

| Acceptance scenario | Browser check |
| --- | --- |
| A | Generate a phone stand with Local commands, edit width, download STL, and inspect its vertex extents |
| B | Generate a Pi-style enclosure, inspect the exploded assembly, and verify a lid STEP download contains a B-rep |
| C | Add a battery and sensor, move the battery outside the enclosure, and verify the clearance warning and BOM CSV |
| D | Submit a width outside the supported range, see an actionable validation error, and retain the previous revision |
| E | Open the build plate, rotate the stand, check the print result, download an oriented STL, and verify its minimum Z |
| F | Compare two revisions, restore the earlier revision, and verify its dimension in the workspace |

The browser suite also renders the live CAD hero at desktop and phone sizes, toggles assembly state, checks keyboard camera navigation, opens an example, and exercises account creation, preference persistence, and sign-in. The backend suite checks cancellation, auth isolation, uploads, mesh topology, STEP validity, GLB headers, and 3MF package contents.

## Verified results

- 17 pytest cases passed.
- Five Playwright tests passed against the Docker Compose stack with PostgreSQL, covering all six listed scenarios in Local commands mode.
- The production Next.js build and TypeScript check passed. The production npm audit reported zero vulnerabilities.
- Desktop and mobile captures were reviewed. The independent visual review led to changes in CAD framing, axis labels, example loading, keyboard camera controls, and print layout. A separate browser check verified distinct routes for the two example wiring links.
- A 1.1-second assembly animation sample at 1440 × 900 in Chromium with SwiftShader averaged 45 animation callbacks per second, with a 33 ms p95 callback interval. The viewport uses demand rendering, a capped device pixel ratio, and reduces resolution while the camera moves. This sample measures software-rendered browser cadence.

Live OpenAI verification ran through the browser in AI provider mode. GPT-4.1 mini generated an 85 mm phone stand, then revised it to 105 mm through a follow-up prompt. The downloaded STL contained 716 triangles and measured 105 mm wide. The malformed-plan retry is covered by the deterministic HTTP fixture.

