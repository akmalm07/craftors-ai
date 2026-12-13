from datetime import date
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator
from .engineering_types import EngineeringSpec, SystemRequest

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,47}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Distance = Annotated[float, Field(ge=-2000, le=2000, allow_inf_nan=False)]
Size = Annotated[float, Field(ge=0.05, le=1000, allow_inf_nan=False)]
Angle = Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)]
Vec = tuple[Distance, Distance, Distance]
Rotation = tuple[Angle, Angle, Angle]
Dimensions = tuple[Size, Size, Size]
Material = Literal["PLA", "PETG", "ABS", "TPU", "PA12", "Resin", "Stainless Steel", "Aluminum", "Carbon Fiber", "PCB",
                   "Hardware"]
Family = Literal["stand", "pi", "sensor", "enclosure", "organizer", "custom"]


def normalize_color(value):
    if not isinstance(value, str):
        return value
    digits = value.strip().removeprefix("#")
    return f"#{digits.lower()}" if re.fullmatch(r"[0-9a-fA-F]{6}", digits) else value


Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-f]{6}$"), BeforeValidator(normalize_color),
                  Field(description="Six hex RGB digits, preferably with a leading #, such as #44dac4.")]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)


class Feature(Model):
    operation: Literal["box", "cylinder", "sphere", "cone", "extrude", "revolve", "fillet",
                       "chamfer", "shell", "hole", "pattern", "cutout", "boss"]
    combine: Literal["union", "difference", "intersection"] = "union"
    dimensions: Dimensions = (10, 10, 10)
    at: Vec = (0, 0, 0)
    radius: Size = 2
    amount: Size = 2
    angle: Annotated[float, Field(gt=0, le=360)] = 360
    profile: list[tuple[Distance, Distance]] = Field(default_factory=list, max_length=32)
    copies: int = Field(default=1, ge=1, le=12)
    pitch: Size = 4
    axis: Literal["x", "y"] = "x"
    direction: Literal["z", "x", "y"] = Field(default="z", description=(
        "Axis a cylinder, hole, boss, cone, pattern or extrusion points along. x and y cut side walls. The shape is "
        "built along +Z, turned so +Z becomes +X or +Y, then moved to at."))


class Parameter(Model):
    key: Key
    label: Label
    value: Size
    minimum: Size
    maximum: Size
    step: Size = 1

    @model_validator(mode="after")
    def check_range(self):
        if not self.minimum <= self.value <= self.maximum:
            unit = "°" if self.key == "angle" else " mm"
            raise ValueError(f"{self.label} must be between {self.minimum:g}{unit} and {self.maximum:g}{unit}.")
        return self


class CaseSpec(Model):
    """Bounded parameters for a fitted device case. All values are millimeters."""
    device_id: Key = Field(description="Reference device ID from the device registry, such as iphone-18-pro.")
    clearance: Annotated[float, Field(ge=0.05, le=1.5, description=(
        "Nominal gap to the device. 0.4 mm keeps a positive gap at the FDM worst-case tolerance."))] = 0.4
    wall: Annotated[float, Field(ge=0.8, le=4)] = 1.6
    back: Annotated[float, Field(ge=0.8, le=4)] = 1.4
    lip: Annotated[float, Field(ge=0, le=2.5, description="Screen-edge overhang that retains the device.")] = 0.9
    lip_thickness: Annotated[float, Field(ge=0.6, le=3)] = 1.0
    bumper: Annotated[float, Field(ge=0, le=6, description="Extra corner thickness for drop protection.")] = 2.0
    camera_margin: Annotated[float, Field(ge=0.3, le=5)] = 1.2
    camera_guard: Annotated[float, Field(ge=0, le=3, description="Rim depth below the camera lenses.")] = 0.5
    opening_margin: Annotated[float, Field(ge=0.3, le=4, description="Gap around button openings.")] = 1.0
    port_margin: Annotated[float, Field(ge=0.3, le=4, description=(
        "Gap around port, speaker and microphone openings. Omitted uses opening_margin."))] | None = None


Positive = Annotated[float, Field(ge=0, le=6)]


