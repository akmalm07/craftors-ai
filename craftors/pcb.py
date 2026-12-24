"""Two-layer carrier boards: circuit, placement, routing and geometric checks.

The carrier replaces the jumper harness and the bus strip of a synthesized product. The ESP32-DevKitC plugs into two
female headers, every off-board module gets a labeled 2.54 mm header, and the pump driver, I2C pull-ups and servo
bulk capacitor are soldered on the board. Everything is through-hole, so the board can be hand assembled.

The circuit is derived from the same plan as the firmware pin map (system.synthesize), so copper and firmware cannot
disagree. Board frame: millimeters, X right, Y up, seen from the component side, origin under the center of the
controller envelope. The controller is mounted turned 180 degrees: its antenna points to -X and its USB port to +X.

The checks here are geometric and use the routed copper itself, not the router's own bookkeeping. They do not
replace KiCad's ERC and DRC, which pcb_files runs when kicad-cli is installed.
"""
from functools import cache
import heapq
import json
import math

import numpy as np

from .catalog import CATALOG
from .visuals import DEVKITC, J2, J3, PITCH

PINOUT = "https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/_images/esp32_devkitC_v4_pinlayout.png"
THICKNESS = 1.6
STACK = 11.0  # Board top to DevKitC underside: 8.5 mm female header plus the DevKitC's 2.5 mm pin spacer.
X_MIN, X_MAX = -33.0, 28.0
ROW_1, ROW_2 = 17.78, 22.86  # Connector rows, clear of the DevKitC's 14 mm half width.
HALF_1, HALF_2 = 22.0, 27.0  # Board half depth for one and two connector rows per side.
EDGE_GAP = 1.0  # Board edge to enclosure wall.
HOLES = ((-29.21, ROW_1), (24.13, -ROW_1), (-29.21, -8.89), (22.86, 7.62))
HOLE_D, HEAD_R = 3.2, 3.2  # M3 clearance hole and the copper keep-out radius of a pan head (5.6 mm) plus play.
BODY = PITCH / 2

CLEARANCE, EDGE_CLEARANCE, HOLE_SPACING = 0.2, 0.5, 0.25
SIGNAL_W, POWER_W = 0.3, 0.6
VIA_D, VIA_DRILL = 0.8, 0.4
GRID = PITCH / 10
POWER_NETS = {"3V3", "VIN_5V", "GND", "PUMP_LOW"}
ONBOARD = {"controller", "power-bus", "pump-driver"}

# Land patterns: lead pitch, drill and pad diameter. Drills leave at least 0.2 mm over the largest lead.
LANDS = {
    "header": {"drill": 1.0, "pad": 1.7, "basis": "0.64 mm square pin, 0.91 mm diagonal"},
    "resistor": {"drill": 0.8, "pad": 1.6, "pitch": 10.16, "basis": "1/4 W axial, 0.6 mm lead"},
    "diode": {"drill": 1.1, "pad": 2.0, "pitch": 10.16, "basis": "DO-41, 0.86 mm maximum lead"},
    "transistor": {"drill": 0.8, "pad": 1.5, "pitch": PITCH, "basis": "TO-92 with leads formed to 2.54 mm"},
    "capacitor": {"drill": 0.8, "pad": 1.6, "pitch": PITCH, "basis": "6.3 mm radial, 2.5 mm lead pitch"},
}
LABELS = {"v3v3": "3V3", "vcc": "VCC", "vin": "VIN", "gnd": "GND", "sda": "SDA", "scl": "SCL", "out": "OUT",
          "signal": "SIG", "positive": "+", "negative": "-", "a": "SIG", "b": "GND"}


class RoutingError(ValueError):
    pass


# Circuit --------------------------------------------------------------------------------------------------------

def pin_nets(plan):
    """Net of every (part, pin) in the plan. Controller supply pins are included."""
    nets = {}
    for row in plan["pins"]:
        nets[(row["part"], row["pin"])] = row["net"]
        nets[("controller", row["controller_pin"])] = row["net"]
    for row in plan["nets"]:
        nets[(row["part"], row["pin"])] = row["net"]
        if "peer" in row:
            nets[(row["peer"], row["peer_pin"])] = row["net"]
    return nets


