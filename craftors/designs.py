import math
import re

from .catalog import CATALOG
from .engineering_types import EngineeringSpec, FirmwareSpec
from .devices import DEVICES, device, resolve as resolve_device
from .electronics import enclosure_layout
from .schema import (CaseSpec, CaseUpdate, Component, Decision, DesignGraph, EnvironmentUpdate, Feature, Operation,
                     Parameter, ProductSpec, ToolResult)

CASE_WORDS = r"\b(?:case|cover|bumper|sleeve|shell)\b"

EXAMPLES = {
    "sensor": ("Environmental Sensor", "A vented two-part housing with an internal sensor, carrier PCB, and battery."),
    "stand": ("Adjustable Phone Stand", "A wide-footed desktop stand with a tilted rest and retaining lip."),
    "pi": ("Raspberry Pi Enclosure", "A vented enclosure around a generic SBC reference envelope with mounting and USB access."),
    "enclosure": ("Electronics Enclosure", "A two-part shell with screw bosses and a removable lid."),
    "organizer": ("Modular Desk Organizer", "An open printable tray with a hollowed body and two dividers."),
}
KEYWORDS = {
    # Templates match only their own product. "Glue gun stand" or "cable organizer clip" are not these templates.
    "stand": r"\b(?:phone|smartphone|tablet|ipad)s?\b(?:\s+\w+){0,3}\s+(?:stand|holder|dock)\b|^\s*(?:a\s+)?stand\s*$",
    "pi": r"raspberry|\bpi\b|single.board",
    "sensor": r"environment|sensor",
    "organizer": r"(?<!cable )(?<!wire )\b(?:desk\s+)?organi[sz]er\b(?!\s+clip)|\btray\b|desk compartments",
    "enclosure": r"enclosure|housing|case|box",
}
PARAMETERS = {
    "stand": [("width", "Width", 80, 45, 180), ("depth", "Depth", 71, 45, 150),
              ("height", "Height", 95, 55, 175), ("wall", "Support thickness", 6, 3, 15),
              ("angle", "Rest angle (degrees from horizontal)", 70, 45, 85)],
    "pi": [("width", "Width", 103, 94, 240), ("depth", "Depth", 74, 66, 200),
           ("height", "Height", 31, 23, 120), ("wall", "Wall thickness", 2.6, 1.2, 6)],
    "sensor": [("width", "Width", 116, 74, 240), ("depth", "Depth", 80, 53, 200),
               ("height", "Height", 30, 19, 100), ("wall", "Wall thickness", 2.6, 1.2, 6)],
    "enclosure": [("width", "Width", 100, 45, 240), ("depth", "Depth", 68, 40, 200),
                  ("height", "Height", 34, 14, 120), ("wall", "Wall thickness", 2.8, 1.2, 6)],
    "organizer": [("width", "Width", 128, 65, 240), ("depth", "Depth", 88, 45, 200),
                  ("height", "Height", 30, 12, 100), ("wall", "Wall thickness", 2.8, 1.2, 7)],
}


MODULE_WORDS = {
    "esp32-devkit": r"\besp32\b", "arduino-nano": r"\barduino\b|\bnano\b", "pico-module": r"\bpico\b",
    "tp4056-charger": r"\btp4056\b|\bcharg(?:er|ing)\b", "buck-mp1584": r"\bbuck\b|\bregulator\b|\bmp1584\b",
    "boost-mt3608": r"\bboost\b|\bmt3608\b", "cell-18650": r"\b18650\b|\bli-?ion cell\b", "oled-096": r"\boled\b|\bdisplay\b|\bscreen\b",
    "bme280": r"\bbme280\b|\bhumidity\b|\bweather station\b", "relay-1ch": r"\brelay\b",
}
ELECTRONICS_WORDS = r"\belectronics?\b|\benclosure\b|\bhousing\b|\bproject box\b|\bbox\b|\bcase\b"


def modules_in(text):
    query = text.casefold()
    return [key for key, pattern in MODULE_WORDS.items() if re.search(pattern, query)]


