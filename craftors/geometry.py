"""Versioned CadQuery compiler. This module runs in the engineering subprocess."""
import hashlib
import json
import math
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import cadquery as cq
import numpy as np
import trimesh
from cadquery import exporters
from trimesh.transformations import euler_matrix

from .catalog import CATALOG, M3_SHANK, bom, wiring_findings
from .schema import PrintSettings, ProductSpec

ENGINE = "cadquery-2.7.0-craftors-17"
BASE_COLORS = {"stand": "#68c5b9", "base": "#468e87", "lid": "#8ec7bd", "tray": "#86aaa5", "custom": "#69baaf", "import": "#9eafbb",
               "device_case": "#e3876b", "device": "#2b3138"}
MATERIAL_COLORS = {"PLA": "#80c4b9", "PETG": "#629b97", "ABS": "#8a9ca3", "TPU": "#b98770", "Aluminum": "#b4bec5",
                   "Carbon Fiber": "#2a2d31"}
DENSITY = {"PLA": 1.24, "PETG": 1.27, "ABS": 1.04, "TPU": 1.21, "Aluminum": 2.70, "Carbon Fiber": 1.55}
Y_UP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)
FORMATS = ("step", "stl", "glb", "obj", "3mf", "dxf")


def box(w, d, h):
    return cq.Workplane("XY").box(w, d, h, centered=(True, True, False))


def rounded(w, d, h, r):
    return box(w, d, h).edges("|Z").fillet(r)


def shape_feature(feature):
    w, d, h = feature.dimensions
    plane = cq.Workplane("XY")
    op = feature.operation
    if op in {"box", "cutout"}:
        shape = box(w, d, h)
    elif op in {"cylinder", "hole", "boss", "pattern"}:
        shape = plane.circle(feature.radius).extrude(h)
    elif op == "sphere":
        shape = plane.sphere(feature.radius)
    elif op == "cone":
        shape = plane.newObject([cq.Solid.makeCone(feature.radius, w / 2, h)])
    elif op in {"extrude", "revolve"}:
        if len(feature.profile) < 3:
            raise ValueError("A closed sketch needs at least three profile points.")
        if op == "extrude":
            shape = plane.polyline(feature.profile).close().extrude(feature.amount)
        else:
            shape = cq.Workplane("XZ").polyline(feature.profile).close().revolve(feature.angle, (0, 0), (0, 1))
    else:
        raise ValueError(f"{op} requires an existing solid.")
    if feature.direction == "x":
        shape = shape.rotate((0, 0, 0), (0, 1, 0), 90)
    elif feature.direction == "y":
        shape = shape.rotate((0, 0, 0), (1, 0, 0), -90)
    return shape.translate(feature.at)


def apply_features(solid, features, on_feature=None):
    for feature in features:
        op = feature.operation
        if op in {"fillet", "chamfer", "shell"}:
            if solid is None:
                raise ValueError(f"{op} requires an existing solid.")
            if op == "shell":
                solid = solid.faces(">Z").shell(-feature.amount)
            elif op == "fillet":
                solid = solid.edges("|Z").fillet(feature.amount)
            else:
                solid = solid.edges("|Z").chamfer(feature.amount)
            if on_feature:
                on_feature(solid, feature)
            continue
        target = shape_feature(feature)
        if op == "pattern":
            original = target
            for i in range(1, feature.copies):
                delta = feature.pitch * i
                target = target.union(original.translate((delta, 0, 0) if feature.axis == "x" else (0, delta, 0)))
        if solid is None:
            if feature.combine != "union" or op in {"hole", "cutout"}:
                raise ValueError("Start a component with a solid before cutting it.")
            solid = target
        elif op in {"hole", "cutout"} or feature.combine == "difference":
            before = solid.val().Volume()
            solid = solid.cut(target)
            if abs(before - solid.val().Volume()) < 1e-6:
                raise ValueError("Cut does not intersect the part. Move it into the solid, or pick another face or offset.")
        elif feature.combine == "intersection":
            solid = solid.intersect(target)
        else:
            solid = solid.union(target)
        if on_feature:
            on_feature(solid, feature)
    return solid


def parameters(spec):
    return {p.key: p.value for p in spec.parameters}