def short_name(part_id, order):
    """A silkscreen name that fits above a two-pin header."""
    if part_id.startswith("beam-tx-"):
        return f"TX{order['beam-tx'].index(part_id) + 1}"
    if part_id.startswith("beam-rx-"):
        return f"RX{order['beam-rx'].index(part_id) + 1}"
    if part_id.startswith("button-"):
        return f"BTN{part_id.rsplit('-', 1)[1]}"
    return {"display": "DISPLAY", "temperature": "TEMP", "soil": "SOIL", "pump": "PUMP", "servo": "SERVO"}.get(
        part_id, part_id.upper()[:8])


def pin_order(pins):
    """Supply first, ground second, signals after, in catalog order."""
    rank = lambda pin: 0 if pin in {"vcc", "vin", "positive"} else 1 if pin == "gnd" else 2
    return sorted(pins, key=rank)


def outline_points(half, bosses):
    """Board outline, counter-clockwise, with a notch at each corner an enclosure screw boss occupies.

    bosses holds (x, y, radius) in the board frame."""
    corners = []
    for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        x, y = X_MAX if sx > 0 else X_MIN, sy * half
        hit = next(((bx, by, r) for bx, by, r in bosses if bx * sx > 0 and by * sy > 0 and
                    (bx - sx * r) * sx < x * sx and (by - sy * r) * sy < half), None)
        if not hit:
            corners.append((x, y))
            continue
        nx, ny = hit[0] - sx * (hit[2] + 0.4), hit[1] - sy * (hit[2] + 0.4)
        corners += [(x, ny), (nx, ny), (nx, y)]
    # The outline is star-shaped around the origin, so sorting by angle gives a simple polygon.
    return sorted(((round(x, 3), round(y, 3)) for x, y in corners), key=lambda p: math.atan2(p[1], p[0]))


def inside(point, polygon):
    x, y = point
    odd = False
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            odd = not odd
    return odd


def _positions(y, outline):
    """Usable header positions along a row: the 2.54 mm body clears the outline and the mounting screws."""
    spots = []
    x0 = devkit_x(0)
    for k in range(-6, 26):
        x = round(x0 + k * PITCH, 3)
        corners = [(x + dx * (BODY + 0.15), y + dy * (BODY + 0.15)) for dx in (-1, 1) for dy in (-1, 1)]
        label = (x, y + math.copysign(BODY + 2.7, y))
        if not all(inside(p, outline) for p in [*corners, label]):
            continue
        if any(math.hypot(max(abs(x - hx) - BODY, 0), max(abs(y - hy) - BODY, 0)) < HEAD_R + 0.2 for hx, hy in HOLES):
            continue
        spots.append(k)
    return spots


def devkit_x(index):
    """X of a DevKitC header pin (0 at the antenna end) under the 180 degree mounting."""
    end = CATALOG["esp32-devkit"]["dimensions"][0] / 2
    return round(-(end - DEVKITC["module_overhang"] - PITCH / 2) + index * PITCH, 3)


def headers(plan):
    """Off-board parts and the pins their headers carry."""
    nets = pin_nets(plan)
    rows = []
    for row in plan["parts"]:
        if row["id"] in ONBOARD:
            continue
        pins = [(pin, nets[(row["id"], pin)]) for pin in pin_order(CATALOG[row["catalog_id"]]["pins"])
                if (row["id"], pin) in nets]
        rows.append((row["id"], pins))
    return rows


