"""Production documents for one immutable revision: drawings, BOM, work order, purchase orders and NDAs.

Runs in the timed CAD subprocess because drawings and measurements read the compiled meshes. Every document is
written as canonical JSON and rendered from that JSON (PDF, CSV, DXF, Markdown), so tests on the JSON hold for
the rendered files. No provider output reaches a document: values come from the validated design, the compiled
manifest, the catalog and the buyer's bounded inputs.

Engineering approximations are labeled beside their outputs:
  - General tolerances follow ISO 2768-m and are never tighter than the process tolerance.
  - Print time is volume over a nominal 8 mm³/s FDM flow rate plus 10 minutes setup.
  - Printed-part prices without a quote are material plus $2/h machine time and are marked as estimates.
  - Inspection sample sizes follow ANSI/ASQ Z1.4 general level II single sampling, accept on zero for
    critical characteristics. Destructive tests use a 3-unit qualification sample per lot.
"""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import numpy as np
import trimesh

from .catalog import CATALOG
from .electronics import IMPLIED, SOURCING, world_ports
from .verification import MATERIALS, PHYSICAL_KINDS

TEMPLATES = Path(__file__).with_name("templates")
# SHA-256 of each bundled template with LF line endings. Changing a template requires counsel review and a new
# pinned hash; the N5 test fails otherwise.
TEMPLATE_HASHES = {"mutual": ("nda-mutual-v1.md", "285b923fc7a0749475f06ca1371de937c50d51537a8a810aa25dd3ebc75ddeed"),
                   "one_way": ("nda-one-way-v1.md", "402f11e7c4b19faa995e954f15186f335e7cba07df6c6a1be9f54ba4f9a36f16")}
FLOW_MM3_S = 8.0
MACHINE_RATE = 2.0
PRICE_PER_G = {"PLA": 0.025, "PETG": 0.028, "ABS": 0.027, "TPU": 0.045, "PA12": 0.12, "Resin": 0.09}
Z14 = [(8, 2), (15, 3), (25, 5), (50, 8), (90, 13), (150, 20), (280, 32), (500, 50), (1200, 80), (3200, 125),
       (10000, 200), (35000, 315), (150000, 500)]
MIN_WALL = {"fdm": None, "sla": 0.6, "mjf": 0.8}
DOCUMENT_KINDS = ("bom", "drawing", "work_order", "purchase_order", "nda", "cad")


def ray_hits(mesh, origin, direction):
    """Distances along a ray to every triangle it crosses (Möller–Trumbore, numpy, no spatial index)."""
    triangles = mesh.triangles
    origin, direction = np.asarray(origin, float), np.asarray(direction, float)
    edge1, edge2 = triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
    pvec = np.cross(direction, edge2)
    det = np.einsum("ij,ij->i", edge1, pvec)
    valid = np.abs(det) > 1e-12
    inverse = np.zeros_like(det)
    inverse[valid] = 1.0 / det[valid]
    tvec = origin - triangles[:, 0]
    u = np.einsum("ij,ij->i", tvec, pvec) * inverse
    qvec = np.cross(tvec, edge1)
    v = (qvec @ direction) * inverse
    t = np.einsum("ij,ij->i", edge2, qvec) * inverse
    hit = valid & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6)
    return np.sort(t[hit])


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def money(value, currency):
    places = Decimal("1") if currency == "JPY" else Decimal("0.01")
    return Decimal(str(value)).quantize(places, rounding=ROUND_HALF_UP)


def general_tolerance(size):
    """ISO 2768-m linear tolerance for a nominal size in mm."""
    for limit, tolerance in ((6, 0.1), (30, 0.2), (120, 0.3), (400, 0.5), (1000, 0.8)):
        if size <= limit:
            return tolerance
    return 1.2


def sample_size(lot):
    for limit, size in Z14:
        if lot <= limit:
            return min(size, lot)
    return 500


def read_3mf(path):
    """Independent 3MF reader (stdlib XML) for round-trip checks. Returns (mesh, unit)."""
    with ZipFile(path) as archive:
        root = ET.fromstring(archive.read("3D/3dmodel.model"))
    namespace = {"m": root.tag.split("}")[0].strip("{")}
    vertices, faces = [], []
    for item in root.iterfind(".//m:object/m:mesh", namespace):
        offset = len(vertices)
        vertices += [[float(v.get(axis)) for axis in "xyz"] for v in item.iterfind("m:vertices/m:vertex", namespace)]
        faces += [[offset + int(t.get(key)) for key in ("v1", "v2", "v3")]
                  for t in item.iterfind("m:triangles/m:triangle", namespace)]
    return trimesh.Trimesh(np.array(vertices), np.array(faces), process=False), root.get("unit")