class CaseUpdate(Model):
    """Case values in an operation. Omitted values keep the current case's values."""
    device_id: Key | None = None
    clearance: Annotated[float, Field(ge=0.05, le=1.5)] | None = None
    wall: Annotated[float, Field(ge=0.8, le=4)] | None = None
    back: Annotated[float, Field(ge=0.8, le=4)] | None = None
    lip: Annotated[float, Field(ge=0, le=2.5)] | None = None
    lip_thickness: Annotated[float, Field(ge=0.6, le=3)] | None = None
    bumper: Positive | None = None
    camera_margin: Annotated[float, Field(ge=0.3, le=5)] | None = None
    camera_guard: Annotated[float, Field(ge=0, le=3)] | None = None
    opening_margin: Annotated[float, Field(ge=0.3, le=4)] | None = None
    port_margin: Annotated[float, Field(ge=0.3, le=4)] | None = None


OpeningId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,47}\.[a-z][a-z0-9_-]{0,31}$")]
Coin = Literal["quarter", "dime", "nickel", "penny", "half_dollar", "dollar"]


class CapSpec(Model):
    """A cap fitted to a named opening, such as tray.compartment-2. Its size and position are derived from the
    opening every time the design changes, so the cap stays seated when the host is resized."""
    opening_id: OpeningId = Field(description="Opening ID from the design's openings list.")
    thickness: Annotated[float, Field(ge=1.2, le=6)] = 2.4
    coin: Coin | None = Field(default=None, description="Cut a centered slot sized for this US coin.")
    slot: tuple[Size, Size] | None = Field(default=None, description=(
        "Centered slot length and width in mm for anything other than a listed coin. Omit for a solid cap."))


class Component(Model):
    id: Key
    name: Label
    shape: Literal["stand", "base", "lid", "tray", "hardware", "custom", "import", "device_case", "device"]
    material: Material = "PLA"
    color: Color | None = None
    position: Vec = (0, 0, 0)
    rotation: Rotation = (0, 0, 0)
    dimensions: Dimensions = (30, 30, 10)
    catalog_id: Key | None = None
    source: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}\.(step|stl|obj)$")] | None = None
    dependencies: list[Key] = Field(default_factory=list, max_length=20)
    features: list[Feature] = Field(default_factory=list, max_length=40)
    printable: bool = True
    case: CaseSpec | None = None
    cap: CapSpec | None = None

    @model_validator(mode="after")
    def check_shape(self):
        if self.cap and self.shape != "custom":
            raise ValueError("A fitted cap is a custom part.")
        if self.shape == "custom" and not self.features:
            raise ValueError("A custom part needs at least one feature.")
        if self.shape == "hardware" and not self.catalog_id:
            raise ValueError("Hardware needs a catalog entry.")
        if self.shape == "import" and not self.source:
            raise ValueError("An imported part needs a source artifact.")
        if self.shape in {"device_case", "device"}:
            from .devices import device
            if not self.case:
                raise ValueError("A device case needs case parameters with a device_id.")
            if self.features:
                raise ValueError("A fitted case is defined by its case parameters, not solid features.")
            device(self.case.device_id)
            if self.shape == "device" and self.printable:
                raise ValueError("A reference device is not printable.")
        elif self.case:
            raise ValueError("Case parameters apply only to device cases.")
        return self


IPCode = Literal["none", "IP20", "IP44", "IP54", "IP65", "IP67"]
Setting = Literal["indoor", "outdoor", "vehicle", "wearable", "industrial"]


class Fabrication(Model):
    """How the part will be made. Fit tests apply the tolerance at its worst case on every printed surface."""
    process: Literal["fdm", "sla", "mjf"] = "fdm"
    xy_tolerance: Annotated[float, Field(ge=0, le=0.6, description=(
        "Dimensional error of a printed surface in mm, per side. Typical: FDM 0.15, SLA 0.05, MJF 0.1."))] = 0.15


class ServiceEnvironment(Model):
    """Where the product is used. Environmental verification tests are derived from these values."""
    setting: Setting = "indoor"
    ambient_min_c: Annotated[float, Field(ge=-60, le=60)] = 0
    ambient_max_c: Annotated[float, Field(ge=-20, le=150)] = 40
    ip_target: IPCode = "none"
    load_n: Annotated[float, Field(ge=0, le=2000, description="Static press load on the largest panel.")] = 50
    vibration_hz: Annotated[float, Field(ge=0, le=2000, description="Highest excitation frequency, 0 for none.")] = 0
    uv_exposure: bool = False

    @model_validator(mode="after")
    def check_range(self):
        if self.ambient_min_c > self.ambient_max_c:
            raise ValueError("The minimum ambient temperature cannot exceed the maximum.")
        return self