def place(plan, half, bosses=()):
    """Footprints with absolute pads, or None when the headers do not fit this board depth."""
    outline = outline_points(half, bosses)
    nets = pin_nets(plan)
    order = {kind: [row["id"] for row in plan["parts"] if row["id"].startswith(kind + "-")]
             for kind in ("beam-tx", "beam-rx")}
    footprints = []

    def footprint(ref, value, kind, pads, center, body, part=None, title="", height=2.5):
        land = LANDS[kind]
        footprints.append({
            "ref": ref, "value": value, "kind": kind, "part": part, "title": title, "at": [round(v, 3) for v in center],
            "body": [round(v, 3) for v in body], "height": height,
            "pads": [{"number": str(i), "name": name, "net": net, "x": round(x, 3), "y": round(y, 3),
                      "drill": land["drill"], "size": land["pad"], "square": i == 1}
                     for i, (name, net, x, y) in enumerate(pads, 1)]})

    row = DEVKITC["row_spacing"] / 2
    for ref, names, y in (("J2", J2, -row), ("J3", J3, row)):
        pads = [(name, nets.get(("controller", name)), devkit_x(i), y) for i, name in enumerate(names)]
        center = ((pads[0][2] + pads[-1][2]) / 2, y)
        footprint(ref, "DevKitC " + ref, "header", pads, center, (19 * PITCH, PITCH), "controller", ref, 8.5)

    rows = [ROW_1] + ([ROW_2] if half >= HALF_2 else [])
    strips = {(side, y): _positions(side * y, outline) for side in (1, -1) for y in rows}
    x0 = devkit_x(0)

    def allot(count, side):
        """The first free run of positions, on the preferred side when possible, and a gap after it."""
        for s, y in [(side, y) for y in rows] + [(-side, y) for y in rows]:
            free = strips[(s, y)]
            for start in free:
                if all(start + i in free for i in range(count)):
                    strips[(s, y)] = [k for k in free if not start - 1 <= k <= start + count]
                    return start, s * y
        return None

    items = sorted(headers(plan), key=lambda item: -len(item[1]))
    number = 4
    for part_id, pins in items:
        side = -1 if part_id == "display" or part_id.startswith(("button-", "beam-tx-")) else 1
        spot = allot(len(pins), side)
        if not spot:
            return None
        start, y = spot
        pads = [(pin, net, x0 + (start + i) * PITCH, y) for i, (pin, net) in enumerate(pins)]
        center = ((pads[0][2] + pads[-1][2]) / 2, y)
        footprint(f"J{number}", part_id, "header", pads, center, (len(pins) * PITCH, PITCH), part_id,
                  short_name(part_id, order))
        number += 1

    def axial(ref, value, kind, first, second, x, y, title):
        pitch = LANDS[kind]["pitch"]
        footprint(ref, value, kind, [(*first, x, y), (*second, x + pitch, y)], (x + pitch / 2, y),
                  (6.6 if kind == "resistor" else 5.2, 2.5 if kind == "resistor" else 2.7), None, title)

    used = set(nets.values())
    resistor = 1
    if "I2C_SDA" in used:
        for net, y in (("I2C_SCL", 8.89), ("I2C_SDA", 5.08)):
            axial(f"R{resistor}", "4.7k", "resistor", ("1", net), ("2", "3V3"), x0 + 2 * PITCH, y, "4K7")
            resistor += 1
    if "PUMP_LOW" in used:
        x = x0 + 8 * PITCH
        axial(f"R{resistor}", "1k", "resistor", ("1", nets[("pump-driver", "in")]), ("2", "PUMP_BASE"), x, -10.16, "1K")
        axial(f"R{resistor + 1}", "10k", "resistor", ("1", "PUMP_BASE"), ("2", "GND"), x, -6.35, "10K")
        # PN2222A leads, flat side toward -Y and seen from above, left to right: emitter, base, collector.
        footprint("Q1", "PN2222A", "transistor", [("E", "GND", x + PITCH, 0.0), ("B", "PUMP_BASE", x + 2 * PITCH, 0.0),
                                                    ("C", "PUMP_LOW", x + 3 * PITCH, 0.0)],
                  (x + 2 * PITCH, 0.0), (5.2, 4.2), "pump-driver", "PN2222A", 5.3)
        # The cathode goes to the supply so the diode carries the pump's turn-off current.
        axial("D1", "1N4001", "diode", ("K", "3V3"), ("A", "PUMP_LOW"), x, 6.35, "1N4001")
    if "VIN_5V" in used:
        spot = allot(3, 1)
        if not spot:
            return None
        x, y = x0 + (spot[0] + 0.5) * PITCH, spot[1]
        footprint("C1", "220uF 16V", "capacitor", [("+", "VIN_5V", x, y), ("-", "GND", x + PITCH, y)],
                  (x + PITCH / 2, y), (6.3, 6.3), None, "220UF", 11.0)
    return {"outline": outline, "half": half, "holes": [list(p) for p in HOLES], "footprints": footprints}


def depth(plan, minimum):
    """Inner enclosure depth and board half depth the headers need, given the depth the rest of the design needs."""
    for half in (HALF_1, HALF_2):
        inner = max(minimum, math.ceil(2 * (half + EDGE_GAP)))
        bosses = [(-30.8, -(inner / 2 - 3.6), 4.0), (26.2, inner / 2 - 3.6, 4.0)]
        if place(plan, half, bosses):
            return inner, half
    raise ValueError("The carrier board has no room for this many connectors. Remove a function or ask for jumper "
                     "wires instead of a carrier board.")


