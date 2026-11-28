# Autonomous engineering workflow

The upgrade keeps the existing project, CAD, hardware, and revision APIs. Provider mode now plans, retrieves evidence, and proposes tool operations in separate calls. Local commands and manual operations continue to use the same publishing path.

```mermaid
flowchart LR
    U[Workspace] --> API[FastAPI job and requirements API]
    API --> DB[(PostgreSQL job checkpoints, requirements and revisions)]
    DB --> W[Engineering worker]
    W --> M[Project memory and ranked retrieval]
    M --> KB[Reviewed knowledge and manufacturer profiles]
    M --> AI[Provider planning and structured operations]
    AI --> W
    W --> CAD[Timed CadQuery and OCCT compiler]
    W --> FW[Trusted Pico SDK and logger templates]
    CAD --> V[Final deterministic validation]
    FW --> V
    V --> DB
    V --> Z[Authorized prototype package]
    DB --> U
```

## Execution and memory

Provider mode serializes recent messages, every active confirmed requirement, relevant prior messages, tool results and revisions, and the complete previous report as project context. The first tool returns an engineering plan and targeted search queries. The second tool returns operations and the desired engineering configuration. The worker applies the operations to an in-memory candidate, checks tool argument and file integrity, builds applicable artifacts, and runs the full validation pass once. A tool-integrity failure can cause one bounded correction before final validation. The last valid revision stays available. A confirmed measurable requirement conflict blocks publication and leaves its draft report on the task.

The Requirements panel provides explicit confirmation and superseding. A confirmed entry retains its ID, source message when available, creation time, and linked revision. The AI may add proposed requirements and assumptions but cannot supersede a confirmed requirement. Requirements remain project-scoped across conversations and service restarts. Revisions carry the evaluated snapshot. Legacy revisions remain readable and acquire the new report and package when a new engineering job publishes them.

The worker saves planning, generation, and tool checkpoints in the job payload. Failed or cancelled jobs can resume from the recorded plan and decision while their base revision remains current. A resumed job rebuilds artifacts from the saved operations. Restart recovery marks stale jobs after eight minutes so they can be resumed explicitly. Artifact publication still uses the existing job and head transaction.

## Assembly editing and motion

The Builder uses one project assembly for CAD and catalog hardware. Manual mode exposes part placement, color, dimensions and solid features. In AI mode, attach a selected part to send its exact component ID and saved definition with the prompt. AI edits affecting an existing component, wiring, an existing study or engineering configuration pause before compilation. The proposal is bound to the saved revision and exact candidate. Approval resumes the job. Declining leaves the previous revision available.

**Verify** reruns the deterministic engineering checks against the saved revision's compiled evidence and the active requirements. It leaves revision history intact. Design colors are independent from materials and are stored in the revision and its part and assembly GLB exports. STL remains geometry-only.

The **Motion** panel saves component studies in the product specification. Keyframe playback interpolates XYZ translation and Euler angles in the assembly's millimeter and Z-up coordinates. Gravity drop models a single rigid part moving vertically under 9.81 m/s² over a ground plane and fixed component bounding boxes. It estimates the first contact and uses configurable restitution for bounce. The bounding boxes can overestimate contact, especially on hollow or rotated parts. The study cannot predict stress, damage, deformation, friction, or multi-body motion. Playback leaves the part's saved placement and engineering report unchanged.

For an empty project, the AI can create original geometry from bounded primitives, sketches, and solid operations. It receives the empty custom graph directly. Named starter designs remain available on request, and local commands still provide the preset workflows. Existing custom solids can be revised through feature operations subject to the same approval check.

During compilation, the protected job stream announces preview meshes as the CAD subprocess finishes features and parts. The viewport plays the available frames in order and animates newly arrived geometry. Planning time precedes the first mesh. Each compile can publish up to 12 intermediate feature meshes plus its changed parts, with a triangle limit per mesh. Preview files expire and the saved revision advances only after final compilation and engineering checks. Existing part edits need approval before preview compilation begins.

