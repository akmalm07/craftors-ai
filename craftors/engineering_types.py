from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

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
    suggested_fixes: list[str] = Field(default_factory=list)
    automatic_repair: bool = False
    requires_user_approval: bool = False
    related_findings: list[str] = Field(default_factory=list)