class Release:
    """Generation context. All derived records are kept on the instance for the tests."""

    def __init__(self, request):
        from .schema import ProductSpec, ProductionInputs
        self.request = request
        self.spec = ProductSpec.model_validate(request["spec"])
        self.inputs = ProductionInputs.model_validate(request["inputs"])
        self.first_article = self.inputs.purpose == "first_article"
        self.manifest = request["manifest"]
        self.revision_id = request["revision_id"]
        self.release_id = request["release_id"]
        self.released = bool(request.get("released"))
        self.approval = request.get("approval") or {}
        self.physical = {row["id"]: row for row in request.get("physical") or []}
        self.output = Path(request["output"])
        self.cache = Path(request["cache"])
        self.revision_dir = Path(request["revision_dir"])
        self.today = request.get("today") or date.today().isoformat()
        self.prefix = f"CR-{self.revision_id[:6].upper()}"
        self.parts = {part.id: part for part in self.spec.graph.components}
        self.compiled = {row["id"]: row for row in self.manifest.get("components", [])}
        self.verification = self.manifest.get("verification", [])
        self.files = {}  # relative path -> {"sha256", "bytes", "kind", "supplier"}
        self.meshes = {}
        self.documents = {}

    # Shared helpers ---------------------------------------------------------------------------------------------

    def header(self, kind, title):
        return {"document": kind, "title": title, "release_id": self.release_id, "revision_id": self.revision_id,
                "product": self.spec.name, "status": self.document_status,
                "date": self.today, "units": "mm"}

    @property
    def document_status(self):
        if self.first_article:
            return "FIRST ARTICLE ONLY"
        return "RELEASED" if self.released else "DRAFT - NOT FOR ISSUE"

    def record(self, relative, kind, supplier=None):
        path = self.output / relative
        self.files[relative] = {"sha256": sha256(path), "bytes": path.stat().st_size, "kind": kind,
                                "supplier": supplier}
        return self.files[relative]

    def write_json(self, relative, value, kind):
        path = self.output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
        return self.record(relative, kind)

    def printed(self):
        return [part for part in self.spec.graph.components if part.printable and part.id in self.compiled]

    def mesh(self, part_id):
        if part_id not in self.meshes:
            entry = self.compiled[part_id]
            self.meshes[part_id] = trimesh.load(self.cache / entry["artifact_key"] / "model.stl", force="mesh")
        return self.meshes[part_id]

    def part_number(self, key):
        return f"{self.prefix}-{key.upper()}"

    # CAD files --------------------------------------------------------------------------------------------------

    def cad(self):
        rows = []
        for part in self.printed():
            entry = self.compiled[part.id]
            for extension in ("step", "stl", "3mf"):
                source = self.cache / entry["artifact_key"] / f"model.{extension}"
                if extension in entry["formats"] and source.is_file():
                    relative = f"cad/{self.part_number(part.id)}.{extension}"
                    (self.output / "cad").mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, self.output / relative)
                    rows.append({"part": part.id, "part_number": self.part_number(part.id), "format": extension,
                                 "path": relative, **self.record(relative, "cad")})
        self.documents["cad"] = rows
        return rows

    # Bill of materials ------------------------------------------------------------------------------------------

    def bom(self):
        from .geometry import parameters
        lines = []
        tol = self.spec.fabrication.xy_tolerance
        for part in self.printed():
            stats = self.compiled[part.id]["stats"]
            grams = stats.get("material_g") or stats.get("solid_mass_g") or 0
            volume = (grams / MATERIALS.get(part.material, {"density": 1.2})["density"]) * 1000
            minutes = round(volume / FLOW_MM3_S / 60 + 10, 1)
            lines.append({"line": len(lines) + 1, "key": part.id, "part_number": self.part_number(part.id),
                          "description": part.name, "category": "printed", "quantity": 1, "unit": "pcs",
                          "material": part.material, "color": self.compiled[part.id].get("color"),
                          "process": self.spec.fabrication.process.upper(), "tolerance_mm": tol,
                          "printed_material_g": round(grams, 2), "print_time_min": minutes,
                          "supplier_kind": "printing", "source_components": [part.id]})
        hardware = {}
        for part in self.spec.graph.components:
            if part.id == "carrier-pcb":
                hardware[part.id] = [part.id]
            if part.shape != "hardware":
                continue
            hardware.setdefault(part.catalog_id, []).append(part.id)
        for key, ids in hardware.items():
            entry = CATALOG.get(key, {})
            sourcing = {**SOURCING.get(key, {}), **self.override(key)}
            lines.append({"line": len(lines) + 1, "key": key, "part_number": self.part_number(key),
                          "description": "Carrier circuit board" if key == "carrier-pcb" else entry.get("name", key),
                          "category": "fastener" if key == "m3-screw" else
                          "electronics", "quantity": len(ids), "unit": "pcs",
                          "manufacturer": sourcing.get("manufacturer"), "mpn": sourcing.get("mpn"),
                          "datasheet": sourcing.get("datasheet") or entry.get("datasheet"),
                          "lifecycle": sourcing.get("lifecycle", "unknown"),
                          "alternates": sourcing.get("alternates", []),
                          "supplier_kind": "hardware" if key == "m3-screw" else "electronics", "source_components": ids})
        for key, quantity, why in self.implied():
            entry = {**IMPLIED[key], **self.override(key)}
            lines.append({"line": len(lines) + 1, "key": key, "part_number": self.part_number(key),
                          "description": entry.get("name", key), "category": "implied", "quantity": quantity,
                          "unit": entry.get("unit", "pcs"), "manufacturer": entry["manufacturer"], "mpn": entry["mpn"],
                          "datasheet": entry["datasheet"], "lifecycle": entry["lifecycle"],
                          "alternates": entry["alternates"], "supplier_kind": "hardware", "reason": why,
                          "source_components": []})
        for line in lines:
            price = self.inputs.unit_prices.get(line["part_number"], self.inputs.unit_prices.get(line["key"]))
            if price is not None:
                line.update(unit_price=float(money(price, self.inputs.currency)), price_source="buyer quote",
                            price_date=self.today)
            elif line["category"] == "printed":
                estimate = (line["printed_material_g"] * PRICE_PER_G.get(line["material"], 0.05)
                            + line["print_time_min"] / 60 * MACHINE_RATE)
                line.update(unit_price=float(money(estimate, self.inputs.currency)),
                            price_source="estimate: material + $2/h machine time; confirm with a quote",
                            price_date=self.today)
            else:
                line.update(unit_price=None, price_source=None, price_date=None)
            line["extended_price"] = (float(money(Decimal(str(line["unit_price"])) * line["quantity"],
                                                  self.inputs.currency)) if line["unit_price"] is not None else None)
        priced = [line["extended_price"] for line in lines if line["extended_price"] is not None]
        bom = {**self.header("bom", "Bill of Materials"), "currency": self.inputs.currency, "lines": lines,
               "unit_total": float(money(sum(Decimal(str(v)) for v in priced), self.inputs.currency)),
               "complete_pricing": len(priced) == len(lines),
               "parameters": parameters(self.spec)}
        self.documents["bom"] = bom
        self.write_json("bom/bom.json", bom, "bom")
        columns = ["line", "part_number", "description", "category", "quantity", "unit", "material", "process",
                   "manufacturer", "mpn", "lifecycle", "unit_price", "extended_price", "price_source"]
        rows = [",".join(columns)]
        for line in lines:
            rows.append(",".join(csv_cell(line.get(column)) for column in columns))
        (self.output / "bom" / "bom.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
        self.record("bom/bom.csv", "bom")
        self.render_pdf("bom/bom.pdf", "Bill of Materials", [
            ("Lines", [f"{l['line']:>2}. {l['part_number']}  {l['description']}  x{l['quantity']} {l['unit']}  "
                       f"{l.get('material') or l.get('mpn') or ''}  " + price_text(l["unit_price"], self.inputs.currency)
                       for l in lines]),
            ("Totals", [f"Unit total: {bom['unit_total']:.2f} {self.inputs.currency}",
                        "Printed-part prices without a quote are estimates."])], "bom")
        return bom

    def override(self, key):
        record = self.inputs.part_numbers.get(key) or self.inputs.part_numbers.get(self.part_number(key))
        return record.model_dump() if record else {}

    def implied(self):
        """Items required by the design that are not modeled as solids."""
        from .geometry import parameters
        rows = []
        p = parameters(self.spec)
        if self.spec.gasket and {"width", "depth", "wall"} <= p.keys():
            perimeter = 2 * ((p["width"] - 2 * p["wall"] + 1.6) + (p["depth"] - 2 * p["wall"] + 1.6))
            rows.append(("gasket", math.ceil(perimeter * 1.05), "Lid gasket groove perimeter plus 5 % splice."))
        ports = [port for port in world_ports(self.spec) if port["direction"]]
        if self.spec.sealed_ports and ports:
            rows.append(("port-plug", len(ports), "One IP-rated plug or sealed connector per wall opening."))
        holes = sum(len(CATALOG.get(part.catalog_id, {}).get("mounting_points", ()))
                    for part in self.spec.graph.components if part.shape == "hardware" and part.catalog_id != "m3-screw"
                    and self.spec.mounts and self.spec.family in {"pi", "sensor", "enclosure"})
        if holes:
            rows.append(("standoff-screw", holes, "One screw per module mounting hole on a printed standoff."))
        if any(part.id == "carrier-pcb" for part in self.spec.graph.components):
            rows.append(("carrier-kit", 1, "Sockets, headers and discrete parts soldered to the carrier board."))
        if self.spec.graph.connections:
            rows.append(("wire", len(self.spec.graph.connections), "One wire per design connection."))
        return rows

    # Drawings ---------------------------------------------------------------------------------------------------

    def dimensions(self, part):
        """Dimension records for one printed part. Each record has a nominal and an independently measured value."""
        from .geometry import parameters
        mesh = self.mesh(part.id)
        bounds = mesh.bounds
        extents = bounds[1] - bounds[0]
        tol = self.spec.fabrication.xy_tolerance
        rows = []

        def add(key, label, nominal, measured, critical=False, source="CAD mesh", view="front"):
            tolerance = tol if critical else max(general_tolerance(abs(nominal)), tol)
            rows.append({"id": f"{part.id}-{key}", "label": label, "nominal": round(float(nominal), 3),
                         "measured": None if measured is None else round(float(measured), 3),
                         "tolerance": round(tolerance, 3), "critical": critical, "source": source, "view": view})

        expected = self.expected_extents(part)
        for axis, name in enumerate("XYZ"):
            nominal = expected[axis] if expected else extents[axis]
            add(f"overall-{name.lower()}", f"Overall {name}", nominal, extents[axis],
                view="top" if axis == 1 else "front")
        p = parameters(self.spec)
        if part.shape == "base" and "wall" in p:
            measured = self.ray_thickness(mesh, (bounds[1][0] + 1, bounds[0][1] + extents[1] * 0.3, p["wall"] + 3),
                                          (-1, 0, 0))
            add("wall", "Side wall thickness", p["wall"], measured, critical=True, source="ray measurement")
            for index, port in enumerate(row for row in world_ports(self.spec) if row["direction"]):
                margin = 1.0 + tol
                width = port["size"][0] + 2 * margin
                measured_width = self.opening_width(mesh, port, width)
                add(f"port-{index + 1}-width", f"{port['part']} {port['kind']} opening width", width,
                    measured_width, critical=True, source="mesh ray scan across opening at port center height", view="side")
            for index, hole in enumerate(self.standoffs()):
                hit = self.first_hit(mesh, (hole[0], hole[1], bounds[1][2] + 5), (0, 0, -1))
                add(f"standoff-{index + 1}-z", f"Standoff {index + 1}: underside to hole floor",
                    p["wall"], None if hit is None else hit[2] - bounds[0][2], critical=True,
                    source="ray probe", view="top")
                rows[-1]["location_mm"] = [round(coordinate, 3) for coordinate in hole]
        if part.shape == "lid" and self.spec.gasket and "wall" in p:
            x = p["width"] / 2 - p["wall"] + 0.8
            hit = self.first_hit(mesh, (x, 0, bounds[0][2] - 5), (0, 0, 1))
            add("gasket-groove-depth", "Gasket groove depth", 1.0, None if hit is None else hit[2], critical=True,
                source="ray probe", view="side")
        if part.shape == "device_case":
            for row in self.verification:
                if row["kind"] == "fit_clearance" and row.get("feature") and isinstance(row.get("actual"), (int, float)):
                    add(f"gap-{row['feature']}", f"{row['feature'].replace('_', ' ')} clearance",
                        row["actual"], row["actual"], critical=True, source="verifier BRepExtrema", view="side")
            add("clearance", "Device clearance (nominal)", part.case.clearance, part.case.clearance, critical=True,
                source="design parameter")
        return rows

    def expected_extents(self, part):
        """Independent nominal extents from design parameters, compared with the mesh (test D3)."""
        from .geometry import parameters
        p = parameters(self.spec)
        if part.shape == "base" and {"width", "depth", "height"} <= p.keys():
            return (p["width"], p["depth"], p["height"])
        if part.shape == "device_case":
            from .fitted import layout
            geometry = layout(part.case)
            ow, ol, _ = geometry["outer"]
            camera_drop = -min(0.0, geometry["guard_bottom"])
            return None if part.case.bumper else (2 * ow, 2 * ol, geometry["top"] + camera_drop)
        return None

    @staticmethod
    def first_hit(mesh, origin, direction):
        hits = ray_hits(mesh, origin, direction)
        return None if not len(hits) else np.asarray(origin) + hits[0] * np.asarray(direction, float)

    def ray_thickness(self, mesh, origin, direction):
        hits = ray_hits(mesh, origin, direction)
        return None if len(hits) < 2 else hits[1] - hits[0]

    def opening_width(self, mesh, port, nominal):
        """Measure the two edges of a clear port opening at its center height on the mesh."""
        dx, dy = port["direction"]
        x, y, z = port["at"]

        def clears_wall(offset):
            origin = (x - 2 * dx + (offset if dy else 0), y - 2 * dy + (offset if dx else 0), z)
            return len(ray_hits(mesh, origin, (dx, dy, 0))) == 0

        if not clears_wall(0):
            return 0.0
        edges = []
        for side in (-1, 1):
            inside, outside = 0.0, nominal / 2 + 1
            if clears_wall(side * outside):
                return None
            for _ in range(16):
                offset = (inside + outside) / 2
                if clears_wall(side * offset):
                    inside = offset
                else:
                    outside = offset
            edges.append((inside + outside) / 2)
        return sum(edges)

    def standoffs(self):
        rows = []
        for part in self.spec.graph.components:
            for mx, my in CATALOG.get(part.catalog_id, {}).get("mounting_points", ()) if part.shape == "hardware" and \
                    part.catalog_id != "m3-screw" and self.spec.mounts else ():
                angle = math.radians(part.rotation[2])
                rows.append((part.position[0] + mx * math.cos(angle) - my * math.sin(angle),
                             part.position[1] + mx * math.sin(angle) + my * math.cos(angle)))
        return rows

    def drawings(self):
        import ezdxf
        sheets = []
        for part in self.printed():
            mesh = self.mesh(part.id)
            dimensions = self.dimensions(part)
            number = self.part_number(part.id)
            title = {"part_number": number, "title": part.name, "revision": self.revision_id,
                     "release": self.release_id, "material": part.material, "units": "mm",
                     "projection": "Third-angle arrangement (wireframe)", "scale": "Fit to sheet", "date": self.today,
                     "drawn_by": "Craftors CAD", "approver": self.approval.get("approver") or "Pending release",
                     "general_tolerance": "ISO 2768-m unless stated; not tighter than "
                                          f"±{self.spec.fabrication.xy_tolerance:g} mm process tolerance"}
            edges = feature_edges(mesh)
            sheet = {**self.header("drawing", f"Drawing {number}"), "part": part.id, "title_block": title,
                     "dimensions": dimensions,
                     "critical_features": [row["id"] for row in dimensions if row["critical"]],
                     "views": ["top", "front", "right", "isometric"]}
            stem = f"drawings/{number}"
            self.write_json(f"{stem}.json", sheet, "drawing")
            draw_sheet(self.output / f"{stem}.pdf", mesh, edges, sheet)
            self.record(f"{stem}.pdf", "drawing")
            document = ezdxf.new("R2010", setup=True)
            document.units = ezdxf.units.MM
            space = document.modelspace()
            offsets = {"front": (0, 0), "top": (0, 1), "right": (1, 0)}
            span = float(max(mesh.extents)) * 1.4
            for view, (ox, oy) in offsets.items():
                for start, end in project(mesh, edges, view):
                    space.add_line((start[0] + ox * span, start[1] + oy * span),
                                   (end[0] + ox * span, end[1] + oy * span), dxfattribs={"layer": view.upper()})
            for index, row in enumerate((row for row in dimensions if "location_mm" in row), 1):
                x, y = row["location_mm"]
                space.add_text(str(index), dxfattribs={"height": 1.8, "layer": "TOP"}).set_placement((x + 1.5, y + span))
            low, high = mesh.bounds
            dim = space.add_linear_dim(base=(low[0], low[2] - 8), p1=(low[0], low[2]), p2=(high[0], low[2]),
                                       dxfattribs={"layer": "DIMENSIONS"})
            dim.render()
            for index, row in enumerate(dimensions):
                space.add_text(f"{row['label']}: {row['nominal']:g} ±{row['tolerance']:g}"
                               f"{' CRITICAL' if row['critical'] else ''}",
                               dxfattribs={"height": 2.5, "layer": "NOTES"}).set_placement((2 * span, span - index * 4))
            space.add_text(f"{number} REV {self.revision_id} {part.material} UNITS MM",
                           dxfattribs={"height": 3, "layer": "TITLE"}).set_placement((2 * span, -10))
            space.add_text(f"{self.document_status} | PACKAGE {self.release_id}",
                           dxfattribs={"height": 2.5, "layer": "TITLE"}).set_placement((2 * span, -15))
            document.saveas(self.output / f"{stem}.dxf")
            self.record(f"{stem}.dxf", "drawing")
            sheets.append(sheet)
        self.documents["drawings"] = sheets
        return sheets

    # Work order -------------------------------------------------------------------------------------------------

    def first_article_order(self, drawings):
        title = "First-Article Request and Inspection Plan"
        quantity = self.inputs.build_quantity
        process = self.spec.fabrication.process.upper()
        supplier = self.inputs.suppliers[0]
        parts, inspection = [], []
        for sheet in drawings:
            part = self.parts[sheet["part"]]
            number = sheet["title_block"]["part_number"]
            parts.append({"part_number": number, "description": part.name, "material": part.material,
                          "quantity": quantity, "drawing": f"drawings/{number}.pdf",
                          "cad": [row["path"] for row in self.documents["cad"] if row["part"] == part.id]})
            for dim in sheet["dimensions"]:
                inspection.append({"part_number": number, "basis": dim["id"], "characteristic": dim["label"],
                                   "nominal_mm": dim["nominal"], "tolerance_mm": dim["tolerance"],
                                   "critical": dim["critical"]})
        instructions = [
            "Quote and build the stated sample quantities only after customer confirmation. This request is not a purchase order.",
            "Use STEP for nominal geometry and the PDF drawings for toleranced dimensions. STL coordinates are in mm. "
            "Raise any discrepancy before fabrication.",
            "Confirm process, material grade, orientation, finishing, lead time and achievable tolerances in the quote. "
            "Obtain customer approval for any deviation before printing.",
            "Record the measured value and method for every listed dimension on the first sample of each part. "
            "Report out-of-tolerance dimensions and include the part number and revision with the samples.",
            "Computed checks are first-order screening. Physical fit and any performance requirements must be verified on samples.",
        ]
        order = {**self.header("work_order", title), "customer": self.inputs.buyer.model_dump(),
                 "supplier": supplier.model_dump(), "requested_delivery_date": self.inputs.delivery_date,
                 "process": process, "parts": parts, "inspection_plan": inspection, "instructions": instructions,
                 "files": {path: row["sha256"] for path, row in self.files.items() if row["kind"] in {"cad", "drawing"}}}
        self.documents["work_order"] = order
        self.write_json("first-article/first-article.json", order, "work_order")
        self.render_pdf("first-article/first-article.pdf", title, [
            ("Request", [f"Customer: {self.inputs.buyer.name}", f"Manufacturer: {supplier.name}",
                         f"Requested delivery: {self.inputs.delivery_date}", f"Process: {process}"]),
            ("Sample parts", [f"{row['part_number']} | {row['description']} | {row['material']} | "
                              f"{row['quantity']} pcs | {row['drawing']}" for row in parts]),
            ("Fabrication and inspection", instructions),
            ("Measurement record (mm)", [f"{row['part_number']} | {row['characteristic']} | "
                                         f"{row['nominal_mm']:g} ±{row['tolerance_mm']:g} | "
                                         f"{'Critical | ' if row['critical'] else ''}Measured: __________"
                                         for row in inspection]),
        ], "work_order")

    def orientation(self, part):
        """The axis-aligned orientation with the least downward-facing area, as a support proxy."""
        mesh = self.mesh(part.id)
        options = {"as modeled": (0, 0, 0), "flipped": (180, 0, 0), "on +X side": (0, 90, 0),
                   "on -X side": (0, -90, 0), "on +Y side": (90, 0, 0), "on -Y side": (-90, 0, 0)}
        best = None
        for name, rotation in options.items():
            pose = mesh.copy()
            matrix = trimesh.transformations.euler_matrix(*np.radians(rotation), "sxyz")
            pose.apply_transform(matrix)
            down = pose.face_normals[:, 2] < -0.7071
            above = pose.triangles_center[:, 2] > pose.bounds[0, 2] + 0.3
            overhang = float(pose.area_faces[down & above].sum() / max(pose.area, 1) * 100)
            if best is None or overhang < best[1] - 0.5:
                best = (name, overhang, rotation, [round(float(v), 2) for v in pose.extents])
        return {"name": best[0], "rotation_deg": list(best[2]), "overhang_pct": round(best[1], 2),
                "extents_mm": best[3]}

    def work_order(self, bom, drawings):
        from .geometry import parameters
        p = parameters(self.spec)
        printer = self.inputs.printer
        tol = self.spec.fabrication.xy_tolerance
        print_steps = []
        for line in [row for row in bom["lines"] if row["category"] == "printed"]:
            part = self.parts[line["key"]]
            design_wall = (part.case.wall if part.case else p.get("wall", 2.0))
            perimeters = max(3, math.ceil(design_wall / (printer.nozzle * 1.125)))
            print_steps.append({"part_number": line["part_number"], "part": part.id, "material": part.material,
                                "process": self.spec.fabrication.process, "printer": printer.name,
                                "nozzle_mm": printer.nozzle, "layer_mm": printer.layer,
                                "infill_pct": 100 if part.material == "TPU" else 30, "perimeters": perimeters,
                                "orientation": self.orientation(part), "xy_tolerance_mm": tol,
                                "design_wall_mm": design_wall,
                                "files": [row["path"] for row in self.documents["cad"] if row["part"] == part.id]})
        steps = []
        for line in bom["lines"]:
            if line["category"] == "printed":
                steps.append({"text": f"Print {line['part_number']} ({line['description']}) per the print settings. "
                                      "Remove supports and deburr openings.", "bom_lines": [line["line"]]})
        electronics = [line for line in bom["lines"] if line["category"] == "electronics"]
        for line in electronics:
            steps.append({"text": f"Inspect {line['description']} ({line.get('mpn') or 'buyer part number'}) for "
                                  "damage; handle with ESD protection.", "bom_lines": [line["line"]]})
        implied = {line["key"]: line for line in bom["lines"] if line["category"] == "implied"}
        if "standoff-screw" in implied:
            steps.append({"text": "Seat each module on its standoffs and fasten with the M2.5 x 6 thread-forming "
                                  "screws to 0.25 N·m (hand tight). Do not overtighten plastic bosses.",
                          "bom_lines": [implied["standoff-screw"]["line"]], "torque_nm": 0.25})
        if "carrier-kit" in implied:
            steps.append({"text": "Solder the through-hole parts to the carrier board per electronics/pcb/assembly.csv, "
                                  "then check that 3V3, 5V and GND are not shorted.",
                          "bom_lines": [implied["carrier-kit"]["line"]]})
        if "wire" in implied:
            steps.append({"text": "Wire the connections listed in the wiring table. Check continuity before power.",
                          "bom_lines": [implied["wire"]["line"]]})
        if "port-plug" in implied:
            steps.append({"text": "Fit a port plug to every wall opening.", "bom_lines": [implied["port-plug"]["line"]]})
        if "gasket" in implied:
            steps.append({"text": "Press the gasket cord into the lid groove without stretching; splice with "
                                  "silicone adhesive.", "bom_lines": [implied["gasket"]["line"]]})
        screws = next((line for line in bom["lines"] if line["key"] == "m3-screw"), None)
        if screws:
            steps.append({"text": "Close the lid and tighten the four M3 x 8 screws in a cross pattern to 0.4 N·m.",
                          "bom_lines": [screws["line"]], "torque_nm": 0.4})
        devices = [line for line in bom["lines"] if line["category"] == "printed" and self.parts[line["key"]].shape == "device_case"]
        if devices:
            steps.append({"text": "Fit the case on a reference device and confirm the screen lip seats on all edges.",
                          "bom_lines": [line["line"] for line in devices]})
        if self.spec.engineering.firmware:
            steps.append({"text": "Flash the release firmware over USB and record the build checksum.", "bom_lines": [],
                          "firmware": True})
        for index, step in enumerate(steps, 1):
            step["step"] = index
        wiring = [{"from": f"{wire.component_a}.{wire.pin_a}", "to": f"{wire.component_b}.{wire.pin_b}"}
                  for wire in self.spec.graph.connections]
        inspection = self.inspection(drawings)
        safety = []
        if any(CATALOG.get(part.catalog_id or "", {}).get("capacity_mah") for part in self.spec.graph.components):
            safety.append("Lithium-ion cells: store at 30-50 % charge, never charge unattended or above 45 °C, "
                          "and ship under UN3481 when packed with equipment.")
        if electronics:
            safety.append("Circuit boards are ESD sensitive: use a grounded wrist strap and ESD-safe mat (IEC 61340-5-1).")
        order = {**self.header("work_order", "Work Order and Manufacturing Specification"),
                 "build_quantity": self.inputs.build_quantity, "scrap_percent": self.inputs.scrap_percent,
                 "process": self.spec.fabrication.process, "xy_tolerance_mm": tol,
                 "environment": self.spec.environment.model_dump(), "print_settings": print_steps,
                 "assembly_steps": steps, "wiring": wiring, "inspection_plan": inspection, "safety": safety,
                 "files": {path: row["sha256"] for path, row in self.files.items() if row["kind"] in {"cad", "drawing"}}}
        self.documents["work_order"] = order
        self.write_json("work-order/work-order.json", order, "work_order")
        self.render_pdf("work-order/work-order.pdf", "Work Order and Manufacturing Specification", [
            ("Print settings", [f"{row['part_number']}: {row['material']} {row['process'].upper()}, nozzle "
                                f"{row['nozzle_mm']} mm, layer {row['layer_mm']} mm, infill {row['infill_pct']} %, "
                                f"{row['perimeters']} perimeters, orientation {row['orientation']['name']}"
                                for row in print_steps]),
            ("Assembly", [f"{row['step']}. {row['text']}" for row in steps]),
            ("Wiring", [f"{row['from']} -> {row['to']}" for row in wiring] or ["No wired connections."]),
            ("Inspection plan", [f"{row['id']}: {row['characteristic']} | {row['method']} | n={row['sample_size']} | "
                                 f"{row['acceptance']}" for row in inspection]),
            ("Safety", safety or ["No special hazards recorded."])], "work_order")
        return order

    def inspection(self, drawings):
        lot = math.ceil(self.inputs.build_quantity * (1 + self.inputs.scrap_percent / 100))
        rows = [{"id": "fai-dimensions", "characteristic": "First-article inspection of all drawing dimensions",
                 "method": "Calipers and gauge pins on 3 first units", "sample_size": min(3, lot),
                 "acceptance": "All dimensions within drawing tolerance", "basis": None, "destructive": False}]
        for sheet in drawings:
            for row in sheet["dimensions"]:
                if row["critical"]:
                    rows.append({"id": f"dim-{row['id']}", "characteristic": row["label"],
                                 "method": "Calipers, gauge pins or a fit check", "sample_size": sample_size(lot),
                                 "acceptance": f"{row['nominal']:g} ±{row['tolerance']:g} mm, accept on zero defects",
                                 "basis": row["id"], "nominal": row["nominal"], "tolerance": row["tolerance"],
                                 "destructive": False})
        for test in self.verification:
            if test["kind"] not in PHYSICAL_KINDS or test["status"] == "NOT_APPLICABLE":
                continue
            criteria = self.criteria(test)
            destructive = test["kind"] in {"drop_energy", "static_stress", "ingress_protection", "temperature_rating",
                                           "uv_resistance", "vibration_resonance"}
            rows.append({"id": f"phys-{test['id']}", "characteristic": test["title"],
                         "method": PHYSICAL_KINDS[test["kind"]], "basis": test["id"], "criteria": criteria,
                         "sample_size": min(3, lot) if destructive else sample_size(lot), "destructive": destructive,
                         "acceptance": criteria_text(criteria)})
        return rows

    def criteria(self, test):
        env = self.spec.environment
        kind = test["kind"]
        if kind == "drop_energy":
            row = next((t for t in self.spec.engineering.verification_tests if t.id == test["id"]), None)
            return {"drop_height_mm": (row.drop_height_mm if row and row.drop_height_mm else 1220),
                    "result": "no cracks, device undamaged"}
        if kind == "ingress_protection":
            return {"ip_code": test.get("ip_code") or env.ip_target, "result": "no water inside after test"}
        if kind == "thermal_rise":
            limit = str(test.get("expected") or "").replace("<=", "").strip()
            return {"max_internal_c": float(limit) if limit else None, "ambient_c": env.ambient_max_c}
        if kind == "static_stress":
            row = next((t for t in self.spec.engineering.verification_tests if t.id == test["id"]), None)
            return {"load_n": (row.load_n if row and row.load_n is not None else env.load_n),
                    "result": "no yield, no contact with electronics"}
        if kind == "fit_clearance":
            return {"minimum_mm": test.get("minimum"), "maximum_mm": test.get("maximum"), "result": "gap in range"}
        if kind == "vibration_resonance":
            return {"sweep_hz": [5, max(2 * env.vibration_hz, 10)], "result": "no loosening or resonance damage"}
        if kind == "temperature_rating":
            return {"cycle_c": [env.ambient_min_c, env.ambient_max_c], "result": "no warping or cracking"}
        if kind == "insertion_strain":
            return {"cycles": 20, "result": "no whitening or cracking"}
        if kind == "access_opening":
            return {"result": "every control operates and every cable seats fully"}
        if kind == "uv_resistance":
            return {"standard": "ISO 4892-2", "result": "no cracking or chalking"}
        return {"result": "pass"}

    # Purchase orders --------------------------------------------------------------------------------------------

    def supplier_for(self, kind):
        order = {"printing": ["printing"], "electronics": ["electronics"], "hardware": ["hardware", "electronics", "printing"]}
        for wanted in order[kind]:
            match = next((row for row in self.inputs.suppliers if row.kind == wanted), None)
            if match:
                return match
        return None

    def purchase_orders(self, bom):
        orders = []
        grouped = {}
        for line in bom["lines"]:
            supplier = self.supplier_for(line["supplier_kind"])
            grouped.setdefault(supplier.id if supplier else None, []).append(line)
        factor = Decimal(str(1 + self.inputs.scrap_percent / 100))
        for supplier_id, lines in grouped.items():
            supplier = next((row for row in self.inputs.suppliers if row.id == supplier_id), None)
            po_lines = []
            for line in lines:
                quantity = int((Decimal(line["quantity"]) * self.inputs.build_quantity * factor).to_integral_value(
                    rounding="ROUND_CEILING"))
                price = None if line["unit_price"] is None else money(line["unit_price"], self.inputs.currency)
                po_lines.append({"bom_line": line["line"], "part_number": line["part_number"],
                                 "description": line["description"], "mpn": line.get("mpn"),
                                 "manufacturer": line.get("manufacturer"), "datasheet": line.get("datasheet"),
                                 "quantity": quantity, "unit": line["unit"],
                                 "unit_price": None if price is None else float(price),
                                 "line_total": None if price is None else float(money(price * quantity, self.inputs.currency)),
                                 "price_source": line.get("price_source")})
            subtotal = money(sum(Decimal(str(row["line_total"] or 0)) for row in po_lines), self.inputs.currency)
            tax = money(subtotal * Decimal(str(self.inputs.tax_percent)) / 100, self.inputs.currency)
            attachments = []
            if any(line["category"] == "printed" for line in lines):
                attachments = [{"path": path, "sha256": row["sha256"]} for path, row in self.files.items()
                               if row["kind"] in {"cad", "drawing", "work_order"}]
            number = f"PO-{self.release_id[:8].upper()}-{(supplier.id if supplier else 'unassigned').upper()}"
            order = {**self.header("purchase_order", "Purchase Order"), "po_number": number,
                     "issuable": self.released, "buyer": self.inputs.buyer.model_dump(),
                     "supplier": supplier.model_dump() if supplier else None, "ship_to": self.inputs.ship_to,
                     "delivery_date": self.inputs.delivery_date, "currency": self.inputs.currency,
                     "payment_terms": supplier.payment_terms if supplier else None,
                     "incoterms": supplier.incoterms if supplier else None,
                     "lead_time_days": supplier.lead_time_days if supplier else None,
                     "build_quantity": self.inputs.build_quantity, "scrap_percent": self.inputs.scrap_percent,
                     "lines": po_lines, "subtotal": float(subtotal), "tax_percent": self.inputs.tax_percent,
                     "tax": float(tax), "total": float(money(subtotal + tax, self.inputs.currency)),
                     "attachments": attachments,
                     "approval": self.approval if self.released else None}
            stem = f"purchase-orders/{number}"
            self.write_json(f"{stem}.json", order, "purchase_order")
            self.files[f"{stem}.json"]["supplier"] = order["supplier"]["id"] if supplier else None
            self.render_pdf(f"{stem}.pdf", f"Purchase Order {number}", [
                ("Parties", [f"Buyer: {self.inputs.buyer.name}, {self.inputs.buyer.address}",
                             f"Supplier: {supplier.name}, {supplier.address}" if supplier else "Supplier: UNASSIGNED",
                             f"Ship to: {self.inputs.ship_to}", f"Deliver by: {self.inputs.delivery_date}",
                             f"Terms: {order['payment_terms']}, {order['incoterms']}, lead time "
                             f"{order['lead_time_days']} days"]),
                ("Lines", [f"{row['bom_line']}. {row['part_number']} {row['description']} "
                           f"{row['mpn'] or ''} x{row['quantity']} @ {row['unit_price']} = {row['line_total']}"
                           for row in po_lines]),
                ("Totals", [f"Subtotal {order['subtotal']:.2f}, tax {order['tax']:.2f}, total {order['total']:.2f} "
                            f"{self.inputs.currency}"]),
                ("Attachments", [f"{row['path']} sha256 {row['sha256'][:16]}..." for row in attachments] or ["None"]),
                ("Status", ["ISSUABLE: approved for production." if self.released else
                            "DRAFT - NOT FOR ISSUE until the release is approved."])], "purchase_order")
            self.files[f"{stem}.pdf"]["supplier"] = order["supplier"]["id"] if supplier else None
            orders.append(order)
        self.documents["purchase_orders"] = orders
        return orders

    # NDA --------------------------------------------------------------------------------------------------------

    def ndas(self):
        name, _ = TEMPLATE_HASHES[self.inputs.nda.kind]
        template = (TEMPLATES / name).read_text(encoding="utf-8").replace("\r\n", "\n")
        rows = []
        for supplier in self.inputs.suppliers:
            shared_kinds = {"cad", "drawing", "work_order", "bom"} if supplier.kind == "printing" else {"bom"}
            shared = [(path, row) for path, row in self.files.items()
                      if row["kind"] in shared_kinds or
                      (row.get("supplier") == supplier.id and row["kind"] == "purchase_order")]
            schedule = "\n".join(f"- {path} (SHA-256 {row['sha256']})" for path, row in sorted(shared))
            fields = {"effective_date": self.inputs.nda.effective_date, "party_a_name": self.inputs.buyer.name,
                      "party_a_address": self.inputs.buyer.address, "party_b_name": supplier.name,
                      "party_b_address": supplier.address, "product_name": self.spec.name,
                      "revision_id": self.revision_id, "term_years": str(self.inputs.nda.term_years),
                      "governing_law": self.inputs.nda.governing_law, "schedule": schedule or "- None"}
            body = re.sub(r"\{\{(\w+)\}\}", lambda match: fields.get(match[1], match[0]), template)
            stem = f"nda/NDA-{supplier.id.upper()}"
            (self.output / "nda").mkdir(parents=True, exist_ok=True)
            (self.output / f"{stem}.md").write_text(body, encoding="utf-8")
            self.record(f"{stem}.md", "nda", supplier.id)
            record = {**self.header("nda", "Non-Disclosure Agreement"), "supplier_id": supplier.id,
                      "template": name, "template_sha256": TEMPLATE_HASHES[self.inputs.nda.kind][1],
                      "fields": fields, "shared_documents": [{"path": path, "sha256": row["sha256"]} for path, row in shared],
                      "body_path": f"{stem}.md"}
            self.write_json(f"{stem}.json", record, "nda")
            self.files[f"{stem}.json"]["supplier"] = supplier.id
            self.render_pdf(f"{stem}.pdf", "Non-Disclosure Agreement", [("Agreement", body.splitlines())], "nda")
            self.files[f"{stem}.pdf"]["supplier"] = supplier.id
            rows.append(record)
        self.documents["ndas"] = rows
        return rows

    # Rendering --------------------------------------------------------------------------------------------------

    def confidence(self, tests, physical_required):
        """Write the release confidence report (JSON and PDF) and return it."""
        from .confidence import assess
        report = assess(self.spec.model_dump(mode="json"), self.manifest, tests, physical_required, self.physical,
                        self.approval, self.inputs.purpose, self.released)
        self.write_json("release/confidence.json", {**self.header("confidence", "Release confidence"), **report},
                        "confidence")
        sections = [("Confidence", [f"{report['level']} ({report['score']:g} of 100). {report['summary']}"])]
        if report["blockers"]:
            sections.append(("Blocking problems", [f"- {row}" for row in report["blockers"]]))
        sections.append(("Evidence", [f"{row['title']}: {row['points']:g} of {row['weight']} points, {row['status']}. "
                                      f"{row['detail']}" for row in report["areas"]]))
        if report["next_steps"]:
            sections.append(("Before production", [f"- {row}" for row in report["next_steps"]]))
        sections.append(("Basis", [report["basis"]]))
        self.render_pdf("release/confidence.pdf", "Release confidence", sections, "confidence")
        return report

    def render_pdf(self, relative, title, sections, kind):
        import textwrap
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib import pyplot as plt
        from matplotlib.backends.backend_pdf import PdfPages
        path = self.output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [(line, 9, "normal") for line in textwrap.wrap(self.spec.name, 90)] + [("", 9, "normal")]
        for heading, body in sections:
            lines.append((heading, 11, "bold"))
            for text in body:
                for wrapped in textwrap.wrap(str(text), 90) or [""]:
                    lines.append((wrapped, 9, "normal"))
            lines.append(("", 9, "normal"))
        metadata = {"Title": title, "Subject": f"revision {self.revision_id} release {self.release_id}",
                    "Creator": "Craftors production", "Keywords": f"{self.revision_id} {self.release_id}"}
        with PdfPages(path, metadata=metadata) as pdf:
            page_size = 49
            pages = math.ceil(len(lines) / page_size)
            for page, start in enumerate(range(0, len(lines), page_size), 1):
                figure = plt.figure(figsize=(8.27, 11.69))
                figure.text(0.07, 0.957, title, fontsize=15, fontweight="bold")
                figure.text(0.07, 0.932, f"{self.document_status} | {self.today}", fontsize=9, fontweight="bold")
                figure.text(0.07, 0.913, f"Revision {self.revision_id} | Package {self.release_id}", fontsize=8)
                figure.text(0.93, 0.037, f"{page} / {pages}", fontsize=8, ha="right")
                y = 0.882
                for text, size, weight in lines[start:start + page_size]:
                    figure.text(0.07, y, text, fontsize=size, fontweight=weight, family="DejaVu Sans", parse_math=False)
                    y -= 0.015 if size == 9 else 0.02
                pdf.savefig(figure)
                plt.close(figure)
        self.record(relative, kind)


def price_text(value, currency):
    return "price missing" if value is None else f"{value:.2f} {currency}"


def csv_cell(value):
    if value is None:
        return ""
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        text = "'" + text
    return '"' + text.replace('"', '""') + '"' if any(c in text for c in ',"\n') else text


def criteria_text(criteria):
    return "; ".join(f"{key.replace('_', ' ')} {value}" for key, value in criteria.items())


def feature_edges(mesh, angle=25):
    """Sharp edges and outline of a mesh as vertex index pairs."""
    sharp = mesh.face_adjacency_angles > math.radians(angle)
    return mesh.face_adjacency_edges[sharp]


def project(mesh, edges, view):
    axes = {"front": (0, 2), "top": (0, 1), "right": (1, 2)}[view]
    points = mesh.vertices[:, axes]
    return [(points[a], points[b]) for a, b in edges]


def draw_sheet(path, mesh, edges, sheet):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.collections import LineCollection
    figure = plt.figure(figsize=(16.54, 11.69))  # A3 landscape
    figure.text(0.05, 0.965, sheet["status"], fontsize=11, fontweight="bold")
    low, high = mesh.bounds
    layout = {"top": (0.05, 0.52, 0.4, 0.4), "front": (0.05, 0.08, 0.4, 0.4), "right": (0.48, 0.08, 0.25, 0.4)}
    for view, box in layout.items():
        axis = figure.add_axes(box)
        axis.add_collection(LineCollection(project(mesh, edges, view), linewidths=0.4, colors="black"))
        axis.set_aspect("equal")
        axis.autoscale()
        axis.set_title(view.capitalize(), fontsize=9)
        axis.tick_params(labelsize=6)
        if view == "front":
            gap = max(2, 0.06 * (high[2] - low[2]))
            width = next(row for row in sheet["dimensions"] if row["id"].endswith("-overall-x"))
            for x in (low[0], high[0]):
                axis.plot([x, x], [low[2], low[2] - gap * 1.15], color="black", linewidth=0.45)
            axis.set_ylim(bottom=low[2] - gap * 2.3)
            axis.annotate("", xy=(low[0], low[2] - gap), xytext=(high[0], low[2] - gap),
                          arrowprops={"arrowstyle": "<->", "lw": 0.6})
            axis.text((low[0] + high[0]) / 2, low[2] - gap * 1.85, f"{width['nominal']:g} ±{width['tolerance']:g}",
                      ha="center", va="center", fontsize=7)
        if view == "top":
            for index, row in enumerate((row for row in sheet["dimensions"] if "location_mm" in row), 1):
                axis.annotate(str(index), xy=row["location_mm"], xytext=(5, 5), textcoords="offset points", fontsize=7)
    iso = figure.add_axes((0.48, 0.52, 0.25, 0.4), projection="3d")
    iso.add_collection3d(__import__("mpl_toolkits.mplot3d.art3d", fromlist=["Line3DCollection"]).Line3DCollection(
        [(mesh.vertices[a], mesh.vertices[b]) for a, b in edges], linewidths=0.3, colors="black"))
    iso.set_xlim(low[0], high[0]); iso.set_ylim(low[1], high[1]); iso.set_zlim(low[2], high[2])
    iso.set_box_aspect(np.maximum(high - low, 1e-3))
    iso.set_axis_off()
    iso.set_title("Isometric", fontsize=9)
    table = figure.add_axes((0.75, 0.3, 0.23, 0.65))
    table.axis("off")
    rows = [f"{'*' if row['critical'] else ' '} {row['label'][:42]:42} {row['nominal']:>8.3f} ±{row['tolerance']:.3f}"
            for row in sheet["dimensions"]]
    table_heading = "Dimensions (mm, * = critical, inspect)"
    if len(rows) > 38:
        table_heading += "\nSee continuation sheets for all dimensions."
    table.text(0, 1, table_heading + "\n\n" + "\n".join(rows[:38]), va="top", family="monospace", fontsize=6.5)
    block = figure.add_axes((0.75, 0.04, 0.23, 0.22))
    block.axis("off")
    block.add_patch(plt.Rectangle((0, 0), 1, 1, fill=False, lw=1))
    title = sheet["title_block"]
    import textwrap
    block.text(0.03, 0.95, "\n".join(textwrap.fill(f"{key.replace('_', ' ').upper()}: {value}", 58,
                                                   subsequent_indent="  ") for key, value in title.items()),
               va="top", fontsize=6.5, family="monospace")
    metadata = {"Title": f"Drawing {title['part_number']}", "Subject": f"revision {sheet['revision_id']} release "
                f"{sheet['release_id']}", "Keywords": f"{sheet['revision_id']} {sheet['release_id']}"}
    with PdfPages(path, metadata=metadata) as pdf:
        pdf.savefig(figure)
        if len(rows) > 38 or any(len(row["label"]) > 42 for row in sheet["dimensions"]):
            full_rows = [f"{'*' if row['critical'] else ' '} {row['label']}  {row['nominal']:g} ±{row['tolerance']:g}"
                         for row in sheet["dimensions"]]
            for start in range(0, len(full_rows), 55):
                continuation = plt.figure(figsize=(16.54, 11.69))
                continuation.text(0.05, 0.965, f"{title['part_number']} | {sheet['status']} | {sheet['revision_id']}",
                                  fontsize=11, fontweight="bold")
                continuation.text(0.05, 0.93, "Dimensions (mm, * = critical, inspect)\n\n"
                                  + "\n".join(full_rows[start:start + 55]), va="top", family="monospace",
                                  fontsize=8, parse_math=False)
                pdf.savefig(continuation)
                plt.close(continuation)
    plt.close(figure)


def build_release(request):
    """Generate every document, then run every document test. Returns the file index and test results."""
    from .production_tests import run_tests
    release = Release(request)
    if release.output.exists():
        shutil.rmtree(release.output)
    release.output.mkdir(parents=True)
    release.cad()
    if not release.first_article:
        bom = release.bom()
    drawings = release.drawings()
    if release.first_article:
        release.first_article_order(drawings)
    else:
        release.work_order(bom, drawings)
        release.purchase_orders(bom)
    release.ndas()
    checksums = {path: row["sha256"] for path, row in sorted(release.files.items())}
    (release.output / "checksums.json").write_text(json.dumps(checksums, indent=2), encoding="utf-8")
    tests = run_tests(release)
    physical_required = [{"id": row["id"], "characteristic": row["characteristic"], "method": row["method"],
                          "acceptance": row["acceptance"], "sample_size": row["sample_size"],
                          "destructive": row["destructive"]}
                         for row in release.documents["work_order"]["inspection_plan"] if not release.first_article]
    confidence = release.confidence(tests, physical_required)
    # The confidence report is written after the document tests it summarizes, then joins the checksums.
    checksums = {path: row["sha256"] for path, row in sorted(release.files.items())}
    (release.output / "checksums.json").write_text(json.dumps(checksums, indent=2), encoding="utf-8")
    documents = [{"path": path, **row} for path, row in sorted(release.files.items())]
    return {"documents": documents, "tests": tests, "physical_required": physical_required, "confidence": confidence}