## Knowledge and manufacturing

Source extracts and reviewed capability rules ship as versioned JSON. The operator can supply local JSON overrides under `CRAFTORS_DATA/engineering-knowledge`. Retrieved content is treated as data and cannot dispatch tool operations. PostgreSQL full-text search helps pick older messages. Reranking combines lexical relevance, engineering concepts, and a small offline latent semantic embedding derived from the reviewed corpus. SQLite uses the same local scoring without PostgreSQL full-text search. This release does not install pgvector. Search over old messages, revisions, and tool results uses bounded candidate pools. Confirmed requirements bypass ranking and search limits.

Ingest operator-provided Markdown, plain text, or HTML with the following command. PDF extraction requires the optional `pdftotext` executable. Source extracts are unverified until reviewed. The HTML and PDF extractors preserve table cell boundaries or layout where the source extractor exposes them. Scanned PDFs need OCR before ingestion.

```powershell
.\.venv\Scripts\python -m craftors.knowledge 'C:\docs\datasheet.html' --source 'https://manufacturer.example/datasheet' --title 'Component datasheet' --version '1'
```

Registry entries carry a stable rule ID, material and service tier, operator, threshold, unit, applicability conditions, classification, source section, retrieval date, profile version, and review status. Build dimensions use orthogonal orientations. Nominal template wall sizes are separate from measured feature size and material-specific CAD checks. Conditional PCB baselines can check proposed inputs and label routed copper unmeasured. More manufacturing processes are listed than have complete validators. Profile status remains unknown until its relevant measurements and service applicability can be established.

