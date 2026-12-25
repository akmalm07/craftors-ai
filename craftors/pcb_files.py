"""Files for a routed carrier board: KiCad project, Gerbers, drills, placement, cable list and previews.

Gerber (RS-274X) and Excellon files are written directly, then read back by a separate parser that rebuilds the
nets from copper and drills alone. When kicad-cli is installed, KiCad's own ERC and DRC run on the generated project.
Fabrication files are withheld whenever any check fails. Without KiCad its checks are UNKNOWN, never PASS.
"""
import csv
from io import StringIO
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from uuid import NAMESPACE_URL, uuid5
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import pcb

OFFSET = 100.0  # Board origin on the KiCad sheet. KiCad's Y axis points down.
MASK_GROW = 0.05
SILK_W = 0.15
FAB_FILES = {"F_Cu.gtl": "Copper,L1,Top", "B_Cu.gbl": "Copper,L2,Bot", "F_Mask.gts": "Soldermask,Top",
             "B_Mask.gbs": "Soldermask,Bot", "F_Silkscreen.gto": "Legend,Top", "Edge_Cuts.gm1": "Profile,NP"}

# A single-stroke font on a 4 x 6 grid. Each glyph is a list of polylines written as "xy" digit pairs.
GLYPHS = {
    "A": "00 04 26 44 40|02 42", "B": "00 06 36 45 44 33 03|33 42 41 30 00", "C": "45 36 16 05 01 10 30 41",
    "D": "00 06 26 44 42 20 00", "E": "46 06 00 40|03 33", "F": "46 06 00|03 33", "G": "45 36 16 05 01 10 30 41 43 23",
    "H": "00 06|40 46|03 43", "I": "10 30|20 26|16 36", "J": "36 31 20 10 01", "K": "00 06|46 02|13 40", "L": "06 00 40",
    "M": "00 06 23 46 40", "N": "00 06 40 46", "O": "10 01 05 16 36 45 41 30 10", "P": "00 06 36 45 44 33 03",
    "Q": "10 01 05 16 36 45 41 30 10|22 40", "R": "00 06 36 45 44 33 03|23 40", "S": "45 36 16 05 04 13 33 42 41 30 10 01",
    "T": "06 46|26 20", "U": "06 01 10 30 41 46", "V": "06 20 46", "W": "06 10 23 30 46", "X": "00 46|06 40",
    "Y": "06 23 46|23 20", "Z": "06 46 00 40", "0": "10 01 05 16 36 45 41 30 10|01 45", "1": "15 26 20|10 30",
    "2": "05 16 36 45 44 00 40", "3": "05 16 36 45 44 33 42 41 30 10 01|33 13", "4": "30 36 02 42",
    "5": "46 06 03 33 42 41 30 10 01", "6": "45 36 16 05 01 10 30 41 42 33 03", "7": "06 46 10",
    "8": "13 04 05 16 36 45 44 33 13 02 01 10 30 41 42 33", "9": "43 13 04 05 16 36 45 41 30 10 01",
    "+": "03 43|21 25", "-": "03 43", ".": "20 21", "/": "00 46", " ": "",
}


def strokes(text, x, y, height=0.9):
    """Polylines for centered text."""
    unit = height / 6
    left = x - (len(text) * 5.5 - 1.5) * unit / 2
    lines = []
    for index, char in enumerate(text.upper()):
        for line in filter(None, GLYPHS.get(char, "").split("|")):
            lines.append([(round(left + (index * 5.5 + int(p[0])) * unit, 4), round(y + (int(p[1]) - 3) * unit, 4))
                          for p in line.split()])
    return lines