def placement(spec, part):
    sizes = parameters(spec)
    if part.shape == "lid":
        return (part.position[0], part.position[1], sizes["height"] + part.position[2])
    if part.catalog_id == "m3-screw" and part.id.startswith("screw-") and part.id[-1:] in "1234":
        # Default screw placements follow resizing while allowing manual offsets.
        from .designs import PARAMETERS
        original = {p[0]: p[2] for p in PARAMETERS.get(spec.family, [])}
        if original and len(part.id) == 7:
            xsign = -1 if part.id[-1] in "13" else 1
            ysign = -1 if part.id[-1] in "12" else 1
            # Templates store z = height - 5.4; any difference is a manual offset. The head seats on the lid's top
            # face (height + wall) for every wall thickness.
            offset = part.position[2] - (original["height"] - 5.4)
            return (part.position[0] + xsign * (sizes["width"]-original["width"]) / 2,
                    part.position[1] + ysign * (sizes["depth"]-original["depth"]) / 2,
                    sizes["height"] + sizes["wall"] - M3_SHANK + offset)
    return part.position


def enclosure_part(spec, part, w, d, h, t):
    radius = 7.5
    corners = [(sx * (w/2-8), sy * (d/2-8)) for sx in (-1, 1) for sy in (-1, 1)]
    if h < t * 3:
        raise ValueError("Height must exceed three wall thicknesses so the enclosure has usable space.")
    if part.shape == "lid":
        lid = rounded(w, d, t, radius)
        ring_outer = rounded(w - 2*t - 0.6, d - 2*t - 0.6, 2.2, max(1, radius-t-0.3))
        ring_inner = rounded(w - 2*t - 2.6, d - 2*t - 2.6, 3, max(0.5, radius-t-1.3)).translate((0, 0, -0.1))
        ring = ring_outer.cut(ring_inner)
        for x, y in corners:  # The corner bosses rise to the rim, so the locating ring stops short of them.
            ring = ring.cut(cq.Workplane("XY").circle(4.3 + 0.4).extrude(4).translate((x, y, -0.5)))
        lid = lid.union(ring.translate((0, 0, -2.15)))
        if spec.gasket:
            # A 1.6 x 1.0 mm groove for a 1.8 mm cord gasket, outside the locating ring. Compression ~45 %.
            outer = rounded(w - 2*t + 3.2, d - 2*t + 3.2, 1.0, max(1, radius-t+1.6))
            inner = rounded(w - 2*t, d - 2*t, 1.2, max(0.5, radius-t)).translate((0, 0, -0.1))
            if w - 2*t + 3.2 < w - 1.0:
                lid = lid.cut(outer.cut(inner).translate((0, 0, -0.001)))
        for x, y in corners:
            lid = lid.cut(cq.Workplane("XY").circle(1.65).extrude(t + 4).translate((x, y, -3)))
        if spec.ventilation:
            for x in range(-3, 4):
                for y in (-d*0.17, d*0.17):
                    slot = cq.Workplane("XY").slot2D(d*0.25, 2.4, 90).extrude(t+2).translate((x*w*0.07,y,-1))
                    lid = lid.cut(slot)
        return lid
    cavity = rounded(w-2*t, d-2*t, h+1, max(0.6, radius-t)).translate((0, 0, t))
    base = rounded(w, d, h, radius).cut(cavity)
    if spec.mounts:
        # Corner bosses reach the rim so the lid clamps down on them and the screw bites the full 5.4 mm.
        boss_points = [(x, y, h, 4.3) for x,y in corners]
        for hw in spec.graph.components:
            for mx, my in CATALOG.get(hw.catalog_id, {}).get("mounting_points", ()):
                angle = math.radians(hw.rotation[2])
                x = hw.position[0] + mx * math.cos(angle) - my * math.sin(angle)
                y = hw.position[1] + mx * math.sin(angle) + my * math.cos(angle)
                if abs(x) + 3 < w/2 - t and abs(y) + 3 < d/2 - t and hw.position[2] > t:
                    boss_points.append((x, y, hw.position[2], 3))
        for x, y, top, r in boss_points:
            boss = cq.Workplane("XY").circle(r).circle(1.3).extrude(top - t + 0.12).translate((x,y,t-0.12))
            base = base.union(boss)
    from .electronics import world_ports
    for port in world_ports(spec):
        if port["direction"] is None:
            continue
        dx, dy = port["direction"]
        x, y, z = port["at"]
        wall_x, wall_y = w / 2, d / 2
        # Only ports that face a wall within reach of it get an opening.
        reach = (wall_x - abs(x)) if dx else (wall_y - abs(y))
        if reach > t + 3 or (dx and dx * x < 0) or (dy and dy * y < 0):
            continue
        sw, sh = port["size"]
        margin = 1.0 + spec.fabrication.xy_tolerance
        if dx:
            cut = rounded(t * 4, sw + 2 * margin, sh + 2 * margin, min(1.2, (sh + 2 * margin) / 2 - 0.05))
            base = base.cut(cut.translate((dx * wall_x, y, z - (sh + 2 * margin) / 2)))
        else:
            cut = rounded(sw + 2 * margin, t * 4, sh + 2 * margin, min(1.2, (sh + 2 * margin) / 2 - 0.05))
            base = base.cut(cut.translate((x, dy * wall_y, z - (sh + 2 * margin) / 2)))
    if spec.connector_side != "none":
        side = 1 if spec.connector_side == "right" else -1
        base = base.cut(rounded(t*3, 16, 8, 1).translate((side*w/2, 0, max(t+1, h*0.30))))
    return base


