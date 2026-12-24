from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

class EngineeringModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


Subsystem = Literal["mechanical", "electronics", "firmware", "software", "pcb"]
Status = Literal["PASS", "FAIL", "WARNING", "UNKNOWN", "NOT_APPLICABLE", "PHYSICAL_TEST_REQUIRED"]
RequirementKind = Literal["functional", "dimension", "material", "budget", "manufacturing", "electrical",
                          "firmware", "software", "performance", "battery", "decision", "rejected", "assumption", "issue"]
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")]


class RequirementInput(EngineeringModel):
    text: Annotated[str, Field(min_length=1, max_length=500)]
    category: RequirementKind = "functional"
    parameter: Literal["width", "depth", "height", "wall", "material", "profile_id"] | None = None
    value: float | str | None = None
    comparison: Literal["eq", "gte", "lte"] = "eq"
    source_message_id: str | None = None
    supersedes: str | None = None


class EngineeringPlan(EngineeringModel):
    summary: str = Field(min_length=1, max_length=900)
    intent: Literal["build", "revise", "explain", "clarify"] = "build"
    template_family: Literal["stand", "pi", "sensor", "enclosure", "organizer", "custom"] | None = None
    subsystems: list[Subsystem] = Field(default_factory=list, max_length=5)
    requirements: list[RequirementInput] = Field(default_factory=list, max_length=20)
    assumptions: list[str] = Field(default_factory=list, max_length=12)
    questions: list[str] = Field(default_factory=list, max_length=5)
    research_queries: list[str] = Field(default_factory=list, max_length=6)
    steps: list[str] = Field(default_factory=list, max_length=12)
    target_device: str | None = Field(default=None, max_length=80, description=(
        "The exact device a fitted accessory such as a case, sleeve or mount must fit, for example 'iPhone 18 Pro'."))


TestKind = Literal["fit_no_interference", "fit_clearance", "access_opening", "retention_lip", "insertion_strain",
                   "drop_energy", "mass_limit", "extent_limit", "wall_minimum", "watertight", "static_stress",
                   "ingress_protection", "thermal_rise", "temperature_rating", "vibration_resonance", "uv_resistance",
                   "power_budget", "snap_fit_strain", "beam_bending"]
Bound = Annotated[float, Field(ge=-5000, le=5000, allow_inf_nan=False)]


class Beam(EngineeringModel):
    """A rectangular cantilever: a snap arm, hook, bracket arm or clip. Millimeters."""
    length_mm: float = Field(ge=0.5, le=1000)
    thickness_mm: float = Field(ge=0.2, le=200, description="Section depth in the bending direction.")
    width_mm: float = Field(ge=0.2, le=1000)
    deflection_mm: float | None = Field(default=None, ge=0, le=100, description="Snap undercut the arm must clear.")
    taper: float = Field(default=1.0, ge=0.5, le=1.0, description="Tip thickness over root thickness.")


class VerificationTest(EngineeringModel):
    """A declarative test executed by the deterministic geometry and physics verifier. It is data, not code."""
    id: Identifier
    kind: TestKind
    title: str = Field(min_length=1, max_length=160)
    rationale: str = Field(default="", max_length=300)
    origin: Literal["ai", "default"] = "ai"
    component_id: Identifier | None = None
    reference_id: Identifier | None = None
    feature: Identifier | None = None
    axis: Literal["x", "y", "z"] | None = None
    minimum: Bound | None = None
    maximum: Bound | None = None
    drop_height_mm: float | None = Field(default=None, ge=100, le=3000)
    safety_factor: float | None = Field(default=None, ge=1, le=5)
    load_n: float | None = Field(default=None, ge=0, le=5000, description="Static load for a stress test.")
    ip_code: Literal["IP20", "IP44", "IP54", "IP65", "IP67"] | None = None
    beam: "Beam | None" = Field(default=None, description="Cantilever geometry for snap_fit_strain and beam_bending.")

    @model_validator(mode="after")
    def check_range(self):
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("A test minimum cannot exceed its maximum.")
        return self


class VerificationPlan(EngineeringModel):
    summary: str = Field(min_length=1, max_length=600)
    tests: list[VerificationTest] = Field(default_factory=list, max_length=16)

    @field_validator("tests", mode="before")
    @classmethod
    def drop_invalid_tests(cls, rows):
        """Discard individually invalid proposals, such as contradictory bounds, and keep the rest."""
        if not isinstance(rows, list):
            return rows
        kept = []
        for row in rows[:16]:
            try:
                kept.append(VerificationTest.model_validate(row))
            except ValueError:
                continue
        return kept


class FirmwareSpec(EngineeringModel):
    target: Literal["rp2040-pico"]
    controller_id: Identifier
    application: Literal["temperature-serial"]
    sample_ms: int = Field(default=1000, ge=250, le=60000)


class PowerBudget(EngineeringModel):
    available_ma: float = Field(gt=0, le=100000)
    peak_load_ma: float = Field(gt=0, le=100000)
    average_load_ma: float = Field(gt=0, le=100000)
    usable_capacity_mah: float | None = Field(default=None, gt=0, le=1000000)
    target_runtime_hours: float | None = Field(default=None, gt=0, le=100000)
    source: str = Field(min_length=1, max_length=240)