def legend(routed):
    """Silkscreen text as (text, x, y, height) and outlines as polylines."""
    texts, lines = [], []
    for item in routed["footprints"]:
        x, y = item["at"]
        w, d = item["body"]
        if item["kind"] == "transistor":
            w = 2 * max(abs(pad["x"] - x) + pad["size"] / 2 + 0.25 for pad in item["pads"])  # Clear of the pads.
        lines.append([(x - w / 2, y - d / 2), (x + w / 2, y - d / 2), (x + w / 2, y + d / 2), (x - w / 2, y + d / 2),
                      (x - w / 2, y - d / 2)])
        if item["part"] == "controller":
            texts.append((item["ref"], item["pads"][0]["x"] - 3.0, y, 1.0))
        elif item["kind"] == "header":
            out = math.copysign(1, y)
            for pad in item["pads"]:
                texts.append((pcb.LABELS.get(pad["name"], pad["name"].upper()), pad["x"], y + out * 1.95, 0.75))
            room = int((w + pcb.PITCH) / (0.75 * 5.5 / 6))
            title = f"{item['ref']} {item['title']}"
            texts.append((title if len(title) <= room else item["title"][:room], x, y + out * 3.05, 0.75))
        elif item["kind"] == "transistor":
            texts.append((f"{item['ref']} {item['value']}", x, y + 2.8, 0.8))
            for pad in item["pads"]:
                texts.append((pad["name"], pad["x"], y - 2.8, 0.7))
            lines.append([(x - w / 2 + 0.3, y - d / 2 + 0.3), (x + w / 2 - 0.3, y - d / 2 + 0.3)])  # Flat side.
        elif item["kind"] == "capacitor":
            texts.append(("+", item["pads"][0]["x"] - 2.6, y, 1.0))
            texts.append((item["ref"], x + w / 2 + 1.0, y, 0.75))
        else:
            texts.append((f"{item['ref']} {item['value']}", x, y + 1.95, 0.8))
            if item["kind"] == "diode":  # The band marks the cathode, pad 1.
                lines.append([(x - w / 2 + 0.8, y - d / 2), (x - w / 2 + 0.8, y + d / 2)])
    texts += [("ANT", -24.5, 0.0, 1.2), ("USB", 26.0, 0.0, 1.2), ("DEVKITC V4 ONLY", -10.0, 0.0, 1.0)]
    return texts, lines


# Gerber and Excellon --------------------------------------------------------------------------------------------

def coordinate(x, y):
    return f"X{round((x + OFFSET) * 1e6)}Y{round((y + OFFSET) * 1e6)}"


def gerber(function, flashes=(), draws=()):
    """flashes: (shape, size, x, y) with shape C or R. draws: (width, points)."""
    apertures = {}
    for shape, size, *_ in flashes:
        apertures.setdefault((shape, round(size, 4)), len(apertures) + 10)
    for width, _ in draws:
        apertures.setdefault(("C", round(width, 4)), len(apertures) + 10)
    lines = ["%TF.GenerationSoftware,Craftors,carrier,1*%", f"%TF.FileFunction,{function}*%", "%TF.FilePolarity,Positive*%",
             "%FSLAX46Y46*%", "%MOMM*%", "%LPD*%", "G01*"]
    for (shape, size), code in apertures.items():
        lines.append(f"%ADD{code}{shape},{size:.4f}{f'X{size:.4f}' if shape == 'R' else ''}*%")
    for (shape, size), code in apertures.items():
        lines.append(f"D{code}*")
        lines += [f"{coordinate(x, y)}D03*" for s, z, x, y in flashes if (s, round(z, 4)) == (shape, size)]
        if shape == "C":
            for width, points in draws:
                if round(width, 4) == size:
                    lines.append(f"{coordinate(*points[0])}D02*")
                    lines += [f"{coordinate(*p)}D01*" for p in points[1:]]
    return "\n".join([*lines, "M02*", ""])


def excellon(holes):
    """holes: (diameter, x, y)."""
    sizes = sorted({round(d, 3) for d, _, _ in holes})
    lines = ["M48", "FMAT,2", "METRIC,TZ", *[f"T{i}C{d:.3f}" for i, d in enumerate(sizes, 1)], "%", "G90", "G05"]
    for i, size in enumerate(sizes, 1):
        lines.append(f"T{i}")
        lines += [f"X{x + OFFSET:.4f}Y{y + OFFSET:.4f}" for d, x, y in sorted(holes) if round(d, 3) == size]
    return "\n".join([*lines, "T0", "M30", ""])


def fabrication(routed):
    """File name -> text for the fabricator."""
    pads = [pad for item in routed["footprints"] for pad in item["pads"]]
    shape = lambda pad: "R" if pad["square"] else "C"
    copper = [(shape(p), p["size"], p["x"], p["y"]) for p in pads] + [("C", pcb.VIA_D, v["x"], v["y"]) for v in routed["vias"]]
    mask = [(shape(p), p["size"] + 2 * MASK_GROW, p["x"], p["y"]) for p in pads] + \
        [("C", pcb.HOLE_D + 2 * MASK_GROW, x, y) for x, y in routed["holes"]]
    tracks = [[(s["width"], [s["a"], s["b"]]) for s in routed["segments"] if s["layer"] == layer] for layer in (0, 1)]
    texts, lines = legend(routed)
    silk = [(SILK_W, line) for line in lines] + [(SILK_W, line) for text in texts for line in strokes(*text)]
    outline = [tuple(p) for p in routed["outline"]]
    data = {"F_Cu.gtl": (copper, tracks[0]), "B_Cu.gbl": (copper, tracks[1]), "F_Mask.gts": (mask, ()),
            "B_Mask.gbs": (mask, ()), "F_Silkscreen.gto": ((), silk),
            "Edge_Cuts.gm1": ((), [(0.1, [*outline, outline[0]])])}
    files = {f"carrier-{name}": gerber(FAB_FILES[name], *rows) for name, rows in data.items()}
    files["carrier-PTH.drl"] = excellon([(p["drill"], p["x"], p["y"]) for p in pads] +
                                        [(pcb.VIA_DRILL, v["x"], v["y"]) for v in routed["vias"]])
    files["carrier-NPTH.drl"] = excellon([(pcb.HOLE_D, x, y) for x, y in routed["holes"]])
    return files