def stand_profile(d, h, t, angle=None):
    """Rest and brace outlines in the YZ plane (mm). The rest's front face leans back at `angle` degrees from
    the platform. Without an angle the legacy fixed profile is kept so older revisions compile unchanged."""
    if angle is None:
        rest = [(d*0.15, 2), (d*0.40, h), (d*0.40-t, h), (d*0.15-t, 2)]
        rest = [(y - d*0.24, z) for y, z in rest]
        return rest, [(-d*.10, t-1), (d*.36, t-1), (d*.14, h*.83)]
    run = (h - 2) / math.tan(math.radians(angle))
    bottom = -d*0.09
    top = bottom + run
    if top > d*0.5 - 2:
        raise ValueError(f"A {angle:g}° rest needs a depth of at least {stand_depth(h, angle):.0f} mm.")
    rest = [(bottom, 2), (top, h), (top - t, h), (bottom - t, 2)]
    apex = bottom + 0.83*(top - bottom) - t/2
    return rest, [(-d*.10, t-1), (min(d*0.5 - 2, max(d*.36, top)), t-1), (apex, 2 + 0.83*(h - 2))]


def stand_depth(h, angle):
    """Smallest platform depth that keeps a rest of this height and angle over the platform."""
    return ((h - 2) / math.tan(math.radians(angle)) + 2) / 0.59