def environment_from_text(text):
    """Deterministic service-environment cues. Explicit IP codes win over inferred ratings."""
    query = text.casefold()
    values = {}
    if re.search(r"\boutdoors?\b|\bweather(?:proof)?\b|\bgarden\b|\brain\b", query):
        # 40 °C shade temperature. Direct sun is added separately as solar gain.
        values.update(setting="outdoor", ambient_min_c=-20, ambient_max_c=40, ip_target="IP65", uv_exposure=True)
    if re.search(r"\bcar\b|\bvehicle\b|\bdashboard\b|\bautomotive\b|\bbike\b|\bbicycle\b", query):
        values.update(setting="vehicle", ambient_min_c=-30, ambient_max_c=85, vibration_hz=200)
    if re.search(r"\bindustrial\b|\bfactory\b|\bmachine\b", query):
        values.update(setting="industrial", ambient_min_c=-10, ambient_max_c=60, vibration_hz=500)
    if re.search(r"\bwearable\b|\bwrist\b", query):
        values.update(setting="wearable", ambient_min_c=0, ambient_max_c=45)
    if re.search(r"\bsplash(?:-| )?(?:proof|resistant)\b|\bwater(?:-| )?resistant\b", query):
        values["ip_target"] = "IP44"
    if re.search(r"\bwater(?:-| )?proof\b|\bsubmersible\b|\bunderwater\b", query):
        values["ip_target"] = "IP67"
    if (code := re.search(r"\bip ?(20|44|54|65|67)\b", query)):
        values["ip_target"] = f"IP{code[1]}"
    if re.search(r"\bsun(?:light)?\b|\buv\b", query):
        values["uv_exposure"] = True
    return EnvironmentUpdate(**values) if values else None


def electronics_enclosure(modules, name=None, material=None):
    """An enclosure sized around the selected modules, with standoffs at their mounting holes and port openings."""
    product = template("enclosure", name or "Electronics enclosure")
    wall = next(p.value for p in product.parameters if p.key == "wall")
    placements, width, depth, height = enclosure_layout(modules, wall=wall)
    for parameter in product.parameters:
        target = {"width": width, "depth": depth, "height": height}.get(parameter.key)
        if target is None:
            continue
        if target > parameter.maximum:
            raise ValueError(f"These modules need a {target} mm {parameter.key}, above the "
                             f"{parameter.maximum:g} mm limit. Choose fewer or smaller modules.")
        parameter.value = max(parameter.minimum, target)
    taken = {part.id for part in product.graph.components}
    for key, position, rotation in placements:
        part_id = key if key not in taken else next(f"{key}-{i}" for i in range(2, 30) if f"{key}-{i}" not in taken)
        taken.add(part_id)
        part = hardware(key, part_id, position)
        part.rotation = (0, 0, rotation)
        product.graph.components.append(part)
    if material:
        for part in product.graph.components:
            if part.printable:
                part.material = material
    product.description = "An enclosure fitted around the selected electronics modules with port openings."
    product.engineering.subsystems = ["mechanical", "electronics"]
    product.connector_side = "none"
    product.ventilation = False
    product.assumptions = ["Module outlines are nominal vendor envelopes. Confirm them against the physical modules."]
    return product


def hardware(key, part_id, position, name=None):
    if key not in CATALOG:
        raise ValueError(f"Catalog entry '{key}' was not found.")
    entry = CATALOG[key]
    return Component(id=part_id, name=name or entry["name"], shape="hardware",
                     material="PCB" if entry["category"] in {"PCBs", "Single-board computers"} else "Hardware",
                     dimensions=entry["dimensions"], catalog_id=key, position=position, printable=False)


