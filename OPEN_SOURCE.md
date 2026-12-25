# Open-source evaluation

The stack uses one parametric solid kernel, one mesh library, and one browser renderer. Installed JavaScript versions are locked in `package-lock.json`. Python's direct application dependencies are specified in `requirements.txt`. Reference-only projects were reviewed from their upstream repositories and are not pinned or distributed by Craftors.

## Selected

| Dependency and version | License | Integration and trade-off |
| --- | --- | --- |
| [FastAPI](https://github.com/fastapi/fastapi) 0.135.1 | MIT | Maintained OpenAPI and Pydantic integration. A small app owns persistence, authentication and job semantics. |
| [Next.js](https://github.com/vercel/next.js) 16.4.6 | MIT | App Router and same-origin routing. Lock the audited patch release and build frontend separately from CAD. |
| [CadQuery](https://github.com/CadQuery/cadquery) 2.7.0 | Apache-2.0 | Public Python APIs for B-rep modeling, STEP and DXF. Wheels simplify deployment but bring native dependencies. |
| [Open CASCADE Technology](https://github.com/Open-Cascade-SAS/OCCT) 7.8.1 via cadquery-ocp 7.8.1.1.post1 | LGPL-2.1 with OCCT exception | Sole solid kernel exposed through the packaged CadQuery bindings. |
| [Trimesh](https://github.com/mikedh/trimesh) 4.11.1 | MIT | Mesh access, checks, transforms, and GLB, STL and OBJ export. Craftors writes a small 3MF core package for triangle exports. |
| [Three.js](https://github.com/mrdoob/three.js) 0.183.2, [React Three Fiber](https://github.com/pmndrs/react-three-fiber) 9.4.2, [Drei](https://github.com/pmndrs/drei) 10.7.7 | MIT | GLB loading, orbit and transform controls, camera rigs, and Z-up adaptation. Exact solids stay on the backend. |
| [Motion](https://github.com/motiondivision/motion) 12.35.2 | MIT | State transitions and reduced-motion support. R3F animates placements and camera poses. |
| [React Flow](https://github.com/xyflow/xyflow) 12.10.1 | MIT | Node canvas and navigation using the project's wiring graph. |
| [Playwright](https://github.com/microsoft/playwright) 1.61.1 and [pytest](https://github.com/pytest-dev/pytest) 9.0.2 | Apache-2.0 and MIT | Browser acceptance and real geometry, persistence and provider contract checks. |

The app also uses React (MIT), SQLAlchemy and Alembic (MIT), HTTPX (BSD-3-Clause), psycopg (LGPL-3.0), PostgreSQL (PostgreSQL License), Lucide (ISC), and locally packaged Inter and Space Grotesk fonts (OFL-1.1).

## Alternatives reviewed

| Candidate | Upstream license | Decision |
| --- | --- | --- |
| [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template) | MIT | Reference for container layout and migrations. Its Vite scaffold would duplicate the chosen Next.js shell, and its app flow would require replacement. |
| [shadcn/ui](https://github.com/shadcn-ui/ui) | MIT | Component-source distribution is viable. Craftors uses semantic HTML and a small custom design system for the CAD viewport and dense panels. |
| [build123d](https://github.com/gumyr/build123d) | Apache-2.0 | Viable second API over OCCT. CadQuery's public modeling and export APIs cover the required path, so a second modeling layer adds dependencies and maintenance. |
| [Manifold](https://github.com/elalish/manifold) | Apache-2.0 | Robust triangle-mesh booleans would help a future mesh-editing mode. The current design uses OCCT solid booleans and Trimesh for quantitative mesh checks. |
| [Zoo Design Studio](https://github.com/KittyCAD/modeling-app), [FreeCAD](https://github.com/FreeCAD/FreeCAD) | MIT and LGPL-2.1-or-later, respectively | References for parametric editing and revision UI. Desktop builds and modeling workflows would add deployment work and duplicate the selected engine. Zoo service dependencies also need independent assessment. |
| [React Postprocessing](https://github.com/pmndrs/react-postprocessing) | MIT | Additional framebuffer effects add GPU cost and obscure precise geometry. Use direct Three.js lighting. |
| [KiCad](https://gitlab.com/kicad/code/kicad) | GPL-3.0-or-later, with separately licensed pieces | Existing CLI can run KiCad checks and Gerber or STEP export on valid native input. Craftors supports exported STEP import and a local wiring graph. Carrier boards are written in KiCad's file format by our own code, and an installed `kicad-cli` is called as a separate program for ERC and DRC. No KiCad code or library is bundled. Parsing board formats was deferred. |
| [KiCad symbols](https://github.com/KiCad/kicad-symbols), [footprints](https://github.com/KiCad/kicad-footprints), [3D packages](https://github.com/KiCad/kicad-packages3D) | CC BY-SA 4.0 with the KiCad library exception | Local catalog holds original generic reference geometry with explicit provenance. Bundling the full upstream libraries would add storage and distribution work. |
| [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer), [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer), [CuraEngine](https://github.com/Ultimaker/CuraEngine) | AGPL-3.0 | Technically viable engines with different profile and toolchain requirements. No slicer is bundled or invoked. Craftors exports oriented models and reports geometric checks locally. |
| [Zustand](https://github.com/pmndrs/zustand), [Leva](https://github.com/pmndrs/leva) | MIT | Manageable workspace state uses React. Direct controls need dedicated engineering constraints and publication feedback. |
| [Vitest](https://github.com/vitest-dev/vitest) | MIT | Playwright exercises the real browser and API, with pytest covering engineering and API behavior. The current client needs no independent unit test runner. |

## Distribution

Craftors uses facilities provided by **Open CASCADE Technology**. Preserve its copyright and license notices, meet the applicable LGPL source and replaceability obligations for the binaries shipped, and account for the OCCT exception as documented upstream. Review the bundled dependency notices and exact image contents before distributing Docker images. External process boundaries alone do not determine GPL or AGPL obligations. [OCCT license and exception](https://github.com/Open-Cascade-SAS/OCCT/blob/master/dox/license.md) · [KiCad library terms](https://www.kicad.org/libraries/license/).