def compile_solid(spec, part, upload_dir, on_feature=None):
    p = parameters(spec)
    w, d, h = (p.get("width", part.dimensions[0]), p.get("depth", part.dimensions[1]), p.get("height", part.dimensions[2]))
    t = p.get("wall", 3)
    if part.shape == "stand":
        profile, brace = stand_profile(d, h, t, p.get("angle"))
        platform = rounded(w, d, t, 5)
        rest = cq.Workplane("YZ").polyline(profile).close().extrude(w-8).translate((-(w-8)/2, 0, 0))
        lip = rounded(w-8, t*1.3, min(h*0.16, 17), t*0.45).translate((0, -d*0.26, t-1))
        braces = cq.Workplane("YZ").polyline(brace).close().extrude(t)
        body = platform.union(rest).union(lip)
        for x in (-w*.34, w*.34):
            body = body.union(braces.translate((x-t/2, 0, 0)))
    elif part.shape in {"base", "lid"}:
        if part.shape == "lid" and not all(key in p for key in ("width", "depth", "height", "wall")):
            raise ValueError("A lid requires enclosure parameters. Start with an enclosure template.")
        body = enclosure_part(spec, part, w, d, h, t)
    elif part.shape == "tray":
        if h <= 2*t or min(w,d) <= 4*t:
            raise ValueError("Increase tray dimensions or reduce wall thickness.")
        body = rounded(w,d,h,6).cut(rounded(w-2*t,d-2*t,h, max(1,6-t)).translate((0,0,t)))
        for x in (-w/6,w/6):
            body = body.union(box(t,d-2*t+0.2,h-t-2).translate((x,0,t-0.1)))
    elif part.shape == "hardware":
        w, d, h = part.dimensions
        if part.catalog_id == "m3-screw":
            # M3 x 8 pan head (ISO 7045): 3 mm shank with a chamfered tip, 5.6 mm head with a rounded crown and a
            # cross recess. The thread is cosmetic in CAD (plain 3 mm major diameter); the display model draws it.
            shank, head = M3_SHANK, max(1.6, h - M3_SHANK)
            body = cq.Workplane("XY").circle(1.5).extrude(shank + 0.2).faces("<Z").chamfer(0.3)
            crown = cq.Workplane("XY").circle(w/2).extrude(head).faces(">Z").edges().fillet(head * 0.45)
            body = body.union(crown.translate((0, 0, shank)))
            for size in ((2.9, 0.6), (0.6, 2.9)):
                body = body.cut(box(size[0], size[1], 1.4).translate((0, 0, shank + head - 1.3)))
        elif part.catalog_id == "bearing":
            body = cq.Workplane("XY").circle(w/2).circle(w*0.182).extrude(h)
        elif part.catalog_id in {"pcb", "pi-board"}:
            board_h = 1.7 if part.catalog_id == "pi-board" else h
            body = rounded(w,d,board_h,1.5)
            for x,y in CATALOG[part.catalog_id]["mounting_points"]:
                body = body.cut(cq.Workplane("XY").circle(1.4).extrude(board_h+2).translate((x,y,-1)))
            if part.catalog_id == "pi-board":
                body = body.union(box(w*.24, d*.68, h-board_h+.1).translate((w*.35,0,board_h-.1)))
        elif CATALOG.get(part.catalog_id, {}).get("ports") is not None:
            from .electronics import module_solid
            body = module_solid(cq, part)
        else:
            body = rounded(w,d,h,min(w,d)*.14)
    elif part.shape in {"device_case", "device"}:
        from .fitted import case_body, device_body
        body = (case_body if part.shape == "device_case" else device_body)(part.case)
    elif part.shape == "import":
        source = upload_dir / part.source
        if not source.is_file():
            raise ValueError("The imported source file is missing.")
        if part.source.endswith(".step"):
            body = cq.importers.importStep(str(source))
        else:
            return None
    else:
        body = None
    body = apply_features(body, part.features, on_feature)
    if body is None:
        raise ValueError(f"{part.name} did not produce a solid.")
    solids = [solid for value in body.vals() for solid in value.Solids()]
    if not solids or any(not solid.isValid() or solid.Volume() <= .001 for solid in solids):
        raise ValueError(f"{part.name} has invalid or empty solid geometry.")
    return solids[0] if len(solids) == 1 else cq.Compound.makeCompound(solids)


def mesh_for(solid, source, tolerance=0.12, angle=0.16):
    if solid is None:
        model = trimesh.load(source, force="mesh", file_type=source.suffix.lstrip("."))
    else:
        vertices, faces = solid.tessellate(tolerance, angle)
        model = trimesh.Trimesh(vertices=[v.toTuple() for v in vertices], faces=faces, process=True)
    model.update_faces(model.nondegenerate_faces())
    model.remove_unreferenced_vertices()
    if not len(model.faces) or len(model.faces) > 500000 or not np.isfinite(model.vertices).all():
        raise ValueError("Geometry must contain 1–500,000 finite, non-degenerate triangles.")
    if np.max(np.abs(model.vertices)) > 10000:
        raise ValueError("Geometry exceeds the supported 10,000 mm coordinate bound.")
    return model


def transform(position, rotation):
    matrix = euler_matrix(*np.radians(rotation), axes="sxyz")
    matrix[:3,3] = position
    return matrix


def placed_solid(solid, position, rotation):
    for axis, angle in zip(((1,0,0),(0,1,0),(0,0,1)), rotation):
        if angle:
            solid = solid.rotate((0,0,0),axis,angle)
    return solid.translate(position)