def template(family, name=None):
    default_name, description = EXAMPLES.get(family, ("Custom product", "Product modeled in Craftors."))
    parts = []
    connections = []
    if family == "stand":
        parts = [Component(id="stand", name="Stand body", shape="stand")]
    elif family == "organizer":
        parts = [Component(id="tray", name="Divided tray", shape="tray")]
    elif family in {"enclosure", "pi", "sensor"}:
        parts = [Component(id="base", name="Housing base", shape="base", material="PETG"),
                 Component(id="lid", name="Removable lid", shape="lid", material="PETG", dependencies=["base"])]
        screw_x = {"sensor": 50, "pi": 43.5, "enclosure": 42}[family]
        screw_y = {"sensor": 32, "pi": 29, "enclosure": 26}[family]
        height = {"sensor": 30, "pi": 31, "enclosure": 34}[family]
        parts += [hardware("m3-screw", f"screw-{i+1}", (x, y, height - 5.4), f"M3 screw {i+1}")
                  for i, (x, y) in enumerate([(-screw_x, -screw_y), (screw_x, -screw_y),
                                               (-screw_x, screw_y), (screw_x, screw_y)])]
    if family == "pi":
        parts.append(hardware("pi-board", "board", (0, 0, 6)))
    if family == "sensor":
        parts.extend([hardware("pcb", "board", (-20, 0, 6)),
                      hardware("battery", "battery", (31, 1, 5)),
                      hardware("sensor", "sensor", (-19, 0, 10))])
        connections = [
            {"component_a": "board", "pin_a": "v3v3", "component_b": "sensor", "pin_b": "vcc"},
            {"component_a": "board", "pin_a": "gnd", "component_b": "sensor", "pin_b": "gnd"},
        ]
    return ProductSpec(name=name or default_name, family=family, description=description,
                       requirements=["Use millimeters for all engineering dimensions."],
                       assumptions=(["Confirm the fit and orientation against physical hardware."]
                                    if family in {"sensor", "pi", "enclosure"} else []),
                       parameters=[Parameter(key=k, label=l, value=v, minimum=i, maximum=a)
                                   for k, l, v, i, a in PARAMETERS.get(family, [])],
                       mounts=family in {"pi", "sensor", "enclosure"}, ventilation=family in {"pi", "sensor"},
                       connector_side="right" if family in {"pi", "sensor"} else "none",
                       graph=DesignGraph(components=parts, connections=connections))


def device_case(case, name=None, material=None):
    """A fitted case plus a non-printable reference body used for fit verification."""
    profile = device(case.device_id)
    parts = [
        Component(id="case", name=f"{profile['name']} case", shape="device_case", material=material or "TPU", case=case),
        Component(id="device", name=f"{profile['name']} reference body", shape="device", material="Hardware",
                  case=CaseSpec(device_id=case.device_id), printable=False, dependencies=["case"], color="#2b3138"),
    ]
    return ProductSpec(
        name=name or f"{profile['name']} case", family="custom",
        description=f"A one-piece fitted protective case for the {profile['name']} with a screen lip, raised camera "
                    "guard, button and port openings, and reinforced corners.",
        requirements=[f"Fit the {profile['name']} body ({profile['length']:g} × {profile['width']:g} × "
                      f"{profile['depth']:g} mm, {profile['source_url']})."],
        assumptions=[profile["provenance"][:260]],
        graph=DesignGraph(components=parts))


def case_values(op, current):
    """Merge op.case (complete or partial) and any parameters map onto the current case values."""
    values = op.case.model_dump(exclude_none=True) if op.case else {}
    if op.parameters:
        # Body dimensions come from the reviewed device envelope, so a case operation never sets them.
        op = op.model_copy(update={"parameters": {key: value for key, value in op.parameters.items()
                                                  if key not in {"width", "depth", "height", "length"}}})
        unknown = set(op.parameters) - set(CaseSpec.model_fields)
        if unknown:
            raise ValueError(f"Unknown case parameters: {', '.join(sorted(unknown))}.")
        values.update(op.parameters)
    if not values:
        return None
    merged = {**(current.model_dump() if current else {}), **values}
    if "device_id" not in merged:
        raise ValueError(f"Supply case.device_id from the device registry: {', '.join(DEVICES)}.")
    return CaseSpec.model_validate(merged)