class EnvironmentUpdate(Model):
    setting: Setting | None = None
    ambient_min_c: Annotated[float, Field(ge=-60, le=60)] | None = None
    ambient_max_c: Annotated[float, Field(ge=-20, le=150)] | None = None
    ip_target: IPCode | None = None
    load_n: Annotated[float, Field(ge=0, le=2000)] | None = None
    vibration_hz: Annotated[float, Field(ge=0, le=2000)] | None = None
    uv_exposure: bool | None = None
    process: Literal["fdm", "sla", "mjf"] | None = None
    xy_tolerance: Annotated[float, Field(ge=0, le=0.6)] | None = None


class Connection(Model):
    component_a: Key
    pin_a: Key
    component_b: Key
    pin_b: Key


class DesignGraph(Model):
    components: list[Component] = Field(default_factory=list, max_length=32)
    connections: list[Connection] = Field(default_factory=list, max_length=80)

    @model_validator(mode="after")
    def check_references(self):
        ids = {part.id for part in self.components}
        if len(ids) != len(self.components):
            raise ValueError("Component IDs must be unique.")
        for part in self.components:
            if set(part.dependencies) - (ids - {part.id}):
                raise ValueError(f"{part.name} has a missing or self-referential dependency.")
        if any({link.component_a, link.component_b} - ids for link in self.connections):
            raise ValueError("Wiring references a missing component.")
        return self


class Keyframe(Model):
    seconds: Annotated[float, Field(ge=0, le=30, allow_inf_nan=False)]
    offset: Vec = (0, 0, 0)
    rotation: Rotation = (0, 0, 0)


class MotionStudy(Model):
    component_id: Key
    kind: Literal["animation", "drop"]
    keyframes: list[Keyframe] = Field(default_factory=list, max_length=12)
    height_mm: Annotated[float, Field(ge=1, le=1000, allow_inf_nan=False)] | None = None
    restitution: Annotated[float, Field(ge=0, le=0.9, allow_inf_nan=False)] | None = None

    @model_validator(mode="after")
    def check_study(self):
        if self.kind == "animation":
            times = [frame.seconds for frame in self.keyframes]
            if len(times) < 2 or times[0] != 0 or any(a >= b for a, b in zip(times, times[1:])):
                raise ValueError("Animation needs two or more ordered keyframes starting at zero.")
            if self.height_mm is not None or self.restitution is not None:
                raise ValueError("Drop settings apply only to a gravity study.")
        elif self.keyframes or self.height_mm is None or self.restitution is None:
            raise ValueError("A gravity study needs height and restitution.")
        return self


class ModuleUse(Model):
    """An engineering module placed on the design. Its parts carry the instance prefix in their IDs."""
    module_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,79}$")]
    instance: Key
    host_id: Key | None = None
    position: Vec = (0, 0, 0)
    rotation: Rotation = (0, 0, 0)


class BlueprintRef(Model):
    """The parametric library generator a design came from. Changing a value regenerates its parts."""
    key: Key
    values: dict[Key, Size] = Field(default_factory=dict, max_length=20)


class ProductSpec(Model):
    schema_version: Literal[1, 2, 3, 4] = 4
    unit: Literal["mm"] = "mm"
    name: Label
    family: Family = "custom"
    description: str = Field(default="", max_length=1800)
    requirements: list[Annotated[str, StringConstraints(max_length=260)]] = Field(default_factory=list, max_length=16)
    assumptions: list[Annotated[str, StringConstraints(max_length=260)]] = Field(default_factory=list, max_length=16)
    parameters: list[Parameter] = Field(default_factory=list, max_length=20)
    mounts: bool = False
    ventilation: bool = False
    connector_side: Literal["left", "right", "none"] = "none"
    gasket: bool = Field(default=False, description="Seal groove and gasket in the enclosure lid joint.")
    sealed_ports: bool = Field(default=False, description="Port openings use IP-rated plugs or panel connectors.")
    fabrication: Fabrication = Field(default_factory=Fabrication)
    environment: ServiceEnvironment = Field(default_factory=ServiceEnvironment)
    graph: DesignGraph = Field(default_factory=DesignGraph)
    engineering: EngineeringSpec = Field(default_factory=EngineeringSpec)
    motion_studies: list[MotionStudy] = Field(default_factory=list, max_length=32)
    blueprint: BlueprintRef | None = None
    module_uses: list[ModuleUse] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def check_parameters(self):
        if len({p.key for p in self.parameters}) != len(self.parameters):
            raise ValueError("Parameter keys must be unique.")
        cases = {part.case.device_id: part.case for part in self.graph.components if part.shape == "device_case"}
        for part in self.graph.components:
            # A reference device is always placed by its case's parameters so fit tests measure the real assembly.
            if part.shape == "device" and part.case.device_id in cases and part.case != cases[part.case.device_id]:
                part.case = cases[part.case.device_id].model_copy()
        study_keys = {(study.component_id, study.kind) for study in self.motion_studies}
        part_ids = {part.id for part in self.graph.components}
        if len(study_keys) != len(self.motion_studies) or any(part_id not in part_ids for part_id, _ in study_keys):
            raise ValueError("Motion studies must reference unique existing components and study types.")
        return self