def read_gerber(text):
    """Copper shapes from a Gerber file: (core points, radius). Reads only what gerber() may legally emit."""
    apertures, shapes = {}, []
    current, position = None, None
    for command in re.findall(r"%([^%]*)%|([^*%\n]+)\*", text):
        extended, plain = command
        if match := re.match(r"ADD(\d+)([CR]),([\d.]+)", extended):
            apertures[match[1]] = (match[2], float(match[3]))
        elif match := re.fullmatch(r"D(\d\d+)", plain):
            current = apertures[match[1]]
        elif match := re.fullmatch(r"X(-?\d+)Y(-?\d+)D0([123])", plain):
            point = (int(match[1]) / 1e6 - OFFSET, int(match[2]) / 1e6 - OFFSET)
            kind, size = current
            if match[3] == "3":
                r, (x, y) = size / 2, point
                shapes.append(([point], r) if kind == "C" else ([(x - r, y - r), (x + r, y - r), (x + r, y + r), (x - r, y + r)], 0.0))
            elif match[3] == "1":
                shapes.append(([position, point], size / 2))
            position = point
    return shapes


def read_drill(text):
    tools, holes, current = {}, [], None
    for line in text.splitlines():
        if match := re.fullmatch(r"T(\d+)C([\d.]+)", line):
            tools[match[1]] = float(match[2])
        elif match := re.fullmatch(r"T(\d+)", line):
            current = tools.get(match[1])
        elif match := re.fullmatch(r"X([\d.-]+)Y([\d.-]+)", line):
            holes.append((current, float(match[1]) - OFFSET, float(match[2]) - OFFSET))
    return holes


def files_check(routed, files):
    """Rebuild the nets from the exported copper and drill files and compare them with the design."""
    copper = [("", (layer,), core, radius, "") for layer, name in enumerate(("F_Cu.gtl", "B_Cu.gbl"))
              for core, radius in read_gerber(files[f"carrier-{name}"])]
    plated = read_drill(files["carrier-PTH.drl"])
    copper += [("", (0, 1), [(x, y)], d / 2, "drill") for d, x, y in plated]
    joined = pcb.groups(copper)
    found = {}
    for index, shape in enumerate(copper):
        if shape[4] == "drill":
            found[tuple(round(v, 2) for v in shape[2][0])] = joined[index]
    problems, owner = [], {}
    nets = {}
    for item in routed["footprints"]:
        for pad in item["pads"]:
            group = found.get((round(pad["x"], 2), round(pad["y"], 2)))
            name = pad["net"] or f"{item['ref']}.{pad['number']} (unused)"
            if group is None:
                problems.append(f"{item['ref']}.{pad['number']} has no plated hole")
                continue
            nets.setdefault(name, set()).add(group)
            if owner.setdefault(group, name) != name:
                problems.append(f"{owner[group]} and {name} are shorted")
    problems += [f"{name} is split" for name, pieces in nets.items() if len(pieces) > 1]
    outline = [points for points, _ in read_gerber(files["carrier-Edge_Cuts.gm1"])]
    if len(outline) != len(routed["outline"]) or any(a[1] != b[0] for a, b in zip(outline, outline[1:] + outline[:1])):
        problems.append("the board outline is not closed")
    return {"code": "PCB_FILES_MATCH", "status": "FAIL" if problems else "PASS",
            "message": "; ".join(dict.fromkeys(problems)) + "." if problems else
            f"Nets rebuilt from the Gerber and drill files alone match the design ({len(plated)} plated holes, closed outline).",
            "actual": len(problems), "expected": 0, "artifact": "electronics/pcb/fabrication.zip",
            "evidence": "A separate parser reads the exported files and joins touching copper through plated holes."}


# KiCad ----------------------------------------------------------------------------------------------------------

def uid(*parts):
    return str(uuid5(NAMESPACE_URL, "craftors-carrier/" + "/".join(str(p) for p in parts)))


def quote(text):
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def pad_net(item, pad):
    """KiCad's own name for a pad that is deliberately left open."""
    return pad["net"] or f"unconnected-({item['ref']}-{pad['name']}-Pad{pad['number']})"