# Exact distances ------------------------------------------------------------------------------------------------

def shapes(board):
    """Every copper object as (net, layers, core points, radius, label). A pad on both layers appears once."""
    rows = []
    for item in board["footprints"]:
        for pad in item["pads"]:
            x, y, r = pad["x"], pad["y"], pad["size"] / 2
            core = [(x - r, y - r), (x + r, y - r), (x + r, y + r), (x - r, y + r)] if pad["square"] else [(x, y)]
            rows.append((pad["net"] or f"nc-{item['ref']}-{pad['number']}", (0, 1), core, 0.0 if pad["square"] else r,
                         f"{item['ref']}.{pad['number']}"))
    for via in board.get("vias", []):
        rows.append((via["net"], (0, 1), [(via["x"], via["y"])], VIA_D / 2, f"via {via['net']}"))
    for seg in board.get("segments", []):
        rows.append((seg["net"], (seg["layer"],), [tuple(seg["a"]), tuple(seg["b"])], seg["width"] / 2,
                     f"track {seg['net']}"))
    return rows


def point_segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0 if length == 0 else max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def crosses(a, b, c, d):
    side = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def edges(core):
    if len(core) <= 2:
        return [(core[0], core[-1])]
    return list(zip(core, core[1:] + core[:1]))


def distance(first, second):
    """Distance between two convex cores (point, segment or polygon). 0 when they touch or overlap."""
    if len(first) > 2 and inside(second[0], first) or len(second) > 2 and inside(first[0], second):
        return 0.0
    best = math.inf
    for a, b in edges(first):
        for c, d in edges(second):
            if crosses(a, b, c, d):
                return 0.0
            best = min(best, point_segment(a, c, d), point_segment(b, c, d), point_segment(c, a, b),
                       point_segment(d, a, b))
    return best


def near(first, second, reach):
    """Cheap bounding box test before the exact distance."""
    for axis in (0, 1):
        a, b = [p[axis] for p in first[2]], [p[axis] for p in second[2]]
        if min(a) - first[3] - reach > max(b) + second[3] or min(b) - second[3] - reach > max(a) + first[3]:
            return False
    return True


# Routing --------------------------------------------------------------------------------------------------------