class PCBConstraints(EngineeringModel):
    layers: int = Field(ge=1, le=64)
    copper_oz: float = Field(gt=0, le=10)
    trace_width: float | None = Field(default=None, gt=0, le=15)
    trace_spacing: float | None = Field(default=None, gt=0, le=15)
    requires_factory_programming: bool = False
    programming_interface: Literal["swd", "usb", "uart", "spi", "none"] | None = None


BlockKind = Literal["item_input", "display", "temperature_sensor", "soil_moisture_sensor", "water_pump",
                    "servo_dispenser", "button"]


class CountedItem(EngineeringModel):
    """A flat object a slot accepts and counts: a coin, token, chip, card or ticket. Its size is not built in: the
    request states it or research finds it, and source_url records where it came from."""
    name: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._()'-]*$")
    width_mm: float = Field(ge=6.5, le=80, description="Largest dimension across the slot (a disc's diameter).")
    thickness_mm: float = Field(ge=0.8, le=20)
    length_mm: float | None = Field(default=None, ge=6.5, le=100, description=(
        "Extent in the falling direction when it differs from width_mm (a card standing on its short edge). "
        "Omit for a disc."))
    value: int = Field(default=0, ge=0, le=10_000_000, description=(
        "Value of one item in the smallest unit of the block's value display (cents for US dollars). 0 counts "
        "items without a value."))
    source_url: str | None = Field(default=None, max_length=400, description="Where the dimensions were found.")


class SystemBlock(EngineeringModel):
    """One requested function. The synthesizer turns it into parts, pins, firmware and geometry."""
    kind: BlockKind
    count: int = Field(default=1, ge=1, le=8)
    items: list[CountedItem] = Field(default_factory=list, max_length=6, description=(
        "item_input only: one item per slot, in slot order, each with its measured size."))
    value_prefix: str | None = Field(default=None, max_length=4, pattern=r'^[^"\x5c]*$', description=(
        "item_input: printed before the total value, such as $."))
    value_decimals: int = Field(default=0, ge=0, le=3, description=(
        "item_input: decimal places of the value unit (2 when values are in cents)."))
    threshold: float | None = Field(default=None, ge=-40, le=2000, description=(
        "soil_moisture_sensor: water below this raw reading (200 dry to 2000 wet). temperature_sensor: alert above "
        "this temperature in °C."))
    interval_s: int | None = Field(default=None, ge=1, le=604800, description=(
        "Sampling period for sensors, or the feeding period for servo_dispenser."))
    run_s: int | None = Field(default=None, ge=1, le=120, description="water_pump: maximum run per watering.")
    purpose: Literal["manual_feed", "reset_total", "general"] | None = None


class SystemRequest(EngineeringModel):
    """The unified engineering specification: the single source the CAD, wiring, BOM and firmware derive from."""
    name: str = Field(default="Electromechanical product", min_length=1, max_length=80)
    blocks: list[SystemBlock] = Field(min_length=1, max_length=10)
    controller: Literal["esp32-devkit"] = "esp32-devkit"
    power: Literal["usb"] = "usb"
    # Revisions saved before carrier boards existed have no value here and keep their jumper wiring.
    interconnect: Literal["jumpers", "carrier_pcb"] = Field(default="jumpers", description=(
        "carrier_pcb: a routed two-layer board the controller plugs into, with a labeled header per module. Use it "
        "for new products unless the user asks for jumper wires, a breadboard or no PCB. jumpers: loose wires."))
    material: Literal["PLA", "PETG", "ABS"] = "PETG"


class EngineeringSpec(EngineeringModel):
    subsystems: list[Subsystem] = Field(default_factory=list, max_length=5)
    profile_id: Identifier | None = None
    firmware: FirmwareSpec | None = None
    companion: Literal["serial-logger"] | None = None
    protocol: Literal["usb-cdc-jsonl-v1"] | None = None
    power: PowerBudget | None = None
    pcb: PCBConstraints | None = None
    assembly_steps: list[Annotated[str, Field(max_length=350)]] = Field(default_factory=list, max_length=24)
    open_issues: list[Annotated[str, Field(max_length=350)]] = Field(default_factory=list, max_length=20)
    verification_tests: list[VerificationTest] = Field(default_factory=list, max_length=40)
    system: SystemRequest | None = None


class Finding(EngineeringModel):
    id: str
    code: str
    status: Status
    severity: Literal["info", "warning", "error"]
    category: Literal["mechanical", "electronics", "firmware", "software", "manufacturing", "requirements"]
    message: str
    component_id: str | None = None
    artifact: str | None = None
    requirement_id: str | None = None
    actual: object = None
    expected: object = None
    unit: str | None = None
    manufacturer: str | None = None
    process: str | None = None
    rule_id: str | None = None
    source_url: str | None = None
    evidence: str | None = None
    # Where the check happened, in world millimetres (Z up), so the Verify run can animate it: a falling item's path,
    # a beam line, an opening. Display data only; the verdict is in status, actual and expected.
    scene: dict[str, object] | None = None
    suggested_fixes: list[str] = Field(default_factory=list)
    automatic_repair: bool = False
    requires_user_approval: bool = False
    related_findings: list[str] = Field(default_factory=list)

