# Known limitations

- The editable CAD vocabulary is bounded, with a subset of operations exposed in direct controls. Templates are the quickest path for the five included design families. The sketch system handles simple closed polygons and supports selected model operations without persistent topological face references.
- Clearance warnings use bounding envelopes. They can report false positives and do not model harness routing, mechanical loads, assembly motion, or fastener thread strength. Catalog dimensions require comparison with your physical parts.
- The hardware wiring validator checks nominal values and endpoint use. Detailed ERC, PCB design rules, official part library search, Gerber generation, and routing are outside this release.
- Printability is geometric. The app reports topology, size, overhang area, and estimates and exports an oriented mesh. Slicing, toolpaths, G-code, exact print-time estimates, and arbitrary-solid wall thickness analysis are unavailable. The enclosure and organizer templates expose specified wall dimensions.
- The browser supports placement gizmos, a fixed clipping plane, and point-to-point measurements on tessellated geometry. Camera views and visual sectioning are for inspection. The print plate previews model placement from bounding geometry, while the download uses the exact minimum of the oriented mesh.
- Curved STEP imports have bounded upload and output sizes. Individual native parsers may reject advanced CAD constructs. DXF exports one detected upward planar face. Mesh-only work cannot export as a STEP assembly.
- Provider requests stream structured arguments to the backend and progress events to the workspace. Chat prose appears when a response finishes. Tag-level model preferences, per-user credentials, and externally verified model pricing feeds are unavailable. Live OpenAI generation and revision have been verified. The other vendor adapters were contract-tested with deterministic events.
- The filesystem store is shared by the API and worker. S3-compatible object storage, artifact garbage collection, distributed rate limiting, MFA, and email verification or recovery remain deployment work. Deleted projects immediately lose artifact access through the API. Disk reclamation requires offline administration.
- Compose separates the application and worker and constrains containers. CAD subprocesses do not inherit provider credentials. A hardened, network-denied CAD sandbox and tenant resource quotas are needed before enabling public uploads.
- Device-case physics is first-order. The drop test uses a lumped corner energy estimate, and installation strain uses a cantilever formula. A passing computed report means the CAD meets these checks. It does not replace physical drop, fit, button and installation tests, which the report lists as required before production. Only devices in the reviewed registry are supported. Apple has not published a base iPhone 18, so requests for it use the iPhone 18 Pro envelope and say so.
- No fabrication certification, sourcing, marketplace, payment, or fulfillment features are included.

## Electronics, environment and library (2026-11-30)

- **Electronics data:** module outlines, ports and electrical data are nominal. Wiring is not inferred, so the power check uses the strongest source and the supply-voltage check uses each module's category.
- **Environmental tests:** these are first-order screening models (see CAD_ENGINE.md). Passing them does not replace FEA, certified IP testing, thermal-chamber cycling or shaker qualification.
- **Sensors in sealed boxes:** a BME280 in a sealed IP67 enclosure cannot measure ambient air. The tests do not flag this yet.
- **Library BM25 scale:** BM25 runs in Python over at most 5,000 accessible documents. Larger libraries need database-side scoring.
- **Hashed embeddings:** they are lexical, not semantic. Configure an OpenAI key for semantic retrieval.

## Open-source reference designs (2026-12-02)

- **Imported as published:** reference designs in `craftors/reference_designs/` are the publisher's files, checksum-pinned and imported unchanged. They are meshes, so parametric edits (dimensions, features) do not apply to them, and they are marked "not verified" until our tests run against them.
- **Coverage:** the library holds one reference earbud (the OpenEarable v1.3 enclosure, MIT). No openly licensed earbud charging case was found that can be downloaded without an account. The MIT-licensed Open-Earbuds case is on Onshape and needs a signed-in STEP export.
- **Mesh quality:** two OpenEarable STLs are not closed as published, so volume, mass and cost estimates are missing for those parts.

## Chat safety and reliability (2026-12-05)

- **Prohibited requests:** firearms, firearm parts and conversion devices, and explosives are refused by a deterministic check before any AI call (`craftors/policy.py`), with the same rule in the AI prompts. It is keyword-based: review it before launch and extend it with any categories your terms of service exclude.
- **Provider latency:** an AI design job typically takes 20-90 s. Rare degenerate provider streams are capped at 6,000 output tokens and retried once.
- **Imported reference meshes:** reusing one keeps the publisher's geometry; meshes that are not closed are reported as needing revision.

## Module library, product library and release confidence (2026-12-10)

- **"Verified" means computed, not physically tested.** Each of the 500 modules and 200 library products is compiled by the production CAD compiler and accepted only when every printable mesh is closed and manifold, no solids intersect, it fits a 220 × 220 × 250 mm bed, and its design-rule, snap-fit and beam checks pass. The evidence is in `craftors/module_evidence.json` and `craftors/product_evidence.json`. None has been printed and load-tested; each lists the physical tests it still needs.
- **Snap-fit and beam checks are first-order.** Snap arms use the Bayer cantilever formula (ε = 1.5·t·y/L² for a constant section) against 80 % of the bulk allowable strain divided by the safety factor. Hooks, brackets and clips use Euler-Bernoulli bending (σ = 6FL/(wt²), δ = 4FL³/(Ewt³)) with an L/20 deflection limit unless stated. Layer orientation, creep, fatigue, stress concentrations at roots, and impact are not modeled.
- **Module placement uses quarter turns.** Modules sit on one of six faces (rotations of 0, 90 and 180 degrees about X or Y). The Manual picker aims at the centre of the chosen face of the host's bounding box. On non-box hosts, such as an L bracket, that point can be empty air. The compiler then refuses the cut with "Cut does not intersect the part", and the user picks another face or offset.
- **Release confidence measures evidence coverage, not certainty.** The score weights geometry (15), computed checks (20), documents (15), sourcing (10), physical tests (30) and approval with NDAs (10). Any failure in geometry, computed checks, documents or physical results makes the release "Not ready". Without recorded physical results and an engineer's approval, the level is capped at "Moderate", whatever the score.
- **Retrieval benchmark.** `scripts/benchmark_queries.py` runs 100 everyday queries (60 product, 40 module) against library search, module search and the local planner. The first run scored 93/100. Family synonyms were then added for the seven misses, and two queries now accept a second correct family. The current result is 100/100, with 98 top-1. The query set therefore partly shaped the vocabulary, so new phrasing can still miss.
- **Quadcopter showcase is a concept.** It is labeled "Concept, not flight-tested". Thrust, vibration, motor heat and crash loads are not verified. The propellers are bought parts.

## Openings, assembly checks and requested functions (2026-12-10)

- **Only some cavities are named.** Named openings exist only on the divided tray template and on unrotated custom box shells. Other lids are still placed from coordinates the AI chooses. The floating-part check catches a lid in mid-air, but not one that rests on one wall and hangs past the host.
- **Requested functions are matched by keywords.** The check covers counting, display, sensing, lights, motion and text labels, and reports any of them that have no supporting parts or firmware in the design. It does not prove that a placed part performs the function. Coin counting always reports at least partial, because no counting firmware exists.
- **Text labels cannot be modeled.** There is no raised or engraved text feature yet.
