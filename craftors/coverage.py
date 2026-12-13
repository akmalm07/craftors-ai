"""Requested-function coverage: which functions the request names that the compiled design does not provide.

This is a deterministic cross-check of the request text against the design graph, so a function the agent did not
build is reported instead of being described as integrated. Detection is keyword based and deliberately narrow: it
flags functions that need hardware, firmware or geometry the design graph can show. It does not prove that a
present part performs the function.
"""
import re

from .catalog import CATALOG

NOUNS_AFTER_DISPLAY = r"(?!\s+(?:stand|case|shelf|shelves|rack|box|holder|cabinet|tray|mount|riser|dock))"
FUNCTIONS = [
    ("counting", r"\bcount(?:s|er|ers|ing|ed)?\b|\btall(?:y|ies)\b"),
    ("display", rf"\b(?:display(?:s|ed|ing)?|screens?|oled|lcd|readout|read-out)\b{NOUNS_AFTER_DISPLAY}"),
    ("sensing", r"\bsens(?:e|es|ed|ing|or|ors)\b|\bdetect(?:s|ed|ion|ing|or|ors)?\b"),
    ("lights", r"\bleds?\b|\blights?\s+up\b|\billuminat\w*|\bglow(?:s|ing)?\b|\bbacklit\b"),
    ("motion", r"\bmotori[sz]ed\b|\bmotors?\b|\bservos?\b"),
    ("text labels", r"\blab[ae]l(?:s|ed|led|ing)?\b|\bengrav\w*|\bemboss\w*|\blettering\b|\binscri\w*"),
]


def categories(spec):
    return {CATALOG.get(part.catalog_id, {}).get("category") for part in spec.graph.components
            if part.shape == "hardware"}


SYSTEM_FUNCTIONS = {
    "counting": ({"item_input"}, "Break-beam sensors on each slot feed the generated counting firmware."),
    "display": ({"display"}, "A display wired to the controller shows the firmware's output."),
    "sensing": ({"item_input", "temperature_sensor", "soil_moisture_sensor"},
                "Sensors are wired to the controller and read by the generated firmware."),
    "motion": ({"servo_dispenser", "water_pump"}, "The actuator is wired through the controller and driven by firmware."),
}


def assess(name, spec):
    """Status and reason for one requested function."""
    system = spec.engineering.system
    if system and name in SYSTEM_FUNCTIONS:
        kinds, reason = SYSTEM_FUNCTIONS[name]
        if kinds & {block.kind for block in system.blocks}:
            return "built", reason
    have = categories(spec)
    firmware = spec.engineering.firmware
    if name == "counting":
        if "Microcontrollers" in have and "Sensors" in have:
            if firmware:
                return "partial", (f"Electronics are placed, but the only generated firmware is {firmware.application}. "
                                   "Counting firmware is not generated.")
            return "partial", "A controller and sensor are placed, but no counting firmware is generated."
        return "not_built", "Counting needs a sensor per slot or compartment, a microcontroller and firmware. None are in this design."
    if name == "display":
        return ("built", "A display module is placed.") if "Displays" in have else (
            "not_built", "There is no display module in this design.")
    if name == "sensing":
        return ("built", "A sensor module is placed.") if "Sensors" in have else (
            "not_built", "There is no sensor in this design.")
    if name == "lights":
        return ("built", "An LED is placed.") if "LEDs" in have else ("not_built", "There is no LED in this design.")
    if name == "motion":
        return ("built", "A motor or servo is placed.") if have & {"Motors", "Servos"} else (
            "not_built", "There is no motor or servo in this design.")
    return "not_built", "Raised or engraved text cannot be modeled yet."


def coverage(prompt, spec):
    """One row per requested function: name, status (built, partial, not_built) and reason."""
    text = (prompt or "").casefold()
    rows = []
    for name, pattern in FUNCTIONS:
        if re.search(pattern, text):
            status, reason = assess(name, spec)
            rows.append({"function": name, "status": status, "reason": reason})
    return rows


def coverage_note(report):
    """A plain statement of requested functions this revision does not provide, for the chat answer."""
    rows = [row for row in (report or {}).get("findings", []) if row["code"] in {"REQUEST_NOT_BUILT", "REQUEST_PARTIAL"}]
    if not rows:
        return ""
    missing = "; ".join(row["message"] for row in rows)
    return f"Not built from your request: {missing}"