def fit_stand(product, explicit=()):
    """Deepen the platform when a shallower rest angle would overhang it. Records the change as an assumption."""
    from .geometry import stand_depth
    values = {p.key: p for p in product.parameters}
    if not all(key in values for key in ("angle", "depth", "height")):
        return
    need = stand_depth(values["height"].value, values["angle"].value)
    if values["depth"].value >= need:
        return
    if need > values["depth"].maximum or "depth" in explicit:
        raise ValueError(f"A {values['angle'].value:g}° rest at {values['height'].value:g} mm height needs a depth of "
                         f"at least {need:.0f} mm. Reduce the height or use a steeper angle.")
    values["depth"].value = float(math.ceil(need))
    product.assumptions = [*product.assumptions, f"Depth increased to {values['depth'].value:g} mm so the "
                           f"{values['angle'].value:g}° rest stays over the platform."][-16:]


def edit(spec, operations):
    product = spec.model_copy(deep=True)
    results = []
    for op in operations:
        tool = op.tool
        parts = product.graph.components
        affected = next((part for part in parts if part.id == op.component_id), None)
        if tool == "create_pico_temperature_monitor":
            if parts:
                raise ValueError("Use the Pico reference workflow on an empty project.")
            dimensions = op.dimensions or (70, 35, 3)
            plate = Component(id="mounting-plate", name="Pico support plate", shape="custom",
                              material=op.material or "PLA", features=[Feature(operation="box", dimensions=dimensions)])
            board = hardware("rp2040-pico", "pico", (0, 0, dimensions[2]))
            product.graph.components = [plate, board]
            product.engineering = EngineeringSpec(
                subsystems=["mechanical", "electronics", "firmware", *(["software"] if op.enabled else [])],
                firmware=FirmwareSpec(target="rp2040-pico", controller_id="pico", application="temperature-serial"),
                companion="serial-logger" if op.enabled else None, protocol="usb-cdc-jsonl-v1",
                assembly_steps=["Place the original Pico on the support plate using a removable insulating mount.",
                                "Leave its Micro USB connector and SWD pads accessible. Verify clearance before powering."],
            )
            product.assumptions.append("The board height and attachment method need verification on physical parts.")
        elif tool == "create_device_case":
            case = case_values(op, None)
            if not case:
                raise ValueError(f"Supply case.device_id from the device registry: {', '.join(DEVICES)}.")
            if parts:
                raise ValueError("Create a device case in an empty project, or edit it with set_case_parameters.")
            requirements = list(product.requirements)
            product = device_case(case, op.name, op.material)
            product.requirements = [*product.requirements, *requirements][:16]
        elif tool == "set_case_parameters":
            target = affected or next((part for part in parts if part.shape == "device_case"), None)
            if not target or target.shape != "device_case":
                raise ValueError("This design has no device case. Create one with create_device_case.")
            case = case_values(op, target.case)
            if not case:
                raise ValueError("Supply case values in case or parameters, such as bumper or opening_margin.")
            if case.device_id != target.case.device_id:
                reference = next((part for part in parts if part.shape == "device"), None)
                if reference:
                    reference.case = CaseSpec(device_id=case.device_id)
                    reference.name = f"{device(case.device_id)['name']} reference body"
                target.name = f"{device(case.device_id)['name']} case"
            target.case = case
            if op.material:
                target.material = op.material
        elif tool == "create_system_product":
            from .system import build as build_system
            if not op.system:
                raise ValueError("Supply system.blocks: the functions the product needs.")
            requirements = list(product.requirements)
            product = build_system(op.system, product if not parts else None)
            product.requirements = list(dict.fromkeys([*product.requirements, *requirements]))[:16]
        elif tool == "create_electronics_enclosure":
            if parts:
                raise ValueError("Create an electronics enclosure in an empty project.")
            if not op.modules:
                raise ValueError("Supply modules: catalog IDs of the electronics to enclose.")
            requirements = list(product.requirements)
            environment, fabrication = product.environment, product.fabrication
            product = electronics_enclosure(op.modules, op.name, op.material)
            product.requirements = [*product.requirements, *requirements][:16]
            product.environment, product.fabrication = environment, fabrication
            sealed = environment.ip_target not in {"none", "IP20"}
            product.gasket = op.gasket if op.gasket is not None else sealed
        elif tool == "set_service_environment":
            if not op.environment:
                raise ValueError("Supply environment values, such as setting, ip_target or ambient_max_c.")
            values = op.environment.model_dump(exclude_none=True)
            fabrication = {key: values.pop(key) for key in ("process", "xy_tolerance") if key in values}
            product.environment = type(product.environment).model_validate(
                {**product.environment.model_dump(), **values})
            product.fabrication = type(product.fabrication).model_validate(
                {**product.fabrication.model_dump(), **fabrication})
            if product.environment.ip_target not in {"none", "IP20"} and product.family in {"pi", "sensor", "enclosure"}:
                # Ingress ratings above IP2X need a sealed lid joint and closed vents.
                product.ventilation = False
                product.gasket = True
        elif tool == "use_library_design":
            raise ValueError("Library designs are resolved by the engineering pipeline before editing.")
        elif tool == "add_module":
            from .modules import place
            if not op.module_id:
                raise ValueError("Supply module_id from the module library.")
            if op.position is None:
                raise ValueError("Supply the module position in millimeters.")
            product, _ = place(product, op.module_id, op.component_id, op.position, op.rotation or (0, 0, 0))
        elif tool == "fit_lid":
            from .openings import fit_cap
            if not op.cap:
                raise ValueError("Supply cap.opening_id from the design's openings list.")
            taken = {part.id for part in parts}
            part_id = op.component_id or next(
                key for key in (f"cap-{i}" for i in range(1, 40)) if key not in taken)
            if part_id in taken:
                raise ValueError(f"Component '{part_id}' already exists. Choose a new ID for the cap.")
            parts.append(fit_cap(product, op.cap, part_id, op.name, op.material, op.color))
        elif tool == "create_project_specification":
            if not op.family:
                raise ValueError("Choose a design family.")
            product = template(op.family, op.name or product.name)
            if op.requirements is not None:
                product.requirements = op.requirements
        elif tool == "set_dimensions":
            if not op.parameters:
                raise ValueError("Provide at least one dimension.")
            parameters = {p.key: p for p in product.parameters}
            if "angle" in op.parameters and "angle" not in parameters and any(
                    part.shape == "stand" for part in parts):
                # Stands created before the rest angle existed gain the parameter when it is first set.
                key, label, default, low, high = PARAMETERS["stand"][4]
                product.parameters.append(Parameter(key=key, label=label, value=default, minimum=low, maximum=high))
                parameters = {p.key: p for p in product.parameters}
            for key, value in op.parameters.items():
                if key not in parameters:
                    raise ValueError(f"This design has no '{key}' parameter.")
                parameters[key].value = value
            fit_stand(product, explicit=set(op.parameters))
            if product.blueprint and set(op.parameters) & set(product.blueprint.values):
                # Library products are generators: a changed value rebuilds their parts and modules.
                from .blueprints import regenerate
                product = regenerate(product, {key: value for key, value in op.parameters.items()
                                               if key in product.blueprint.values})
        elif tool == "assign_material":
            if not op.material or (op.component_id and not affected):
                raise ValueError("Choose a valid material and component.")
            targets = [affected] if affected else [part for part in parts if part.printable]
            if not targets:
                raise ValueError("This design has no parts to assign a material to.")
            for part in targets:
                part.material = op.material
        elif tool in {"create_component", "create_primitive"}:
            if op.component:
                parts.append(op.component)
            elif op.component_id and op.feature:
                parts.append(Component(id=op.component_id, name=op.name or op.component_id,
                                       shape="custom", features=[op.feature], dimensions=op.feature.dimensions,
                                       material=op.material or "PLA", color=op.color,
                                       position=op.position or (0, 0, 0), rotation=op.rotation or (0, 0, 0)))
            else:
                raise ValueError("Supply a component or a named primitive feature.")
        elif tool == "modify_component":
            if not affected:
                raise ValueError("Select an existing component.")
            if not any(value is not None for value in (op.position, op.rotation, op.dimensions, op.name, op.material)):
                raise ValueError("Supply a change to the selected component.")
            if op.dimensions and affected.shape != "hardware":
                raise ValueError("Change template parameters or custom features to resize this part.")
            if affected.cap and (op.position is not None or op.rotation is not None):
                raise ValueError(f"{affected.name} is fitted to {affected.cap.opening_id} and follows it. "
                                 "Delete it and fit a cap to another opening instead of moving it.")
            for field in ("position", "rotation", "dimensions", "name", "material"):
                if (value := getattr(op, field)) is not None:
                    setattr(affected, field, value)
        elif tool == "set_part_color":
            if not affected:
                raise ValueError("Select an existing component to recolor.")
            affected.color = op.color
        elif tool == "set_motion_study":
            if not op.motion or not any(part.id == op.motion.component_id for part in parts):
                raise ValueError("Choose a component and supply its motion study.")
            product.motion_studies = [
                study for study in product.motion_studies
                if (study.component_id, study.kind) != (op.motion.component_id, op.motion.kind)
            ] + [op.motion]
        elif tool == "delete_component":
            if not affected:
                raise ValueError("Select a component to delete.")
            parts.remove(affected)
            product.motion_studies = [study for study in product.motion_studies if study.component_id != affected.id]
            for part in parts:
                part.dependencies = [key for key in part.dependencies if key != affected.id]
            product.graph.connections = [wire for wire in product.graph.connections
                                         if affected.id not in (wire.component_a, wire.component_b)]
        elif tool in {"apply_boolean_operation", "replace_feature", "delete_feature"} and affected and                 affected.shape in {"device_case", "device"}:
            raise ValueError("A fitted case is defined by its case parameters. Use set_case_parameters, "
                             "for example a larger bumper or wall, instead of adding solid features.")
        elif tool in {"apply_boolean_operation", "replace_feature", "delete_feature"} and affected and affected.cap:
            raise ValueError(f"{affected.name} is generated from {affected.cap.opening_id}. Delete it and use "
                             "fit_lid with a different thickness, coin or slot.")
        elif tool == "apply_boolean_operation":
            if not affected or not op.feature or affected.shape == "import":
                raise ValueError("Choose a modeled part and a boolean feature.")
            affected.features.append(op.feature)
        elif tool in {"replace_feature", "delete_feature"}:
            if (not affected or affected.shape != "custom" or op.feature_index is None
                    or op.feature_index >= len(affected.features)):
                raise ValueError("Choose an existing feature on a custom component.")
            if tool == "delete_feature":
                del affected.features[op.feature_index]
            elif op.feature:
                affected.features[op.feature_index] = op.feature
            else:
                raise ValueError("Supply the replacement feature.")
        elif tool in {"add_mounting_holes", "set_enclosure_options"}:
            if product.family not in {"pi", "sensor", "enclosure"}:
                raise ValueError("Mounts, ventilation and port placement require an enclosure.")
            if op.enabled is not None or tool == "add_mounting_holes":
                product.mounts = op.enabled if op.enabled is not None else True
            if op.ventilation is not None:
                product.ventilation = op.ventilation
            if op.connector_side is not None:
                product.connector_side = op.connector_side
            if op.gasket is not None:
                product.gasket = op.gasket
            if op.sealed_ports is not None:
                product.sealed_ports = op.sealed_ports
        elif tool == "place_hardware_component":
            if not op.catalog_id or op.position is None:
                raise ValueError("Choose a catalog part and XYZ placement.")
            key = op.component_id or op.catalog_id
            existing_ids = {part.id for part in parts}
            if not op.component_id and key in existing_ids:
                key = next(f"{key}-{i}" for i in range(2, 34) if f"{key}-{i}" not in existing_ids)
            part = hardware(op.catalog_id, key, op.position, op.name)
            if op.rotation:
                part.rotation = op.rotation
            parts.append(part)
        elif tool == "create_assembly":
            if op.connections is not None:
                product.graph.connections = op.connections
        elif tool in {"inspect_geometry", "validate_design", "analyze_clearances", "create_revision",
                      "compare_revisions", "restore_revision", "repair_geometry", "export_model"}:
            raise ValueError(f"Use the dedicated revision, validation, or export interface for {tool}.")
        results.append(ToolResult(tool=tool, detail=(op.component_id or product.name)))
    if any(part.cap for part in product.graph.components):
        from .openings import refit_caps
        product = refit_caps(product)
    return ProductSpec.model_validate(product.model_dump()), results


