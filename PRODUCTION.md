# Production documents and release gate

## Manufacturer handoff for quotes and first articles

Open **Production → Quote and first articles** on the current revision. Enter the sample quantity per printed part and the legal names and addresses of the customer and printing supplier. The customer is Party A and the supplier is Party B. In the one-way template, the customer is the disclosing party.

1. Generate the package. Review any failed CAD, drawing, or document checks and regenerate after fixing them. The package includes STEP, STL and 3MF, PDF and DXF drawings, a sample parts list, and an inspection plan with nominal dimensions and tolerances.
2. Download the NDA PDF for this package. The bundled NDA templates require counsel review. Both parties sign outside Craftors and retain the executed copy. Record the two signers and date against the exact PDF.
3. Download the ZIP from **Manufacturer handoff** and send it to the named supplier. The ZIP contains the files covered by Schedule A, the reference NDA PDF, and a `checksums.json` for those files. A regenerated package requires a new signature record.

Ask the manufacturer to confirm process, material grade, orientation, tolerances, finishing and lead time in the quote. The sample request calls for measured first-article dimensions, and the computed checks are first-order screening. Use **Production release** for orders that need the physical test and approval gate below. First-article and production packages have separate release histories.

## Approved production release

A production release turns one immutable revision into the documents needed to make it:

- **Drawings:** PDF, DXF and JSON, one set per printed part.
- **Bill of materials:** CSV, PDF and JSON.
- **Work order and manufacturing specification.**
- **Purchase orders:** one per supplier.
- **NDAs:** one per supplier.
- **CAD files:** STEP, STL and 3MF for every printed part.
- **`checksums.json`:** SHA-256 hashes for every file.

Generation runs in the timed CAD worker (`craftors/production.py`), because drawings and measurements read the compiled meshes. The document records use the validated revision, compiled geometry, and bounded customer inputs. The worker renders the records and checks the resulting files and cross-document references.

Use the **Production** tab in the workspace, or the API:

| Endpoint | Purpose |
| --- | --- |
| `POST /api/projects/{id}/revisions/{rev}/production` | Generate documents from `ProductionInputs`. Set `purpose` to `first_article` for one printing supplier, or use `production` for the approval workflow. Older releases of the same purpose become superseded. |
| `GET /api/production/{release}` | Release, tests, documents, required physical tests |
| `GET /api/production/{release}/files/{path}` | One document. The file's checksum is verified before it is served. |
| `POST /api/production/{release}/physical` | Record physical test results (pass or fail, tester, date) |
| `POST /api/production/{release}/release` | Approve. Refused unless the gate below is met. |
| `POST /api/production/{release}/signatures` | Record both offline signers and the checksum of that supplier's NDA PDF. |
| `GET /api/production/{release}/package/{supplier}` | Download the verified documents covered by the supplier's NDA. Requires both signatures. Production also requires approval. |

## Document tests (`craftors/production_tests.py`)

Each test returns PASS, FAIL, PENDING or NOT_APPLICABLE. PENDING means the test is waiting for a person to act.

| Group | Tests |
| --- | --- |
| CAD files | **C1** STEP, STL and 3MF export<br>**C2** closed, manifold meshes<br>**C3** no collisions<br>**C4** fit tests pass at worst-case tolerance<br>**C5** bed fit in the chosen print orientation<br>**C6** round-trip re-import (OCCT for STEP, trimesh for STL, an independent XML reader for 3MF) with matching volume and extents<br>**C7** millimetre units in STEP and 3MF, and extents equal the design parameters within 0.01 mm<br>**C8** a single body, and minimum wall thickness from inward ray sampling ≥ 2× nozzle (FDM), 0.6 mm (SLA) or 0.8 mm (MJF); an optional slicer dry run via `CRAFTORS_SLICER`<br>**C9** every checksum verifies<br>**C10** every file names the revision |
| Drawing | **D1** PDF and DXF with front, top, right and isometric views<br>**D2** every parameter and fit-critical feature is dimensioned<br>**D3** drawing values equal independent CAD measurements (mesh extents, ray probes)<br>**D4** tolerances are never tighter than the process tolerance; critical dimensions use the fit-test tolerance<br>**D5** complete title block<br>**D6** every critical feature is in the inspection plan |
| BOM | **B2** quantities match the compiled assembly<br>**B3** implied items are included (gasket length, port plugs, standoff screws, wires)<br>**B4** non-printed lines have a manufacturer, part number, https datasheet and active or standard lifecycle<br>**B5** power budget and pin voltages pass<br>**B6** printed lines specify material, colour, process, grams and print time<br>**B7** every line priced, the price source recorded, totals recomputed with decimal arithmetic<br>**B8** a second source for every sourced part |
| Work order | **W1** complete print settings<br>**W2** settings equal the verified design<br>**W3** assembly steps install every BOM line, with torque values<br>**W4** wiring table equals the design; firmware step present when firmware exists<br>**W5** inspection plan covers every critical dimension and physical test<br>**W6** acceptance criteria are never weaker than the computed tests<br>**W7** Li-ion and ESD handling notes |
| Purchase orders | **P1** complete POs, with a supplier for every line<br>**P2** BOM quantity × build quantity × (1 + scrap), rounded up, ordered exactly once<br>**P3** arithmetic<br>**P4** revision and attachment checksums<br>**P5** printing POs attach the CAD, drawings and work order; component lines carry part numbers and datasheets<br>**P6** issuable only after approval<br>**P7** no placeholders or missing prices |
| NDA | **N1** one NDA per supplier<br>**N2** fields filled, parties match the records<br>**N3** Schedule A lists the shared files by verified SHA-256<br>**N4** the supplier ZIP is locked until both signatures are recorded against its NDA PDF<br>**N5** the template matches its pinned hash, and every clause appears verbatim and in order |
| Cross-document | **X1** one revision and release<br>**X2** part numbers and materials agree across documents<br>**X3** the CAD checksum chain holds<br>**X4** release gate<br>**X5** the release is still current |

**Release gate.** Approval is refused while any test fails, or while any physical test in the inspection plan has no recorded pass. After approval, every document is generated again marked RELEASED, with the approver's name, and every test must still pass. Only N4 may remain PENDING, until both signatures are recorded for each supplier. Existing single-signer records must be recorded again with both parties and the current NDA PDF.

## Approximations, documented beside their outputs

- **General tolerances:** ISO 2768-m, never tighter than the fabrication tolerance.
- **Print time:** volume ÷ 8 mm³/s + 10 minutes. Printed-part prices without a quote are material plus $2/h machine time, and are labeled as estimates.
- **Inspection sampling:** ANSI/ASQ Z1.4 general level II, accept on zero defects. Destructive tests use a 3-unit sample per lot.
- **Torque values:** hand-tight guidance for plastic bosses.
- **Part numbers:** catalog entries carry real part numbers only where one exists. Generic breakout modules (relay boards, chargers, converters) need a buyer-supplied part number before B4, B8 and P5 pass. Confirm lifecycle status with a distributor.
- **NDA templates:** placeholders. Have counsel review `craftors/templates/` before use. Changing a template requires a new pinned hash in `TEMPLATE_HASHES`.

## Test lab animations

The **Test** button opens animated simulations built from the revision's own compiled parts: a drop, a static press, a water spray or immersion, current flow, and internal heating. They appear only when the user presses the button.

- **Data source:** every number shown comes from the verifier's computed result for that test.
- **Illustrative motion:** the motion is illustrative. Tall drops are shortened on screen and labeled as shortened.
- **Not applicable:** tests that don't apply to the design are disabled.
- **Not a physical test:** the animations never replace the physical tests the release gate requires.