def write_3mf(path, items):
    models = []
    build = []
    for index, mesh in enumerate(items, 1):
        vertices = "".join(f'<vertex x="{x:.6f}" y="{y:.6f}" z="{z:.6f}"/>' for x,y,z in mesh.vertices)
        faces = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a,b,c in mesh.faces)
        models.append(f'<object id="{index}" type="model"><mesh><vertices>{vertices}</vertices><triangles>{faces}</triangles></mesh></object>')
        build.append(f'<item objectid="{index}"/>')
    content_types = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    model = ('<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             f'<resources>{"".join(models)}</resources><build>{"".join(build)}</build></model>')
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("3D/3dmodel.model", model)


def export_glb(path, meshes):
    scene = trimesh.Scene()
    for key, mesh in meshes:
        visual = mesh.copy()
        visual.apply_transform(Y_UP)
        visual.apply_scale(0.001)
        scene.add_geometry(visual, node_name=key, geom_name=key)
    path.write_bytes(scene.export(file_type="glb"))


def statistics(mesh, material, settings):
    pose = mesh.copy()
    pose.apply_transform(transform((0,0,0), settings.orientation))
    adjacency = np.bincount(pose.edges_unique_inverse)
    downside = pose.face_normals[:, 2] < -0.70710678
    above_plate = pose.triangles_center[:, 2] > pose.bounds[0, 2] + settings.layer * 1.5
    overhang = float(pose.area_faces[downside & above_plate].sum() / max(pose.area, 1) * 100)
    volume = abs(float(pose.volume)) if pose.is_volume else None
    fit = all(float(a) <= b for a, b in zip(pose.extents, settings.bed))
    # A first-order skin volume cap. Overlapping shells and printer behavior are not modeled.
    skin = min(pose.area * settings.wall, volume) if volume is not None else None
    estimate = skin + (volume - skin) * settings.infill / 100 if skin is not None else None
    density = DENSITY.get(material)
    return {"bounds": [round(float(x), 3) for x in pose.extents], "bed_fit": fit,
            "volume_mm3": round(volume, 2) if volume is not None else None,
            "solid_mass_g": round(volume * density / 1000, 2) if density and volume is not None else None,
            "material_g": round(estimate * density / 1000, 2) if density and estimate is not None else None,
            "overhang_pct": round(overhang, 2), "watertight": bool(pose.is_watertight),
            "non_manifold_edges": int((adjacency > 2).sum()), "open_edges": int((adjacency == 1).sum()),
            "triangles": int(len(pose.faces)), "tolerance_mm": 0.3 if settings.nozzle <= 0.4 else round(settings.nozzle * 0.75, 2)}


def artifact_mesh(path):
    return trimesh.load(path, force="mesh", file_type="stl")


def print_part(path, settings, destination=None, fmt=None):
    mesh = artifact_mesh(path)
    findings = statistics(mesh, settings.material, settings)
    if destination:
        mesh.apply_transform(transform((0,0,0), settings.orientation))
        mesh.apply_translation((0, 0, -mesh.bounds[0,2]))
        if fmt == "3mf":
            write_3mf(destination, [mesh])
        else:
            Path(destination).write_bytes(mesh.export(file_type="stl"))
    return findings


def part_color(part):
    default_material = "PETG" if part.shape in {"base", "lid"} else "PLA"
    return part.color or CATALOG.get(part.catalog_id, {}).get("color") or (
        BASE_COLORS[part.shape] if part.material == default_material else MATERIAL_COLORS.get(part.material, "#8aa8aa"))


def make_assets(solid, mesh, part, target):
    color = part_color(part)
    mesh.visual = trimesh.visual.ColorVisuals(mesh, vertex_colors=np.tile(color_rgba(color), (len(mesh.vertices), 1)))
    target.mkdir(parents=True, exist_ok=True)
    mesh.export(target / "model.stl")
    mesh.export(target / "model.obj")
    write_3mf(target / "model.3mf", [mesh])
    export_glb(target / "model.glb", [(part.id, mesh)])
    if solid is not None:
        exporters.export(solid, str(target / "model.step"))
        planar = [face for face in solid.Faces() if face.geomType() == "PLANE" and face.normalAt().z > 0.999]
        if planar:
            highest = max(planar, key=lambda face: face.Center().z)
            wires = [wire.translate((0,0,-highest.Center().z)) for wire in highest.Wires()]
            exporters.exportDXF(cq.Workplane("XY").newObject(wires), str(target / "model.dxf"))
    return color


def hardware_visual(part, target):
    """Write the display-only model (visual.glb) and record the part's local pin anchors. See visuals.py."""
    from . import visuals
    model = visuals.build(part.catalog_id, part.dimensions)
    if model:
        export_glb(target / "visual.glb", model.meshes())
    return {"visual": model is not None, "anchors": visuals.anchors(part.catalog_id, part.dimensions)}


def placed_anchors(anchors, position, rotation):
    """Pin anchors in assembly coordinates, posed exactly like the part's mesh."""
    matrix = transform(position, rotation)
    placed = {}
    for name, points in anchors.items():
        placed[name] = [{"p": [round(float(v), 3) for v in trimesh.transform_points([point["p"]], matrix)[0]],
                         "d": [round(float(v), 4) for v in matrix[:3, :3] @ np.asarray(point["d"], dtype=float)]}
                        for point in points]
    return placed


def color_rgba(hex_color):
    return [int(hex_color[i:i+2], 16) for i in (1,3,5)] + [255]


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def feature_action(feature):
    if feature.operation in {"hole", "cutout"} or feature.combine == "difference":
        return "Cut opening"
    return {"box": "Build solid", "fillet": "Round edges", "chamfer": "Bevel edges",
            "shell": "Hollow part", "extrude": "Extrude profile", "revolve": "Revolve profile"}.get(
                feature.operation, feature.operation.capitalize())


class DraftFrames:
    """Publish real kernel geometry only, with a bounded budget for intermediate features."""
    def __init__(self, directory):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.index = {"frames": []}
        self.intermediates = 0
        self.write_index()

    def write_index(self):
        pending = self.directory / "frames.tmp"
        pending.write_text(json.dumps(self.index), encoding="utf-8")
        pending.replace(self.directory / "frames.json")

    def feature(self, body, feature, part, pose):
        if self.intermediates >= 12:
            return
        try:
            solids = [solid for value in body.vals() for solid in value.Solids()]
            if solids:
                # Tessellate a copy so a coarse preview cannot persist on the exported solid.
                shape = solids[0] if len(solids) == 1 else cq.Compound.makeCompound(solids)
                mesh = mesh_for(shape.copy(mesh=False), None, tolerance=0.32, angle=0.30)
                self.emit(part, pose, mesh, feature_action(feature))
                self.intermediates += 1
        except (ValueError, RuntimeError, OSError):
            pass

    def emit(self, part, pose, mesh, action, asset=None):
        if len(mesh.faces) > 100_000:
            return
        frame = len(self.index["frames"]) + 1
        target = self.directory / f"{frame}.glb"
        if asset:
            import shutil
            shutil.copyfile(asset, target)
        else:
            export_glb(target, [(part.id, mesh)])
        placed = mesh.copy()
        placed.apply_transform(transform(pose, part.rotation))
        self.record(action, {
                "id": part.id, "name": part.name, "color": part_color(part), "position": pose, "rotation": part.rotation,
                "stats": {"bounds": placed.extents.round(4).tolist()}, "world_bounds": placed.bounds.round(4).tolist(),
        })

    def record(self, action, part, removed=False):
        self.index["frames"].append({
            "sequence": len(self.index["frames"]) + 1, "action": action, "part": part, "removed": removed,
        })
        try:
            self.write_index()
        except OSError:
            self.index["frames"].pop()


def compile_design(spec, output, uploads, cache, previous, draft_path=None):
    output.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    manifest = {"engine": ENGINE, "components": [], "exports": [], "checks": wiring_findings(spec), "bom": bom(spec)}
    assembled_meshes, assembled_solids = [], []
    solids_by_id, stats_by_id = {}, {}
    collision_candidates = []
    previous_parts = {part["id"]: part for part in previous.get("components", [])}
    t = parameters(spec).get("wall")
    placed_hardware = []
    triangle_count = 0
    try:
        draft = DraftFrames(draft_path) if draft_path else None
    except OSError:
        draft = None
    if draft:
        for key in sorted(previous_parts.keys() - {part.id for part in spec.graph.components}):
            before = previous_parts[key]
            draft.record("Removed part", {field: before[field] for field in ("id", "name", "position", "rotation", "color", "stats")},
                         removed=True)
    for part in spec.graph.components:
        definition = part.model_dump(exclude={"position", "rotation", "name", "dependencies"})
        key = digest([ENGINE, definition, parameters(spec) if part.shape in {"stand", "base", "lid", "tray"} else {},
                      [spec.mounts, spec.ventilation, spec.connector_side,
                       [(p.catalog_id, p.position, p.rotation) for p in spec.graph.components if p.catalog_id]]
                      + [spec.fabrication.xy_tolerance]
                      if part.shape == "base" else [spec.ventilation, spec.gasket] if part.shape == "lid" else []])
        assets = cache / key
        state = assets / "part.json"
        pose = placement(spec, part)
        prior = previous_parts.get(part.id, {})
        changed = (prior.get("artifact_key") != key or list(pose) != prior.get("position")
                   or list(part.rotation) != prior.get("rotation") or part.name != prior.get("name"))
        on_feature = None
        if state.is_file():
            local = json.loads(state.read_text(encoding="utf-8"))
            local_mesh = artifact_mesh(assets / "model.stl")
            local_mesh.visual = trimesh.visual.ColorVisuals(
                local_mesh, vertex_colors=np.tile(color_rgba(local["color"]), (len(local_mesh.vertices), 1)))
            solid = cq.importers.importStep(str(assets / "model.step")).val() if "step" in local["formats"] else None
        else:
            if draft and changed and len(part.features) > 1:
                def on_feature(body, feature):
                    if feature is not part.features[-1]:
                        draft.feature(body, feature, part, pose)
            solid = compile_solid(spec, part, uploads, on_feature)
            local_mesh = mesh_for(solid, uploads / part.source if part.source else None)
            color = make_assets(solid, local_mesh, part, assets)
            local = {"formats": [fmt for fmt in FORMATS if (assets / f"model.{fmt}").is_file()],
                     "stats": statistics(local_mesh, part.material, PrintSettings(material=part.material)), "color": color}
            if part.shape == "hardware" and part.catalog_id:
                local.update(hardware_visual(part, assets))
            temporary = assets / "part.tmp"
            temporary.write_text(json.dumps(local), encoding="utf-8")
            temporary.replace(state)
        if draft and changed:
            try:
                action = feature_action(part.features[-1]) if on_feature else "Edited part" if prior else "Added part"
                draft.emit(part, pose, local_mesh, action, assets / "model.glb")
            except OSError:
                pass
        stats_by_id[part.id] = local["stats"]
        triangle_count += len(local_mesh.faces)
        if triangle_count > 1_000_000:
            raise ValueError("The assembly exceeds one million triangles. Simplify imported parts before adding them.")
        posed = local_mesh.copy()
        posed.apply_transform(transform(pose, part.rotation))
        assembled_meshes.append((part.id, posed))
        if solid is not None:
            placed = placed_solid(solid, pose, part.rotation)
            assembled_solids.append(placed)
            solids_by_id[part.id] = placed
            if part.catalog_id != "m3-screw":
                collision_candidates.append((part.id, placed, posed.bounds))
        if part.shape == "hardware" and part.catalog_id != "m3-screw":
            placed_hardware.append((part, posed))
        if part.printable and not local["stats"]["watertight"]:
            manifest["checks"].append({"severity": "warning", "message": f"{part.name} mesh is not watertight."})
        if part.printable and local["stats"]["non_manifold_edges"]:
            manifest["checks"].append({"severity": "warning", "message": f"{part.name} has non-manifold edges."})
        if local.get("anchors"):
            local = {**local, "pins": placed_anchors(local["anchors"], pose, part.rotation)}
        manifest["components"].append({"id": part.id, "name": part.name, "position": pose, "rotation": part.rotation,
                                       "world_bounds": posed.bounds.round(4).tolist(),
                                       "artifact_key": key, "reused": previous_parts.get(part.id, {}).get("artifact_key") == key,
                                       **local})
    dimensions = parameters(spec)
    housing = next((part for part in spec.graph.components if part.shape == "base"), None)
    if placed_hardware and housing and spec.family in {"pi", "sensor", "enclosure"}:
        inverse = np.linalg.inv(transform(placement(spec, housing), housing.rotation))
        inside = np.array([[-dimensions["width"]/2+t,-dimensions["depth"]/2+t,t],
                           [dimensions["width"]/2-t,dimensions["depth"]/2-t,dimensions["height"]-2.2]])
        for part, posed in placed_hardware:
            vertices = trimesh.transform_points(posed.vertices, inverse)
            if np.any(vertices.min(axis=0) < inside[0] - 0.01) or np.any(vertices.max(axis=0) > inside[1] + 0.01):
                manifest["checks"].append({"severity": "warning", "message": f"{part.name} extends beyond the enclosure's rectangular clearance envelope."})
    for i, (a, first_mesh) in enumerate(placed_hardware):
        first = first_mesh.bounds
        for b, second_mesh in placed_hardware[i+1:]:
            second = second_mesh.bounds
            if np.all(np.minimum(first[1],second[1])-np.maximum(first[0],second[0]) > 0.1):
                manifest["checks"].append({"severity": "warning", "message": f"Clearance overlap between {a.name} and {b.name} (bounding boxes)."})
    if assembled_meshes:
        export_glb(output / "assembly.glb", assembled_meshes)
        merged = trimesh.util.concatenate([mesh for _, mesh in assembled_meshes])
        merged.export(output / "assembly.stl")
        merged.export(output / "assembly.obj")
        write_3mf(output / "assembly.3mf", [mesh for _, mesh in assembled_meshes])
        if len(assembled_solids) == len(assembled_meshes):
            exporters.export(cq.Compound.makeCompound(assembled_solids), str(output / "assembly.step"))
        manifest["exports"] = [fmt for fmt in FORMATS if (output / f"assembly.{fmt}").is_file()]
    collisions = []
    measured, failed = 0, 0
    for index, (first_id, first_solid, first_bounds) in enumerate(collision_candidates):
        for second_id, second_solid, second_bounds in collision_candidates[index + 1:]:
            if not np.all(np.minimum(first_bounds[1], second_bounds[1]) - np.maximum(first_bounds[0], second_bounds[0]) > .01):
                continue
            if measured >= 128:
                failed += 1
                continue
            measured += 1
            try:
                intersection = first_solid.intersect(second_solid)
                overlap = sum(abs(solid.Volume()) for solid in intersection.Solids())
            except Exception:
                failed += 1
                continue
            if overlap > .001:
                collisions.append({"parts": [first_id, second_id], "volume_mm3": round(overlap, 6)})
    from .openings import cap_checks, floating_parts
    manifest["geometry_evidence"] = {"solid_count": len(assembled_solids), "collisions": collisions,
                                    "intersection_checks": measured, "unverified_intersections": failed,
                                    "floating": floating_parts(spec, solids_by_id), "caps": cap_checks(spec, solids_by_id)}
    if spec.engineering.system:
        from .system import system_geometry
        manifest["geometry_evidence"]["system"] = system_geometry(spec, solids_by_id)
    if spec.engineering.verification_tests:
        from .fitted import run_tests
        manifest["verification"] = run_tests(spec, solids_by_id, stats_by_id)
    manifest["checks"].insert(0, {"severity": "info", "message": f"{len(assembled_solids)} solid CAD parts compiled. Clearance checks use bounding envelopes."})
    return manifest


def main():
    import sys
    try:
        request_path = Path(sys.argv[1])
        request = json.loads(request_path.read_text(encoding="utf-8"))
        # Docker adds process-level limits. A finite wall-clock timeout also applies on Windows. A firmware build
        # runs the PlatformIO toolchain under its own wall-clock timeout, and the toolchain's files exceed 120 MB.
        if os.name == "posix" and request.get("action") != "build":
            import resource
            resource.setrlimit(resource.RLIMIT_CPU, (90, 95))
            resource.setrlimit(resource.RLIMIT_FSIZE, (120_000_000, 120_000_000))
        if request.get("action") == "print":
            result = print_part(Path(request["source"]), PrintSettings.model_validate(request["settings"]),
                                request.get("destination"), request.get("format"))
        elif request.get("action") == "production":
            from .production import build_release
            result = build_release(request)
        elif request.get("action") == "build":
            from .firmware import build_product
            result = build_product(ProductSpec.model_validate(request["spec"]), Path(request["output"]))
        else:
            result = compile_design(ProductSpec.model_validate(request["spec"]), request_path.parent,
                                    Path(request["uploads"]), Path(request["cache"]), request["previous"],
                                    Path(request["draft"]) if request.get("draft") else None)
        (request_path.parent / "result.json").write_text(json.dumps(result), encoding="utf-8")
    except Exception as error:
        print(json.dumps({"error": str(error).strip()[:900] or "The kernel rejected the operation."}))
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()