# Words too general to mean "add a module" on their own ("add a battery" places the battery itself).
GENERIC_MODULE_WORDS = {"battery", "mount", "load", "holder", "lid", "door", "wall", "board", "exit", "entry", "cable",
                        "screw", "switch", "led", "aa", "aaa", "18650", "push", "drop", "pocket", "tpu", "management",
                        "wire", "sealed", "waterproof", "ip65", "cooling", "airflow", "fastener", "mounting", "hang",
                        "closure", "grip", "harness", "indicator", "rod", "connector", "protection", "load"}


def module_words():
    """Distinctive module vocabulary from the catalog: kind names and their keywords."""
    from .modules import KINDS
    words = {"post", "posts", "cradle", "cutout", "opening", "slot", "pull", "bracket", "feet", "standoffs"}
    for kind, entry in KINDS.items():
        words |= {kind.replace("-", " ")} | {word.casefold() for word in entry[2]}
    return sorted(words - GENERIC_MODULE_WORDS, key=len, reverse=True)


def mentions_module(query):
    text = re.sub(r"[-_]", " ", query)
    return any(re.search(rf"\b{re.escape(word.replace('-', ' '))}\b", text) for word in module_words())


def module_request(spec, query):
    """A deterministic add_module for 'add a <module>' on an existing design: the top match on the host floor."""
    if not spec.graph.components or not re.search(r"\badd\b", query) or not mentions_module(query):
        return None
    from .geometry import placement
    from .modules import search
    host = next((part for part in spec.graph.components if part.shape in {"base", "custom", "tray", "stand"}
                 and part.printable), None)
    matches = [row for row in search(query, limit=5) if row["verified"]]
    if not host or not matches:
        return None
    match = matches[0]
    x, y, z = placement(spec, host)
    return Operation(tool="add_module", module_id=match["id"], component_id=host.id if match["cuts_host"] else None,
                     position=(x, y, z), rotation=(0, 0, 0))