def symbol_name(item):
    return f"{item['kind'].capitalize()}_{len(item['pads'])}_{item['ref']}"


def footprint_name(item):
    return f"{item['kind'].capitalize()}_{len(item['pads'])}_P{pcb.LANDS[item['kind']].get('pitch', pcb.PITCH):.2f}mm"


SCHEMATIC_COLUMNS = (60.96, 139.7, 218.44, 297.18, 375.92)


def schematic_layout(routed):
    """Symbol positions on an A2 sheet: controller headers first, then the module headers and board parts."""
    column, y, rows = 0, 35.56, []
    for item in routed["footprints"]:
        height = (len(item["pads"]) + 3) * 2.54
        if y + height > 200:
            column, y = column + 1, 35.56
        rows.append((item, SCHEMATIC_COLUMNS[column], y))
        y += height + 5.08
    return rows


def kicad_schematic(routed, name):
    root = uid(name, "root")
    font = "(effects (font (size 1.27 1.27)))"
    library, body = [], []
    for item, x, y in schematic_layout(routed):
        pins = item["pads"]
        symbol = symbol_name(item)
        bottom = -(len(pins) - 0.5) * 2.54
        library.append(
            f'(symbol {quote("craftors:" + symbol)} (pin_names (offset 1.016)) (exclude_from_sim no) (in_bom yes) (on_board yes)\n'
            f'(property "Reference" {quote(re.sub(r"[0-9]+$", "", item["ref"]))} (at 0 3.81 0) {font})\n'
            f'(property "Value" {quote(item["value"])} (at 0 {bottom - 2.54:.2f} 0) {font})\n'
            f'(property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'(property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'(symbol {quote(symbol + "_0_1")} (rectangle (start -2.54 1.27) (end 10.16 {bottom:.2f}) '
            f'(stroke (width 0.254) (type default)) (fill (type background))))\n'
            f'(symbol {quote(symbol + "_1_1")}\n' + "\n".join(
                f'(pin passive line (at -5.08 {-i * 2.54:.2f} 0) (length 2.54) (name {quote(pad["name"])} {font}) '
                f'(number {quote(pad["number"])} {font}))' for i, pad in enumerate(pins)) + "))")
        body.append(
            f'(symbol (lib_id {quote("craftors:" + symbol)}) (at {x:.2f} {y:.2f} 0) (unit 1) (exclude_from_sim no) '
            f'(in_bom yes) (on_board yes) (dnp no) (uuid {quote(uid(name, item["ref"]))})\n'
            f'(property "Reference" {quote(item["ref"])} (at {x + 3.81:.2f} {y - 3.81:.2f} 0) {font})\n'
            f'(property "Value" {quote(item["value"])} (at {x + 3.81:.2f} {y - bottom + 2.54:.2f} 0) {font})\n'
            f'(property "Footprint" {quote("craftors:" + footprint_name(item))} (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'(property "Datasheet" "" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n' + "\n".join(
                f'(pin {quote(pad["number"])} (uuid {quote(uid(name, item["ref"], "pin", pad["number"]))}))' for pad in pins) +
            f'\n(instances (project {quote(name)} (path {quote("/" + root)} (reference {quote(item["ref"])}) (unit 1)))))')
        for i, pad in enumerate(pins):
            px, py = x - 5.08, y + i * 2.54
            key = uid(name, item["ref"], "end", pad["number"])
            if pad["net"]:
                body.append(f'(global_label {quote(pad["net"])} (shape passive) (at {px:.2f} {py:.2f} 180) '
                            f'(effects (font (size 1.27 1.27)) (justify right)) (uuid {quote(key)}))')
            else:
                body.append(f'(no_connect (at {px:.2f} {py:.2f}) (uuid {quote(key)}))')
    return "\n".join([f'(kicad_sch (version 20231120) (generator "craftors") (generator_version "8.0") (uuid {quote(root)}) (paper "A2")',
                      f'(title_block (title {quote(name)}) (comment 1 "Generated from the engineering specification"))',
                      "(lib_symbols", *library, ")", *body, '(sheet_instances (path "/" (page "1"))))', ""])


def kicad_board(routed, name):
    nets = sorted({pad_net(item, pad) for item in routed["footprints"] for pad in item["pads"]})
    number = {net: i for i, net in enumerate(nets, 1)}
    kx, ky = (lambda x: f"{OFFSET + x:.4f}"), (lambda y: f"{OFFSET - y:.4f}")
    layers = [(0, "F.Cu", "signal"), (31, "B.Cu", "signal"), (36, "B.SilkS", "user"), (37, "F.SilkS", "user"),
              (38, "B.Mask", "user"), (39, "F.Mask", "user"), (44, "Edge.Cuts", "user"), (46, "B.CrtYd", "user"),
              (47, "F.CrtYd", "user"), (48, "B.Fab", "user"), (49, "F.Fab", "user")]
    out = ['(kicad_pcb (version 20240108) (generator "craftors") (generator_version "8.0")', "(general (thickness 1.6) (legacy_teardrops no))",
           '(paper "A4")', "(layers " + " ".join(f'({i} "{layer}" {kind})' for i, layer, kind in layers) + ")",
           f"(setup (pad_to_mask_clearance {MASK_GROW}))", '(net 0 "")', *[f"(net {i} {quote(net)})" for net, i in number.items()]]
    text = "(effects (font (size 1 1) (thickness 0.15)))"
    for item in routed["footprints"]:
        x, y = item["at"]
        w, d = item["body"][0] / 2, item["body"][1] / 2
        rows = [f'(footprint {quote("craftors:" + footprint_name(item))} (layer "F.Cu") (uuid {quote(uid(name, item["ref"], "fp"))}) (at {kx(x)} {ky(y)})',
                f'(property "Reference" {quote(item["ref"])} (at 0 0 0) (layer "F.Fab") (uuid {quote(uid(name, item["ref"], "r"))}) {text})',
                f'(property "Value" {quote(item["value"])} (at 0 0 0) (layer "F.Fab") (uuid {quote(uid(name, item["ref"], "v"))}) {text})',
                f'(path {quote("/" + uid(name, item["ref"]))}) (sheetname "Root") (sheetfile {quote(name + ".kicad_sch")}) (attr through_hole)']
        for layer, grow, width in (("F.CrtYd", 0.0, 0.05), ("F.Fab", 0.0, 0.1)):
            rows.append(f'(fp_rect (start {-w - grow:.3f} {-d - grow:.3f}) (end {w + grow:.3f} {d + grow:.3f}) (stroke (width {width}) '
                        f'(type solid)) (fill none) (layer "{layer}") (uuid {quote(uid(name, item["ref"], layer))}))')
        for pad in item["pads"]:
            net = pad_net(item, pad)
            rows.append(f'(pad {quote(pad["number"])} thru_hole {"rect" if pad["square"] else "circle"} (at {pad["x"] - x:.4f} {y - pad["y"]:.4f}) '
                        f'(size {pad["size"]} {pad["size"]}) (drill {pad["drill"]}) (layers "*.Cu" "*.Mask") (remove_unused_layers no) '
                        f'(net {number[net]} {quote(net)}) (pinfunction {quote(pad["name"])}) (pintype "passive") '
                        f'(uuid {quote(uid(name, item["ref"], "pad", pad["number"]))}))')
        out.append("\n".join(rows) + ")")
    for i, (x, y) in enumerate(routed["holes"], 1):
        out.append(f'(footprint "craftors:MountingHole_3.2mm" (layer "F.Cu") (uuid {quote(uid(name, "H", i))}) (at {kx(x)} {ky(y)})\n'
                   f'(property "Reference" "H{i}" (at 0 0 0) (layer "F.Fab") (uuid {quote(uid(name, "H", i, "r"))}) {text})\n'
                   f'(property "Value" "M3" (at 0 0 0) (layer "F.Fab") (uuid {quote(uid(name, "H", i, "v"))}) {text})\n'
                   f'(attr board_only exclude_from_pos_files exclude_from_bom)\n'
                   f'(pad "" np_thru_hole circle (at 0 0) (size {pcb.HOLE_D} {pcb.HOLE_D}) (drill {pcb.HOLE_D}) (layers "*.Cu" "*.Mask") '
                   f'(uuid {quote(uid(name, "H", i, "pad"))})))')
    for i, seg in enumerate(routed["segments"]):
        out.append(f'(segment (start {kx(seg["a"][0])} {ky(seg["a"][1])}) (end {kx(seg["b"][0])} {ky(seg["b"][1])}) (width {seg["width"]}) '
                   f'(layer "{("F.Cu", "B.Cu")[seg["layer"]]}") (net {number[seg["net"]]}) (uuid {quote(uid(name, "seg", i))}))')
    for i, via in enumerate(routed["vias"]):
        out.append(f'(via (at {kx(via["x"])} {ky(via["y"])}) (size {pcb.VIA_D}) (drill {pcb.VIA_DRILL}) (layers "F.Cu" "B.Cu") '
                   f'(net {number[via["net"]]}) (uuid {quote(uid(name, "via", i))}))')
    line = lambda a, b, width, layer, key: (f'(gr_line (start {kx(a[0])} {ky(a[1])}) (end {kx(b[0])} {ky(b[1])}) (stroke (width {width}) '
                                            f'(type solid)) (layer "{layer}") (uuid {quote(uid(name, *key))}))')
    for i, (a, b) in enumerate(pcb.edges(routed["outline"])):
        out.append(line(a, b, 0.1, "Edge.Cuts", ("edge", i)))
    texts, lines = legend(routed)
    drawn = lines + [stroke for row in texts for stroke in strokes(*row)]
    for i, points in enumerate(drawn):
        out += [line(a, b, SILK_W, "F.SilkS", ("silk", i, j)) for j, (a, b) in enumerate(zip(points, points[1:]))]
    return "\n".join([*out, ")", ""])


PARITY = ("net_conflict", "missing_footprint", "extra_footprint", "duplicate_footprints", "footprint_symbol_mismatch")


def kicad_project(name):
    return json.dumps({
        "board": {"design_settings": {"rules": {
            "min_clearance": pcb.CLEARANCE, "min_copper_edge_clearance": pcb.EDGE_CLEARANCE, "min_track_width": pcb.SIGNAL_W,
            "min_via_diameter": pcb.VIA_D, "min_through_hole_diameter": 0.3, "min_hole_to_hole": pcb.HOLE_SPACING,
            "min_via_annular_width": 0.15},
            # A board that differs from its schematic is an error. Parts are embedded, so no library is configured.
            "rule_severities": {**{kind: "error" for kind in PARITY}, "lib_footprint_issues": "ignore"}}},
        "erc": {"rule_severities": {"lib_symbol_issues": "ignore", "footprint_link_issues": "ignore"}},
        "meta": {"filename": f"{name}.kicad_pro", "version": 1},
        "net_settings": {"classes": [{"name": "Default", "clearance": pcb.CLEARANCE, "track_width": pcb.SIGNAL_W,
                                       "via_diameter": pcb.VIA_D, "via_drill": pcb.VIA_DRILL, "wire_width": 6, "bus_width": 12}],
                         "meta": {"version": 3}},
        "sheets": [[uid(name, "root"), "Root"]]}, indent=2)


def kicad_cli():
    """The installed kicad-cli, or None. CRAFTORS_KICAD_CLI overrides the search."""
    override = os.environ.get("CRAFTORS_KICAD_CLI")
    if override is not None:
        return override if override and Path(override).is_file() else None
    found = shutil.which("kicad-cli")
    if found:
        return found
    # The Windows installer uses Program Files for everyone or the local app data folder for one user.
    roots = [Path(base) / tail for base, tail in ((os.environ.get("PROGRAMFILES"), "KiCad"),
                                                  (os.environ.get("LOCALAPPDATA"), "Programs/KiCad")) if base]
    versions = [path for root in roots for path in root.glob("*/bin/kicad-cli.exe")]
    number = lambda path: [int(part) if part.isdigit() else 0 for part in path.parent.parent.name.split(".")]
    return str(max(versions, key=number)) if versions else None


def kicad_checks(folder, name):
    """KiCad's ERC and DRC on the generated project."""
    cli = kicad_cli()
    rows = []
    for code, label, args in (
            ("PCB_KICAD_ERC", "electrical rule check", ["sch", "erc", f"{name}.kicad_sch"]),
            ("PCB_KICAD_DRC", "design rule check", ["pcb", "drc", "--schematic-parity", f"{name}.kicad_pcb"])):
        artifact = f"electronics/pcb/{code[4:].lower().replace('_', '-')}.json"
        if not cli:
            rows.append({"code": code, "status": "UNKNOWN", "message": f"KiCad's {label} did not run: kicad-cli is not "
                         "installed on the server. Open the project in KiCad and run it before ordering boards."})
            continue
        report = folder / Path(artifact).name
        report.unlink(missing_ok=True)
        # The report path comes before the input file, which must stay the last argument.
        command = [cli, *args[:-1], "--severity-error", "--severity-warning", "--format", "json", "--output", str(report), args[-1]]
        env = {key: value for key, value in os.environ.items() if key.upper() in {
            "PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "LANG"}}
        done = None
        try:
            done = subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True, errors="replace", timeout=90)
            data = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, subprocess.TimeoutExpired, ValueError) as error:
            detail = (done.stderr or done.stdout).strip()[-200:] if done else type(error).__name__
            rows.append({"code": code, "status": "FAIL", "message": f"KiCad could not complete the {label}: {detail or error}"})
            continue
        found = [row for sheet in data.get("sheets", []) for row in sheet.get("violations", [])]
        for key in ("violations", "unconnected_items"):
            found += data.get(key, [])
        # KiCad rates some differences between board and schematic as warnings; none are acceptable here.
        parity = data.get("schematic_parity", [])
        warnings = sum(row.get("severity") != "error" for row in found)
        found = [row for row in found if row.get("severity") == "error"] + parity
        kinds = sorted({row.get("type", "unknown") for row in found})
        rows.append({"code": code, "status": "FAIL" if found else "PASS", "actual": len(found), "expected": 0,
                     "artifact": artifact, "message": f"KiCad {data.get('kicad_version', '')} {label}: " +
                     (f"{len(found)} errors ({', '.join(kinds)})" if found else "no errors") + (f", {warnings} warnings." if warnings else ".")})
    return rows


# Previews -------------------------------------------------------------------------------------------------------

def board_svg(routed):
    """Both copper layers seen from the component side."""
    w, h = pcb.X_MAX - pcb.X_MIN, 2 * routed["half"]
    point = lambda p: f"{p[0]:.3f},{-p[1]:.3f}"
    line = lambda points, width, color: (f'<polyline points="{" ".join(point(p) for p in points)}" fill="none" stroke="{color}" '
                                                   f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>')
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{pcb.X_MIN - 2} {-h / 2 - 2} {w + 4} {h + 4}" role="img" '
           'aria-label="Routed carrier board, component side">',
           f'<polygon points="{" ".join(point(p) for p in routed["outline"])}" fill="#12402f" stroke="#c9d6cf" stroke-width="0.2"/>']
    for layer, color in ((1, "#5b8def"), (0, "#e2694f")):
        out += [line([s["a"], s["b"]], s["width"], color) for s in routed["segments"] if s["layer"] == layer]
    out += [f'<circle cx="{v["x"]:.3f}" cy="{-v["y"]:.3f}" r="{pcb.VIA_D / 2}" fill="#b9c2c9"/>' for v in routed["vias"]]
    for item in routed["footprints"]:
        for pad in item["pads"]:
            r = pad["size"] / 2
            title = f"<title>{escape(item['ref'])}.{pad['number']} {escape(pad['name'])}: {escape(pad['net'] or 'not connected')}</title>"
            out.append((f'<rect x="{pad["x"] - r:.3f}" y="{-pad["y"] - r:.3f}" width="{2 * r}" height="{2 * r}" fill="#d9b65a">{title}</rect>'
                        if pad["square"] else f'<circle cx="{pad["x"]:.3f}" cy="{-pad["y"]:.3f}" r="{r}" fill="#d9b65a">{title}</circle>') +
                       f'<circle cx="{pad["x"]:.3f}" cy="{-pad["y"]:.3f}" r="{pad["drill"] / 2}" fill="#10151a" pointer-events="none"/>')
    out += [f'<circle cx="{x}" cy="{-y}" r="{pcb.HOLE_D / 2}" fill="#10151a" stroke="#c9d6cf" stroke-width="0.15"/>' for x, y in routed["holes"]]
    texts, lines = legend(routed)
    out += [line(points, SILK_W, "#f4f6f5") for points in lines + [s for row in texts for s in strokes(*row)]]
    return "\n".join([*out, "</svg>", ""])


def schematic_svg(routed):
    rows = schematic_layout(routed)
    right = max(x for _, x, _ in rows) + 35
    bottom = max(y + len(item["pads"]) * 2.54 for item, _, y in rows) + 12
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="15 20 {right - 15:.1f} {bottom - 20:.1f}" role="img" aria-label="Carrier board schematic" '
           'font-family="monospace" font-size="2">', f'<rect x="15" y="20" width="{right - 15:.1f}" height="{bottom - 20:.1f}" fill="#fbfbf8"/>']
    for item, x, y in rows:
        n = len(item["pads"])
        out.append(f'<rect x="{x - 2.54:.2f}" y="{y - 1.8:.2f}" width="24" height="{n * 2.54 + 1:.2f}" fill="#fff8dc" stroke="#7a2e1d" stroke-width="0.25"/>')
        out.append(f'<text x="{x - 2.54:.2f}" y="{y - 2.6:.2f}" font-weight="bold" fill="#14323f">{escape(item["ref"])} {escape(item["value"])}</text>')
        for i, pad in enumerate(item["pads"]):
            py = y + i * 2.54
            out.append(f'<line x1="{x - 5.08:.2f}" y1="{py:.2f}" x2="{x - 2.54:.2f}" y2="{py:.2f}" stroke="#7a2e1d" stroke-width="0.25"/>')
            out.append(f'<text x="{x - 1.6:.2f}" y="{py + 0.7:.2f}" fill="#14323f">{pad["number"]} {escape(pad["name"])}</text>')
            if pad["net"]:
                out.append(f'<text x="{x - 5.8:.2f}" y="{py + 0.7:.2f}" text-anchor="end" fill="#1f4fd1">{escape(pad["net"])}</text>')
            else:
                out.append(f'<path d="M{x - 5.7:.2f} {py - 0.6:.2f}l1.2 1.2m0-1.2l-1.2 1.2" stroke="#68747d" stroke-width="0.25"/>')
    return "\n".join([*out, "</svg>", ""])