class Operation(Model):
    tool: Literal["create_project_specification", "create_pico_temperature_monitor", "set_dimensions", "assign_material", "create_component",
                  "modify_component", "delete_component", "create_primitive", "apply_boolean_operation",
                  "add_mounting_holes", "set_enclosure_options", "place_hardware_component",
                  "create_assembly", "inspect_geometry", "validate_design", "analyze_clearances",
                  "create_revision", "compare_revisions", "restore_revision", "repair_geometry", "export_model",
                  "set_part_color", "set_motion_study", "replace_feature", "delete_feature",
                  "create_device_case", "set_case_parameters", "create_electronics_enclosure",
                  "set_service_environment", "use_library_design", "add_module", "fit_lid",
                  "create_system_product"]
    component_id: Key | None = None
    family: Family | None = None
    name: Label | None = None
    requirements: list[str] | None = Field(default=None, max_length=16)
    parameters: dict[Key, Size] | None = Field(default=None, max_length=20)
    material: Material | None = None
    color: Color | None = None
    motion: MotionStudy | None = None
    component: Component | None = None
    feature: Feature | None = None
    feature_index: int | None = Field(default=None, ge=0, le=39)
    catalog_id: Key | None = None
    position: Vec | None = None
    rotation: Rotation | None = None
    dimensions: Dimensions | None = None
    enabled: bool | None = None
    ventilation: bool | None = None
    connector_side: Literal["left", "right", "none"] | None = None
    connections: list[Connection] | None = Field(default=None, max_length=80)
    revision_id: str | None = None
    format: Literal["step", "stl", "glb", "obj", "3mf", "dxf"] | None = None
    case: CaseUpdate | None = None
    cap: CapSpec | None = Field(default=None, description=(
        "For fit_lid: the opening to cover and optional coin or slot. The tool sizes and seats the cap itself."))
    system: SystemRequest | None = Field(default=None, description=(
        "create_system_product: the requested functions as blocks. Parts, pins, wiring, firmware and the enclosure "
        "are derived from it."))
    modules: list[Key] | None = Field(default=None, max_length=10, description=(
        "Catalog IDs of the electronics modules to place in a fitted enclosure."))
    gasket: bool | None = None
    sealed_ports: bool | None = None
    environment: EnvironmentUpdate | None = None
    module_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,79}$")] | None = Field(default=None, description=(
        "Engineering module ID from the module library, such as battery-door-2xaa-petg. add_module places it at "
        "position and rotation and cuts its mating opening into component_id, the host part."))


class ToolResult(Model):
    tool: str
    detail: str


class Decision(Model):
    message: str = Field(min_length=1, max_length=1600)
    operations: list[Operation] = Field(max_length=12)
    engineering: EngineeringSpec | None = None


FINISH_PROMPT = ("Finish this product to a minimum working, production-ready state: make every failing verification "
                 "test pass and resolve blocking findings. Do not add features or change the design intent.")


class JobRequest(Model):
    prompt: str = Field(default="", max_length=3000)
    mode: Literal["provider", "local"] = "provider"
    operations: list[Operation] = Field(default_factory=list, max_length=12)
    base_revision: str | None = None
    model: str | None = Field(default=None, max_length=100)
    profile_id: Key | None = None
    context_parts: list[Key] = Field(default_factory=list, max_length=12)
    verify: bool = False
    finish: bool = Field(default=False, description="Only repair the current design until its tests pass.")

    @model_validator(mode="after")
    def check_input(self):
        if self.finish:
            if self.operations or self.verify or self.context_parts or self.mode != "provider":
                raise ValueError("Finishing repairs the current design on its own.")
            self.prompt = FINISH_PROMPT
        if self.verify and (self.prompt.strip() or self.operations or self.profile_id or self.context_parts):
            raise ValueError("Verify the current revision as a separate operation.")
        if not self.verify and not self.prompt.strip() and not self.operations and not self.profile_id:
            raise ValueError("Enter a prompt or an engineering operation.")
        if self.context_parts and (not self.prompt.strip() or self.operations or len(set(self.context_parts)) != len(self.context_parts)):
            raise ValueError("Attach unique parts to a design prompt.")
        return self


