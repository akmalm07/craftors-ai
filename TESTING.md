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


## Device cases and AI verification (2026-11-28)

- 78 pytest cases passed, including `tests/test_device_case.py`. It covers every registered device, defective-parameter detection, joint clearance repair, consent for case edits, invalid AI repairs, and the mocked provider path where the model answers with a box.
- Nine Playwright tests passed against a native API and Next.js stack, including the new device-case scenario.
- Live OpenAI runs (gpt-4.1-mini, web search on) through the API, worker and LangGraph pipeline:
  - "Make an iPhone 18 case": 15–19 of 15–19 tests passed, 7–11 of them AI-generated, after 3–4 iterations.
  - "Make it more rugged so it survives a 2 meter drop": 16–17 of 16–17 passed, including the AI's own 2 m drop test.
  - iPhone 17 Pro and iPhone 18 Pro Max cases: all tests passed.
  - "Slim iPhone 17 case in PETG under 25 g": PETG is kept as requested, and the report correctly states that the drop and mass requirements conflict for a rigid material.
- Each live run found defects that were then fixed and covered by regression tests: zero-thickness bridges between adjacent openings, bumpers covering grilles, reduced clearance at opening corners, a reference body that did not follow the case parameters, a consent bypass for case edits, delta-only AI repairs, and contradictory AI test bounds.

## Electronics, environment, tolerance and library (2026-11-30)

- `tests/test_electronics.py` covers:
  - Module layout and port openings, including blocked and rotated ports.
  - IP67 repair, supply-voltage conflicts, vehicle material changes, vibration on unmounted boards and lid stress.
  - The plate formula against a hand calculation.
  - FDM versus SLA tolerance.
- `tests/test_library.py` covers tokenization, BM25 ranking, hashed embeddings, indexing on publish, hybrid search, reuse through `use_library_design`, and private-design isolation.
- The pgvector test runs when `CRAFTORS_TEST_POSTGRES` points to a pgvector database, for example `docker run -p 55432:5432 -e POSTGRES_USER=craftors -e POSTGRES_PASSWORD=local-test -e POSTGRES_DB=craftors pgvector/pgvector:pg17`.
- `tests/test_eval.py` runs the offline evaluation with regression thresholds.
- Playwright adds a fitted electronics enclosure test and a library search-and-reuse test.

## Library, modules and confidence

```
python -m craftors.library_seed modules --jobs 10     # compile and verify all 500 modules -> craftors/module_evidence.json
python -m craftors.library_seed products --jobs 10    # compile and verify all 200 products -> craftors/product_evidence.json
python -m craftors.library_seed publish               # publish verified products as public library projects (also runs in seed)
python -m craftors.library_seed reindex               # rebuild library search documents after keyword changes
python scripts/benchmark_queries.py                   # 100 real queries against a running API and the local planner
pytest tests/test_modules.py tests/test_library.py tests/test_library_api.py tests/test_production.py
npx playwright test -g "Library|Production"
```

Set `CRAFTORS_SEED_LIBRARY=0` to skip library publishing at startup. The first publish compiles 200 products, which takes about 5 minutes.

## Carrier boards (2026-12-23)

- Python: 314 passed, 1 skipped, 2 expected failures, with KiCad 10.0.9 installed. The KiCad tests are skipped without `kicad-cli`.
- KiCad: ERC and DRC report no errors or warnings on the five test products, and reject boards with missing tracks, shorts, a schematic mismatch or loose pins.
- Playwright: all 18 tests have passed, not all in one run, against a native API and Next.js development server. The "Inside view" test now also opens the Circuit board tab, loads both previews and downloads the fabrication files.
- `tests/test_carrier_pcb.py` damages a finished board (missing track, short, swapped net, tight gap, copper off the board, overloaded track) and expects the matching check to fail.
- Run the browser suite with the default plan limits. The Library test expects a guest to reach the project limit.
- Right after a compiler version bump the cache is empty, and three browser tests exceeded their 35 s wait when two groups ran at once. They passed when rerun alone.
- Not verified: a fabricator's review or a built board.

## Undo timeline

- View changes are grouped by interaction, not by elapsed time. An interaction runs from a press, click or key to the next one, so a slow drag or a held key is one undo step, and two quick clicks are two.
- Consecutive arrow, Page, Home and End presses on the same slider are one step. Any other key, click or press, including Ctrl+Z, ends it.
- The "Undo ·" test covers view changes and revisions on one timeline. The "Undo steps ·" test puts pauses inside key runs and drags, and presses Ctrl+Z during a drag and right after one. Neither test depends on rendering speed.