- JLC3DP rows cover selected materials for FDM, SLA, SLS, MJF, and SLM. Checked rules include process-specific build sizes and selected design guidance. [JLC3DP design guideline](https://jlc3dp.com/help/article/3d-printing-design-guideline)
- Protolabs MJF uses the US metric baseline of 281 × 378 × 378 mm. SLS has a separate baseline, and CNC is a review profile. Regional and large-format capabilities are distinct. [US basic design guidelines](https://www.protolabs.com/help-center/basic-design-guidelines/) · [Nylon wall and feature guidance](https://www.protolabs.com/resources/design-tips/how-to-design-for-nylon-3d-printing/)
- Xometry FDM has a published maximum machine envelope and size-conditioned wall guidance. Service applicability remains subject to review. [Xometry manufacturing standards](https://www.xometry.com/manufacturing-standards/) · [Xometry FDM service](https://www.xometry.com/capabilities/3d-printing-service/fused-deposition-modeling/)
- JLCPCB rigid PCB profiles keep two-layer copper weights separate for trace width and spacing. Flex and assembly have separate review entries. [Rigid capabilities](https://jlcpcb.com/capabilities/pcb-capabilities/) · [Flex capabilities](https://jlcpcb.com/capabilities/flex-pcb-capabilities) · [Assembly capabilities](https://jlcpcb.com/capabilities/pcb-assembly-capabilities)
- PCBWay fabrication and assembly are separately indexed review profiles. Programming and functional-test knowledge is available for handoff. [PCB fabrication](https://www.pcbway.com/capabilities.html) · [Assembly](https://www.pcbway.com/assembly-capabilities.html) · [PCBWay testing](https://www.pcbway.com/pcb-assembly/pcb-assembly-testing.html) · [JLCPCB programming](https://jlcpcb.com/help/article/pcba-programming-service) · [JLCPCB functional test](https://jlcpcb.com/help/article/functional-test-service)

## Verification scope

- Mechanical checks cover solid compilation, printable mesh topology, and OCCT solid intersection volume for supported pairs. Bounding boxes select candidate pairs and provide envelope warnings. Fastener engagement, moving joints, fit under tolerance, and tool access require review. Mesh-only pairs and intended interference such as a press fit need additional evidence.
- Hardware checks cover catalog availability, nominal voltage incompatibility, repeated pins, programming interface declarations, and conditional arithmetic on provided current and capacity estimates. Supply and battery estimates require measured device data. Most catalog parts remain generic envelopes and are marked accordingly.
- Firmware has one working build target. The original Pico reads its on-chip die sensor and reports USB CDC JSON Lines. The logger records the same contract into CSV. The Docker environment builds trusted template source with Pico SDK 2.2.0 and Arm GCC and exports ELF, BIN, and HEX. Build subprocesses receive a limited environment. Arbitrary LLM or user code is outside the build path. No device flashing or hardware runtime verification was performed. [Pico datasheet](https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf) · [Pico SDK documentation](https://www.raspberrypi.com/documentation/microcontrollers/c_sdk.html)
- Routed PCB generation, native KiCad ERC and DRC, Gerber and placement export, SPICE, autonomous PCB assembly, Android apps, Wi-Fi and Bluetooth firmware, motor control, acoustic simulation, arbitrary embedded targets, and electrical or physical certification remain unsupported. The panel reports missing evidence instead of showing a passing status. [KiCad CLI 10 reference](https://docs.kicad.org/10.0/en/cli/cli.html) · [PlatformIO platform documentation](https://docs.platformio.org/en/stable/platforms/) · [ESP-IDF partition documentation](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-guides/partition-tables.html)
- Supplier quoting, ordering, physical device actions, deployment of generated software, and procurement stay outside this workflow.

## Reproduce

Run commands from the repository root. The Compose deployment reads the existing configured provider and local port. The benchmark uses real provider requests and records results incrementally. Set `CRAFTORS_BENCH_URL` or `--url` when your Compose port differs.

```powershell
docker compose build migrate web
docker compose up -d --wait
.\.venv\Scripts\python -m pytest -q --tb=short
npm run typecheck
$env:CRAFTORS_E2E_URL = 'http://localhost:3010'
npm run test:e2e
.\.venv\Scripts\python benchmarks/run.py --output output/engineering-live
.\.venv\Scripts\python benchmarks/run.py --only 01 03 07 pico --repeats 2 --output output/engineering-repeat-new
.\.venv\Scripts\python benchmarks/run.py --only pico --repeats 3 --output output/engineering-pico-new
.\.venv\Scripts\python benchmarks/memory.py --restart
.\.venv\Scripts\python benchmarks/run.py --summarize output/engineering-final/results.json
```

Raw benchmark reports and downloaded ZIPs go under the output directory. The JSON includes the prompt, report status, observed usage, stage counts, and artifact and build evidence. Token costs remain unavailable unless the operator supplies verified prices. A generated CAD draft and a satisfied functional requirement are distinct metrics.

## Files

| Area | Added | Updated |
| --- | --- | --- |
| Orchestration and persistence | `craftors/agent.py`, `craftors/memory.py`, `craftors/engineering_types.py`, migration `20261128_0002_project_requirements.py` | `craftors/runner.py`, `craftors/providers.py`, `craftors/schema.py`, `craftors/db.py`, `craftors/api.py` |
| Knowledge and validation | `craftors/knowledge.py`, `craftors/knowledge_data/documents.json`, `craftors/knowledge_data/profiles.json`, `craftors/validation.py` | `craftors/catalog.py`, `craftors/geometry.py` |
| Builds and handoff | `craftors/firmware.py`, `craftors/prototype.py` | `Dockerfile.backend` |
| Workspace | `components/engineering-validation.tsx` | `app/projects/[id]/page.tsx`, `app/globals.css`, `lib/api.ts`, `components/scene.tsx` |
| Verification and documentation | `tests/test_manufacturing.py`, `benchmarks/prompts.json`, `benchmarks/run.py`, `benchmarks/memory.py`, `ENGINEERING_UPGRADE.md`, `ENGINEERING_RESULTS.md` | `tests/test_api.py`, `e2e/workspace.spec.ts`, `README.md`, `AI_ENGINE.md` |