class PrintSettings(Model):
    orientation: Rotation = (0, 0, 0)
    bed: Dimensions = (220, 220, 250)
    layer: Annotated[float, Field(ge=0.05, le=1)] = 0.2
    infill: Annotated[float, Field(ge=0, le=100)] = 20
    nozzle: Annotated[float, Field(ge=0.15, le=2)] = 0.4
    wall: Annotated[float, Field(ge=0.3, le=10)] = 1.2
    material: Material = "PLA"



# Production release inputs. Every value is bounded; documents never contain free-form provider output.
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
DocumentDate = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$"),
                         AfterValidator(lambda value: date.fromisoformat(value).isoformat())]


class Party(Model):
    name: Text
    address: Text
    contact: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


class Supplier(Party):
    id: Key
    kind: Literal["printing", "electronics", "hardware"]
    payment_terms: Text = "Net 30"
    incoterms: Literal["EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP", "FOB", "CIF"] = "DAP"
    lead_time_days: int = Field(default=14, ge=1, le=365)


class PartNumber(Model):
    """A buyer-supplied sourcing record for a BOM line, for parts the catalog lists as generic."""
    mpn: Text
    manufacturer: Text
    datasheet: Annotated[str, StringConstraints(pattern=r"^https://[^\s]{4,400}$")]
    alternates: list[Text] = Field(default_factory=list, max_length=6)
    lifecycle: Literal["active", "standard", "nrnd", "eol"] = Field(default="active", description=(
        "Buyer-declared lifecycle from the distributor. NRND and EOL parts fail the sourcing test."))


class Printer(Model):
    name: Text = "Generic FDM printer"
    bed: Dimensions = (256, 256, 256)
    nozzle: Annotated[float, Field(ge=0.15, le=2)] = 0.4
    layer: Annotated[float, Field(ge=0.05, le=1)] = 0.2


class NDATerms(Model):
    kind: Literal["mutual", "one_way"] = "mutual"
    governing_law: Text = "State of Delaware, USA"
    term_years: int = Field(default=3, ge=1, le=10)
    effective_date: DocumentDate


class ProductionInputs(Model):
    purpose: Literal["production", "first_article"] = "production"
    build_quantity: int = Field(ge=1, le=100000)
    scrap_percent: Annotated[float, Field(ge=0, le=50)] = 5
    currency: Literal["USD", "EUR", "GBP", "CAD", "AUD", "JPY"] = "USD"
    tax_percent: Annotated[float, Field(ge=0, le=30)] = 0
    delivery_date: DocumentDate
    buyer: Party
    ship_to: Text
    suppliers: list[Supplier] = Field(min_length=1, max_length=6)
    unit_prices: dict[Annotated[str, StringConstraints(max_length=80)], Annotated[float, Field(ge=0, le=1e6)]] = Field(
        default_factory=dict, max_length=80)
    part_numbers: dict[Annotated[str, StringConstraints(max_length=80)], PartNumber] = Field(
        default_factory=dict, max_length=40)
    printer: Printer = Field(default_factory=Printer)
    nda: NDATerms

    @model_validator(mode="after")
    def check_suppliers(self):
        if len({row.id for row in self.suppliers}) != len(self.suppliers):
            raise ValueError("Supplier IDs must be unique.")
        if self.purpose == "first_article" and (len(self.suppliers) != 1 or self.suppliers[0].kind != "printing"):
            raise ValueError("A first-article package requires one printing supplier.")
        return self


class PhysicalResult(Model):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_.-]{0,119}$")]
    result: Literal["PASS", "FAIL"]
    measured: Note = ""
    tester: Text
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class PhysicalResults(Model):
    results: list[PhysicalResult] = Field(min_length=1, max_length=60)


class ReleaseApproval(Model):
    approver: Text
    role: Text = "Engineering"


class NDASignature(Model):
    supplier_id: Key
    signed_by: Text
    customer_signed_by: Text
    nda_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    date: DocumentDate