# Build ----------------------------------------------------------------------------------------------------------

def table(fields, rows):
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


README = """# Carrier board

Two layers, 1.6 mm FR-4, 1 oz copper, all through-hole. Generated from the same pin map as the firmware.

| File | Use |
|---|---|
| carrier.kicad_pro, .kicad_sch, .kicad_pcb | Editable KiCad 8 project |
| fabrication.zip | Gerbers and drill files to upload to a board fabricator |
| assembly.csv | Reference, value, position and orientation notes of every part |
| cables.csv | Which header pin connects to which module pin |
| schematic.svg, board.svg | Previews |

## Before you order

{kicad}
- Confirm your controller is an Espressif ESP32-DevKitC V4: two 19-pin rows 25.4 mm apart, in the order printed on
  the schematic. Print board.svg at 100 % scale and lay the controller on it.
- Order the smallest quantity first. This design has not been built or measured.

## Before you power it

- With nothing plugged in, check that 3V3, 5V and GND are not shorted to each other.
- Check the polarity of every module cable against cables.csv.
- A PN2222A has its pins in the order emitter, base, collector. The P2N2222A is reversed and does not fit.
"""


def build(plan, folder):
    """Write the board files. Returns (summary, check rows). Fabrication files exist only when nothing failed."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = "carrier"
    try:
        routed = pcb.board(plan)
    except pcb.RoutingError as error:
        return ({"status": "FAIL", "files": []}, [{"code": "PCB_ROUTING", "status": "FAIL", "message": str(error)}])
    fab = fabrication(routed)
    texts = {f"{name}.kicad_sch": kicad_schematic(routed, name), f"{name}.kicad_pcb": kicad_board(routed, name),
             f"{name}.kicad_pro": kicad_project(name), "board.svg": board_svg(routed), "schematic.svg": schematic_svg(routed),
             "board.json": json.dumps(routed, indent=1),
             "assembly.csv": table(["ref", "value", "x_mm", "y_mm", "side", "pin_1", "note"], [
                 {"ref": item["ref"], "value": item["value"], "x_mm": item["at"][0], "y_mm": item["at"][1], "side": "top",
                  "pin_1": item["pads"][0]["name"],
                  "note": {"diode": "Band (cathode) at the square pad", "capacitor": "Plus lead in the square pad",
                           "transistor": "Emitter in the square pad, flat side toward the E B C labels"}.get(item["kind"], "")}
                 for item in sorted(routed["footprints"], key=lambda f: f["height"])]),
             "cables.csv": table(["net", "header", "from", "label", "to"], pcb.cables(plan))}
    for file, text in texts.items():
        (folder / file).write_text(text, encoding="utf-8", newline="\n")
    rows = [*pcb.checks(plan, routed), files_check(routed, fab), *kicad_checks(folder, name)]
    failed = [row for row in rows if row["status"] == "FAIL"]
    archive = folder / "fabrication.zip"
    archive.unlink(missing_ok=True)
    if not failed:
        with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
            for file, text in fab.items():  # A fixed timestamp keeps the archive identical for the same design.
                bundle.writestr(ZipInfo(file, (2026, 1, 1, 0, 0, 0)), text, ZIP_DEFLATED)
    checked = all(row["status"] == "PASS" for row in rows if row["code"].startswith("PCB_KICAD"))
    (folder / "README.md").write_text(README.format(kicad=(
        "- KiCad's electrical and design rule checks ran on this project and reported no errors." if checked else
        "- **KiCad's electrical and design rule checks have not passed on this project.** Open it in KiCad, run both, and "
        "fix any error before you order.")), encoding="utf-8", newline="\n")
    rows.append({"code": "PCB_FIRST_ARTICLE", "status": "PHYSICAL_TEST_REQUIRED",
                 "message": "Build one board: check the controller fits its sockets, test for shorts before power, then "
                            "confirm 3V3 and every module on the bench."})
    summary = {"status": "FAIL" if failed else "PASS", "kicad_checked": checked, "fabrication": not failed,
               "size_mm": [pcb.X_MAX - pcb.X_MIN, 2 * routed["half"]], "layers": 2, "tracks": len(routed["segments"]),
               "vias": len(routed["vias"]), "parts": len(routed["footprints"]), "metrics": pcb.metrics(routed),
               "files": sorted(p.name for p in folder.iterdir() if p.is_file())}
    return summary, rows