def local_plan(spec, prompt):
    query = prompt.casefold()
    operations = []
    target, note = resolve_device(prompt)
    if not spec.graph.components and target and re.search(CASE_WORDS, query):
        material = re.search(r"\b(petg|pla|abs|tpu)\b", query)
        operation = Operation(tool="create_device_case", case=CaseUpdate(device_id=target),
                              material=material[1].upper() if material else None)
        message = f"Built a fitted {DEVICES[target]['name']} case with verification tests." + (f" {note}" if note else "")
        return Decision(message=message, operations=[operation])
    environment = environment_from_text(prompt)
    from .system import request_from_prompt
    system = request_from_prompt(prompt) if not spec.graph.components else None
    if system:
        from .system import missing_inputs
        needs = missing_inputs(system, prompt)
        if needs:
            # Local mode has no research step, and item sizes are never assumed: ask for them.
            return Decision(message="To size the slots I need the real items: " + " ".join(needs) +
                            " For example: 24.26 mm wide, 1.75 mm thick, value 25 (cents).", operations=[])
        return Decision(message=f"Built {system.name.lower()} from the engineering specification: "
                                f"{', '.join(block.kind.replace('_', ' ') for block in system.blocks)}.",
                        operations=[Operation(tool="create_system_product", system=system)])
    modules = modules_in(prompt)
    if not spec.graph.components and modules and re.search(ELECTRONICS_WORDS, query):
        material = re.search(r"\b(petg|pla|abs|pa12)\b", query)
        operations = [Operation(tool="set_service_environment", environment=environment)] if environment else []
        operations.append(Operation(tool="create_electronics_enclosure", modules=modules,
                                    material=material[1].upper() if material else None))
        return Decision(message=f"Built an enclosure fitted around {len(modules)} electronics module(s) with "
                                "verification tests.", operations=operations)
    if environment and spec.graph.components:
        operations.append(Operation(tool="set_service_environment", environment=environment))
    if not spec.graph.components:
        families = [family for family, pattern in KEYWORDS.items() if re.search(pattern, query)]
        if not families:
            return Decision(message="Which prototype should we start with? Try a phone stand, Raspberry Pi case, sensor enclosure, desktop organizer, or electronics enclosure.", operations=[])
        family = "pi" if "pi" in families else families[0]
        operations.append(Operation(tool="create_project_specification", family=family, requirements=[prompt[:260]]))
    params = {}
    for name in ("width", "depth", "height", "wall"):
        wider = {"width": "wider", "depth": "deeper", "height": "taller", "wall": "thicker"}[name]
        relative = re.search(rf"(\d+(?:\.\d+)?)\s*mm\s+(?:{wider})", query)
        absolute = re.search(rf"(?:{name})(?:\s+(?:thickness|to|is|of|at))*\s*(\d+(?:\.\d+)?)", query)
        current = next((p.value for p in spec.parameters if p.key == name), None)
        if relative and current is not None:
            params[name] = current + float(relative[1])
        elif absolute:
            params[name] = float(absolute[1])
    angle = re.search(r"(\d{2}(?:\.\d+)?)\s*(?:°|deg\b|degrees?\b)", query)
    family_now = spec.family if spec.graph.components else next(
        (op.family for op in operations if op.tool == "create_project_specification"), None)
    if angle and family_now == "stand":
        params["angle"] = min(85.0, max(45.0, float(angle[1])))
    if params:
        operations.append(Operation(tool="set_dimensions", parameters=params))
    if "vent" in query and (spec.graph.components or "enclosure" in query):
        operations.append(Operation(tool="set_enclosure_options", ventilation=True))
    if re.search(r"mount(?:ing)?\s+holes|screw bosses", query):
        operations.append(Operation(tool="add_mounting_holes", enabled=True))
    if re.search(r"usb|connector|port", query):
        for side in ("left", "right"):
            if side in query:
                operations.append(Operation(tool="set_enclosure_options", connector_side=side))
    if (material := re.search(r"\b(petg|pla|abs|tpu|aluminum)\b", query)):
        value = material[1].capitalize() if material[1] == "aluminum" else material[1].upper()
        operations.append(Operation(tool="assign_material", material=value))
    if "replace" in query and "battery" in query and "small" in query:
        old = next((p for p in spec.graph.components if p.catalog_id in {"battery", "compact-battery"}), None)
        if old:
            operations += [Operation(tool="delete_component", component_id=old.id),
                           Operation(tool="place_hardware_component", catalog_id="compact-battery", position=old.position)]
    module = module_request(spec, query)
    if module:
        operations.append(module)
    elif spec.graph.components and re.search(r"\badd\b", query):
        for key, position in [("battery", (24, 0, 5)), ("sensor", (-23, 0, 5))]:
            if key in query:
                operations.append(Operation(tool="place_hardware_component", catalog_id=key, position=position))
    created = next((op.family for op in operations if op.tool == "create_project_specification"), None)
    if created:
        detail = f" with the rest at {params['angle']:g}° from horizontal" if "angle" in params else ""
        return Decision(message=f"Built from the {EXAMPLES[created][0]} parametric template{detail}. "
                                "Dimensions and material can be adjusted in chat or the properties panel.",
                        operations=operations)
    message = ("Applied the supported design changes." if operations else
               "Local design commands support named templates, dimensions in mm, materials, enclosure vents, mounting holes, and battery or sensor placement. Use the builder controls for more detailed edits.")
    return Decision(message=message, operations=operations)