STEPS = [(dx, dy, math.hypot(dx, dy)) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
VIA_COST = 12.0


class Router:
    """A* over a 0.254 mm grid on both layers. Every pad lies on the grid. The keep-out adds 0.05 mm because a
    diagonal step can pass slightly closer to copper than its two end nodes."""

    MARGIN = 0.05

    def __init__(self, board):
        self.board = board
        self.x0 = devkit_x(0) - math.floor((devkit_x(0) - X_MIN) / GRID) * GRID
        self.y0 = -math.floor(board["half"] / GRID) * GRID
        self.nx = int((X_MAX - self.x0) / GRID) + 1
        self.ny = 2 * math.floor(board["half"] / GRID) + 1
        self.xs = self.x0 + np.arange(self.nx) * GRID
        self.ys = self.y0 + np.arange(self.ny) * GRID
        self.gx, self.gy = np.meshgrid(self.xs, self.ys)
        outline = board["outline"]
        self.edge = np.full(self.gx.shape, np.inf)
        for a, b in edges(outline):
            self.edge = np.minimum(self.edge, self.field([a, b]))
        within = np.array([[inside((x, y), outline) for x in self.xs] for y in self.ys])
        self.edge[~within] = 0
        for hole in board["holes"]:
            # Copper stays clear of the screw head, not only of the hole.
            self.edge = np.minimum(self.edge, np.maximum(self.field([hole]) - HEAD_R + EDGE_CLEARANCE, 0))
        self.pads = {}
        for item in board["footprints"]:
            for pad in item["pads"]:
                if pad["net"]:
                    self.pads.setdefault(pad["net"], []).append(self.node(pad["x"], pad["y"]))

    def node(self, x, y):
        i, j = round((x - self.x0) / GRID), round((y - self.y0) / GRID)
        if abs(self.xs[i] - x) > 0.005 or abs(self.ys[j] - y) > 0.005:
            raise ValueError(f"Pad at {x}, {y} is off the routing grid.")
        return i, j

    def field(self, core):
        """Distance from every grid node to a point, segment or rectangle core."""
        if len(core) == 4:
            (x1, y1), (x2, y2) = core[0], core[2]
            return np.hypot(np.maximum(np.maximum(x1 - self.gx, self.gx - x2), 0),
                            np.maximum(np.maximum(y1 - self.gy, self.gy - y2), 0))
        a, b = core[0], core[-1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = dx * dx + dy * dy
        t = 0 if length == 0 else np.clip(((self.gx - a[0]) * dx + (self.gy - a[1]) * dy) / length, 0, 1)
        return np.hypot(self.gx - a[0] - t * dx, self.gy - a[1] - t * dy)

    def add(self, shape):
        net, layers, core, radius, _ = shape
        gap = (self.field(core) - radius).astype(np.float32)
        for layer in layers:
            key = (net, layer)
            self.copper[key] = np.minimum(self.copper[key], gap) if key in self.copper else gap

    def masks(self, net, width):
        """Blocked nodes per layer for a track of this width, and blocked nodes for a via."""
        gaps = []
        for layer in (0, 1):
            gap = np.full(self.gx.shape, np.inf, dtype=np.float32)
            for (other, where), field in self.copper.items():
                if other != net and where == layer:
                    gap = np.minimum(gap, field)
            gaps.append(gap)
        reach = width / 2 + self.MARGIN
        tracks = [((gap < reach + CLEARANCE) | (self.edge < reach + EDGE_CLEARANCE)).tolist() for gap in gaps]
        near_hole = np.full(self.gx.shape, False)
        for item in self.board["footprints"]:  # Drills keep their distance from every other drill, own net included.
            for pad in item["pads"]:
                near_hole |= self.field([(pad["x"], pad["y"])]) < pad["drill"] / 2 + VIA_DRILL / 2 + HOLE_SPACING + 0.05
        for x, y in self.drilled:
            near_hole |= self.field([(x, y)]) < VIA_DRILL + HOLE_SPACING + 0.05
        both = np.minimum(*gaps)
        vias = ((both < VIA_D / 2 + self.MARGIN + CLEARANCE) | (self.edge < VIA_D / 2 + EDGE_CLEARANCE) | near_hole).tolist()
        return tracks, vias

    def path(self, sources, target, tracks, vias):
        """Cheapest path from any source node to a pad (either layer)."""
        ti, tj = target

        def guess(i, j):
            dx, dy = abs(i - ti), abs(j - tj)
            return max(dx, dy) + 0.4142 * min(dx, dy)

        best = {node: 0.0 for node in sources}
        parent = {}
        queue = [(guess(i, j), 0.0, (i, j, layer)) for i, j, layer in sources]
        heapq.heapify(queue)
        done = set()
        while queue:
            _, cost, node = heapq.heappop(queue)
            if node in done:
                continue
            done.add(node)
            i, j, layer = node
            if (i, j) == target:
                route = [node]
                while node in parent:
                    node = parent[node]
                    route.append(node)
                return route[::-1]
            grid = tracks[layer]
            for dx, dy, length in STEPS:
                x, y = i + dx, j + dy
                if not (0 <= x < self.nx and 0 <= y < self.ny) or grid[y][x]:
                    continue
                total = cost + length
                following = (x, y, layer)
                if total < best.get(following, math.inf):
                    best[following] = total
                    parent[following] = node
                    heapq.heappush(queue, (total + guess(x, y), total, following))
            if not vias[j][i] and not tracks[1 - layer][j][i]:
                following, total = (i, j, 1 - layer), cost + VIA_COST
                if total < best.get(following, math.inf):
                    best[following] = total
                    parent[following] = node
                    heapq.heappush(queue, (total + guess(i, j), total, following))
        return None

    def attempt(self, order):
        self.copper, self.drilled = {}, []
        for shape in shapes({**self.board, "segments": [], "vias": []}):
            self.add(shape)
        segments, via_rows = [], []
        for net in order:
            width = POWER_W if net in POWER_NETS else SIGNAL_W
            pads = list(dict.fromkeys(self.pads[net]))
            tree = {(*pads[0], 0), (*pads[0], 1)}
            waiting = pads[1:]
            while waiting:
                tracks, vias = self.masks(net, width)
                gap = lambda pad: min(math.hypot(pad[0] - i, pad[1] - j) for i, j, _ in tree)
                target = min(waiting, key=gap)
                route = self.path(tree, target, tracks, vias)
                if route is None:
                    return None, net
                waiting.remove(target)
                tree.update(route)
                tree.update({(*target, 0), (*target, 1)})
                for seg in self.segments(route, net, width):
                    segments.append(seg)
                    self.add((net, (seg["layer"],), [tuple(seg["a"]), tuple(seg["b"])], width / 2, ""))
                for a, b in zip(route, route[1:]):
                    if a[2] != b[2]:
                        x, y = float(self.xs[a[0]]), float(self.ys[a[1]])
                        via_rows.append({"net": net, "x": round(x, 4), "y": round(y, 4)})
                        self.drilled.append((x, y))
                        self.add((net, (0, 1), [(x, y)], VIA_D / 2, ""))
        return (segments, via_rows), None

    def segments(self, route, net, width):
        """Merge collinear steps into tracks."""
        rows, start = [], route[0]
        point = lambda node: [round(float(self.xs[node[0]]), 4), round(float(self.ys[node[1]]), 4)]
        for index in range(1, len(route)):
            a, b = route[index - 1], route[index]
            following = route[index + 1] if index + 1 < len(route) else None
            if a[2] != b[2]:
                start = b
                continue
            turn = not following or following[2] != b[2] or (following[0] - b[0], following[1] - b[1]) != (b[0] - a[0], b[1] - a[1])
            if turn:
                rows.append({"net": net, "layer": b[2], "a": point(start), "b": point(b), "width": width})
                start = b
        return rows

    def run(self, attempts=40):
        """Route every net. A net that fails moves to the front of the order and routing starts over."""
        span = lambda net: sum(math.dist(self.pads[net][0], pad) for pad in self.pads[net][1:])
        order = sorted((net for net in self.pads if len(self.pads[net]) > 1), key=lambda n: (n in POWER_NETS, span(n), n))
        tried = set()
        for _ in range(attempts):
            result, failed = self.attempt(order)
            if result:
                return result
            order.remove(failed)
            order.insert(0, failed)
            if tuple(order) in tried:
                position = 1 + len(tried) % max(1, len(order) - 1)
                order.insert(position, order.pop())
            tried.add(tuple(order))
        raise RoutingError(f"The carrier board could not be routed: {failed} has no path under the clearance rules.")


@cache
def _route(payload):
    board = json.loads(payload)
    segments, vias = Router(board).run()
    return json.dumps({**board, "segments": segments, "vias": vias})


def board(plan):
    """The placed and routed carrier board of a plan. Deterministic, and cached per process."""
    placed = place(plan, plan["layout"]["carrier"]["half"], [tuple(b) for b in plan["layout"]["carrier"]["bosses"]])
    if not placed:
        raise ValueError("The carrier board headers do not fit the planned outline.")
    return json.loads(_route(json.dumps(placed, sort_keys=True)))


# Checks ---------------------------------------------------------------------------------------------------------

def groups(rows):
    """Connected copper: indexes of touching shapes that share a layer, joined."""
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, first in enumerate(rows):
        for j in range(i + 1, len(rows)):
            second = rows[j]
            if set(first[1]) & set(second[1]) and near(first, second, 0) and \
                    distance(first[2], second[2]) <= first[3] + second[3] + 1e-6:
                parent[find(i)] = find(j)
    return [find(i) for i in range(len(rows))]


def expected_nets(plan):
    """The connections the plan asks for, as net -> set of "part.pin", independent of the board."""
    nets = {}
    for (part, pin), net in pin_nets(plan).items():
        nets.setdefault(net, set()).add(f"{part}.{pin}")
    return nets


def net_currents(plan):
    """Peak current of each power net in mA. Ground returns everything."""
    loads = {row["part"]: row["peak_ma"] for row in plan["power"]["loads"] if row["part"] != "controller"}
    rail = {row["part"]: row["rail"] for row in plan["power"]["loads"]}
    result = {"3V3": sum(ma for part, ma in loads.items() if rail[part] == "3V3"),
              "VIN_5V": sum(ma for part, ma in loads.items() if rail[part] == "VIN_5V"),
              "PUMP_LOW": loads.get("pump", 0)}
    result["GND"] = result["3V3"] + result["VIN_5V"]
    return {net: ma for net, ma in result.items() if ma}


def capacity_ma(width, rise=10.0, copper_mm=0.035):
    """IPC-2221 external conductor: I = 0.048 * dT^0.44 * A^0.725, A in square mils."""
    area = (width / 0.0254) * (copper_mm / 0.0254)
    return 1000 * 0.048 * rise ** 0.44 * area ** 0.725


def checks(plan, routed):
    """Design rule rows measured on the routed copper."""
    rows = []

    def add(code, ok, message, **extra):
        rows.append({"code": code, "status": "PASS" if ok else "FAIL", "message": message, **extra})

    copper = shapes(routed)
    joined = groups(copper)
    # Netlist: which plan pins each connected piece of copper reaches, against what the plan asks for.
    pads = {}
    for item in routed["footprints"]:
        for pad in item["pads"]:
            pads[f"{item['ref']}.{pad['number']}"] = (item, pad)
    reached = {}
    for index, shape in enumerate(copper):
        if shape[4] in pads:
            reached.setdefault(joined[index], set()).add(shape[4])
    pieces = {}
    for group, members in reached.items():
        for net in {pads[m][1]["net"] for m in members}:
            pieces.setdefault(net, set()).add(group)
    split = sorted(net for net, found in pieces.items() if net and len(found) > 1)
    mixed = sorted({" + ".join(sorted(str(pads[m][1]["net"] or m) for m in members)) for members in reached.values()
                    if len({pads[m][1]["net"] or m for m in members}) > 1})
    add("PCB_CONNECTIVITY", not split and not mixed,
        f"All {len([n for n in pieces if n])} nets are joined by copper and none are shorted." if not split and not mixed else
        "; ".join([f"{net} is split" for net in split] + [f"{text} are shorted" for text in mixed]) + ".",
        actual=len(split) + len(mixed), expected=0,
        evidence="Touching copper shapes joined by exact distance, compared with the pads of each net.")
    wanted, have = expected_nets(plan), {}
    for item, pad in pads.values():
        if pad["net"] and item["part"] and item["part"] != "pump-driver":
            have.setdefault(pad["net"], set()).add(f"{item['part']}.{pad['name']}")
    wanted = {net: {end for end in ends if not end.startswith("pump-driver.")} for net, ends in wanted.items()}
    wrong = sorted(net for net in wanted if wanted[net] != have.get(net, set()))
    add("PCB_NETLIST_MATCH", not wrong, "Every header pad carries the net the firmware pin map gives its pin." if not wrong
        else f"Nets differ from the wiring plan: {', '.join(wrong)}.", actual=len(wrong), expected=0,
        evidence="Board pads compared with the plan's pins and supply nets.")
    worst, where = math.inf, ""
    for i, first in enumerate(copper):
        for second in copper[i + 1:]:
            if first[0] == second[0] or not set(first[1]) & set(second[1]) or not near(first, second, 1.0):
                continue
            gap = distance(first[2], second[2]) - first[3] - second[3]
            if gap < worst:
                worst, where = gap, f"{first[4]} to {second[4]}"
    add("PCB_CLEARANCE", worst >= CLEARANCE - 1e-6, f"The smallest copper gap is {worst:.3f} mm ({where}).",
        actual=round(worst, 3), expected=CLEARANCE, unit="mm", evidence="Exact distance between copper shapes of different nets.")
    outline = edges([tuple(p) for p in routed["outline"]])
    edge = min(distance(shape[2], [a, b]) - shape[3] for shape in copper for a, b in outline)
    holes = min(distance(shape[2], [tuple(h)]) - shape[3] - HOLE_D / 2 for shape in copper for h in routed["holes"])
    outside = [shape[4] for shape in copper if not all(inside(p, [tuple(q) for q in routed["outline"]]) for p in shape[2])]
    add("PCB_EDGE_CLEARANCE", min(edge, holes) >= EDGE_CLEARANCE - 1e-6 and not outside,
        f"Copper stays {edge:.2f} mm from the board edge and {holes:.2f} mm from the mounting holes.",
        actual=round(min(edge, holes), 3), expected=EDGE_CLEARANCE, unit="mm")
    drills = [((p["x"], p["y"]), p["drill"]) for _, p in pads.values()] + \
        [((v["x"], v["y"]), VIA_DRILL) for v in routed["vias"]] + [(tuple(h), HOLE_D) for h in routed["holes"]]
    web = min(math.dist(a, b) - (da + db) / 2 for i, (a, da) in enumerate(drills) for b, db in drills[i + 1:])
    ring = min([(p["size"] - p["drill"]) / 2 for _, p in pads.values()] + [(VIA_D - VIA_DRILL) / 2])
    add("PCB_DRILL", web >= HOLE_SPACING - 1e-6 and ring >= 0.15 - 1e-6,
        f"Drilled holes leave {web:.2f} mm between them and the smallest annular ring is {ring:.2f} mm.",
        actual=round(web, 3), expected=HOLE_SPACING, unit="mm")
    clash = []
    bodies = [(f["ref"], f["at"], f["body"]) for f in routed["footprints"]]
    for i, (ref, at, size) in enumerate(bodies):
        clash += [f"{ref} and {other}" for other, at2, size2 in bodies[i + 1:]
                  if abs(at[0] - at2[0]) < (size[0] + size2[0]) / 2 - 1e-6 and abs(at[1] - at2[1]) < (size[1] + size2[1]) / 2 - 1e-6]
    add("PCB_PART_OVERLAP", not clash, "No component bodies overlap on the board." if not clash else
        f"Component bodies overlap: {', '.join(clash)}.", actual=len(clash), expected=0)
    for net, current in sorted(net_currents(plan).items()):
        widths = [seg["width"] for seg in routed["segments"] if seg["net"] == net]
        limit = capacity_ma(min(widths))
        add("PCB_TRACE_CURRENT", current <= limit, f"{net} carries {current:g} mA peak on {min(widths):g} mm tracks, which "
            f"allow {limit:.0f} mA for a 10 °C rise.", actual=current, expected=round(limit), unit="mA",
            evidence="IPC-2221 external conductor formula at 1 oz copper. The whole net is assumed to carry its total.")
    return rows


def metrics(routed):
    """Measured values for the fabricator's profile rules."""
    copper = shapes(routed)
    gap = min(distance(a[2], b[2]) - a[3] - b[3] for i, a in enumerate(copper) for b in copper[i + 1:]
              if a[0] != b[0] and set(a[1]) & set(b[1]) and near(a, b, 1.0))
    return {"layers": 2, "copper_oz": 1, "trace_width": min(seg["width"] for seg in routed["segments"]),
            "trace_spacing": round(gap, 3)}


# Parts and cables -----------------------------------------------------------------------------------------------

def parts_list(plan):
    """Components soldered to the board, grouped for the BOM. Values are standard parts any distributor stocks."""
    placed = place(plan, plan["layout"]["carrier"]["half"], [tuple(b) for b in plan["layout"]["carrier"]["bosses"]])
    rows = {}
    for item in placed["footprints"]:
        if item["part"] == "controller":
            key, name, mpn = "socket", "Female header, 1 x 19, 2.54 mm, 8.5 mm high", "1x19 2.54 mm socket strip"
        elif item["kind"] == "header":
            count = len(item["pads"])
            key, name, mpn = f"pins-{count}", f"Male pin header, 1 x {count}, 2.54 mm", f"1x{count} 2.54 mm pin header"
        elif item["kind"] == "resistor":
            key, name, mpn = item["value"], f"Resistor {item['value']}, 1/4 W axial", f"{item['value']} 1/4 W 5 % axial"
        elif item["kind"] == "capacitor":
            key, name, mpn = "cap", "Electrolytic capacitor 220 uF 16 V, 6.3 mm, 2.5 mm pitch", "220 uF 16 V radial"
        elif item["kind"] == "transistor":
            key, name, mpn = "npn", "NPN transistor PN2222A, TO-92 (pins E-B-C)", "PN2222A"
        else:
            key, name, mpn = "diode", "Rectifier diode 1N4001, DO-41", "1N4001"
        row = rows.setdefault(key, {"item": name, "mpn": mpn, "quantity": 0, "refs": []})
        row["quantity"] += 1
        row["refs"].append(item["ref"])
    return list(rows.values())


def cables(plan):
    """One wire per header pin that leaves the board."""
    placed = place(plan, plan["layout"]["carrier"]["half"], [tuple(b) for b in plan["layout"]["carrier"]["bosses"]])
    return [{"net": pad["net"], "from": f"{item['ref']}.{pad['number']}", "label": LABELS.get(pad["name"], pad["name"].upper()),
             "header": item["title"], "to": f"{item['part']}.{pad['name']}"}
            for item in placed["footprints"] if item["kind"] == "header" and item["part"] != "controller"
            for pad in item["pads"]]
