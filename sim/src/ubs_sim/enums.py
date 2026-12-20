"""Enumerations shared by the rules and the factory twin."""

from __future__ import annotations

from enum import StrEnum


class FlowStage(StrEnum):
    """Positions in the material flow, in process order (SPEC.md#process-flow)."""

    RAW_RECEIPT = "raw_receipt"
    PRE_CLEANING = "pre_cleaning"  # addable (add_process_step)
    CLEANING_CALIBRATION = "cleaning_calibration"
    GRINDING = "grinding"
    OPTICAL_SORTING = "optical_sorting"  # addable
    STEEPING = "steeping"  # only when needed: maturity or fungus
    PRIMING = "priming"  # addable; all lots
    PELLETING = "pelleting"  # includes drying
    STORAGE = "storage"
    COATING = "coating"  # to order, all year
    PACKING = "packing"  # all year
    PALLETIZING = "palletizing"
    SHIPPING = "shipping"

    @property
    def order(self) -> int:
        return _FLOW_ORDER[self]

    @property
    def has_lines(self) -> bool:
        """True for process steps run on machine lines; False for buffer/storage stages."""
        return self in LINE_STAGES


_FLOW_ORDER = {stage: i for i, stage in enumerate(FlowStage)}

# The locked process steps: every plant has them, and they cannot be removed.
LOCKED_STAGES: frozenset[FlowStage] = frozenset(
    {
        FlowStage.CLEANING_CALIBRATION,
        FlowStage.GRINDING,
        FlowStage.STEEPING,
        FlowStage.PELLETING,
        FlowStage.COATING,
        FlowStage.PACKING,
        FlowStage.PALLETIZING,
    }
)
# Process steps the team may add to the flow (add_process_step), each at its own place,
# and remove again while no machine stands on its lines (remove_process_step).
ADDABLE_STAGES: frozenset[FlowStage] = frozenset(
    {FlowStage.PRE_CLEANING, FlowStage.OPTICAL_SORTING, FlowStage.PRIMING}
)
# Where an added step may stand: the step it follows (the first is the default). It
# stands directly after that step, before the step's germination test.
ADDABLE_PLACES: dict[FlowStage, tuple[FlowStage, ...]] = {
    FlowStage.PRE_CLEANING: (FlowStage.RAW_RECEIPT,),
    FlowStage.OPTICAL_SORTING: (FlowStage.GRINDING, FlowStage.CLEANING_CALIBRATION),
    FlowStage.PRIMING: (FlowStage.STEEPING,),
}
# Every stage run on machine lines.
LINE_STAGES: frozenset[FlowStage] = LOCKED_STAGES | ADDABLE_STAGES
# Steps only some lots go through (steeping: lots that need it).
OPTIONAL_STAGES: frozenset[FlowStage] = frozenset({FlowStage.STEEPING})
# Steps that run all year; the others only run in the campaign window.
YEAR_ROUND_STAGES: frozenset[FlowStage] = frozenset(
    {FlowStage.COATING, FlowStage.PACKING, FlowStage.PALLETIZING}
)


class I45Requirement(StrEnum):
    """The seven measurable Industry 4.5 requirements (SPEC.md#industry-45)."""

    MACHINE_DATA = "machine_data"  # 1: 100 % of critical machines deliver data automatically
    NO_MANUAL_ENTRY = "no_manual_entry"  # 2: no manual registrations in production
    LOT_TRACEABILITY = "lot_traceability"  # 3: full lot traceability without manual work
    INLINE_QUALITY = "inline_quality"  # 4: inline quality measurement on key parameters
    PREDICTIVE_MAINTENANCE = "predictive_maintenance"  # 5: on bottleneck machines
    ERP_TO_LINE = "erp_to_line"  # 6: ERP to line without manual entry
    ENERGY_PER_TON = "energy_per_ton"  # 7: energy measured per ton


class MachineCategory(StrEnum):
    PROCESS = "process"  # does the step's work; defines line capacity
    CONVEYING = "conveying"
    SAMPLING = "sampling"  # continuous sampling incl. sample division
    INLINE_SENSOR = "inline_sensor"
    LAB_INSTRUMENT = "lab_instrument"  # CT, spectral, ...; stands in the analysis lab
    OTHER = "other"


class MachineStatus(StrEnum):
    PLANNED = "planned"  # not ordered
    ON_ORDER = "on_order"  # ordered, not delivered
    IN_STORAGE = "in_storage"  # delivered, waiting for install_start_round
    COMMISSIONING = "commissioning"  # installed, in setup and stress test
    WAITING_FOR_UTILITIES = "waiting_for_utilities"  # commissioned, utility capacity short
    OPERATIONAL = "operational"


class AtexZone(StrEnum):
    """Dust explosion zone classification (or equipment rating for a zone)."""

    NONE = "none"
    ZONE_22 = "zone_22"
    ZONE_21 = "zone_21"
    ZONE_20 = "zone_20"

    @property
    def severity(self) -> int:
        return _ATEX_SEVERITY[self]


_ATEX_SEVERITY = {AtexZone.NONE: 0, AtexZone.ZONE_22: 1, AtexZone.ZONE_21: 2, AtexZone.ZONE_20: 3}


class ZoneKind(StrEnum):
    RAW_RECEIPT = "raw_receipt"
    PRODUCTION = "production"
    WAREHOUSE = "warehouse"
    ANALYSIS_LAB = "analysis_lab"
    UTILITIES = "utilities"
    OFFICE = "office"
    SHIPPING = "shipping"
    OTHER = "other"


class GateKind(StrEnum):
    TRUCK_DOCK = "truck_dock"
    OVERHEAD_DOOR = "overhead_door"
    PERSONNEL = "personnel"


class BufferKind(StrEnum):
    BIN = "bin"
    SILO = "silo"
    BAG_STORE = "bag_store"
    WAREHOUSE = "warehouse"


class UtilityKind(StrEnum):
    HEAT = "heat"  # kW thermal
    POWER = "power"  # kW electric
    COMPRESSED_AIR = "compressed_air"  # Nm3/h
    EXTRACTION = "extraction"  # m3/h dust extraction


class LotStatus(StrEnum):
    QUEUED = "queued"  # waiting in a buffer for the next step
    PROCESSING = "processing"  # on a line
    GERMINATION_HOLD = "germination_hold"  # waiting for germination tests
    STORED = "stored"
    SHIPPED = "shipped"
    REJECTED = "rejected"
    WRITTEN_OFF = "written_off"  # not pelleted before the next campaign's raw seed arrived


class Origin(StrEnum):
    FR = "FR"
    IT = "IT"


class WageClass(StrEnum):
    BLUE_COLLAR = "blue_collar"
    WHITE_COLLAR = "white_collar"
    MANAGEMENT = "management"
    CONSULTANT = "consultant"


class StaffRole(StrEnum):
    PROJECT_MANAGER = "project_manager"
    PROCESS_ENGINEER = "process_engineer"
    AUTOMATION_OT_ENGINEER = "automation_ot_engineer"
    CONTROLLER = "controller"
    DATA_ML_DEVELOPER = "data_ml_developer"
    MAINTENANCE_MANAGER = "maintenance_manager"
    RISK_MANAGER = "risk_manager"
    SHIFT_SUPERVISOR = "shift_supervisor"
    CONSULTANT = "consultant"
    OPERATOR = "operator"


class CostCenter(StrEnum):
    PROJECT = "project"  # paid from the EUR 30 million capex budget
    OPERATIONS = "operations"  # opex; not paid from the budget, part of cost per unit


class CapexCategory(StrEnum):
    MACHINES = "machines"
    CONSTRUCTION = "construction"
    UTILITIES = "utilities"
    PROJECT_STAFF = "project_staff"
    CONSULTANTS = "consultants"
    OTHER = "other"


class OpexCategory(StrEnum):
    OPERATIONS_STAFF = "operations_staff"  # maintenance manager, shift supervisors, operators
    ENERGY = "energy"
    MAINTENANCE = "maintenance"
    RAW_MATERIAL = "raw_material"  # raw seed bought, at its genetic line's price
    STORAGE = "storage"
    MATERIALS = "materials"  # pelleting material, seed treatment, packaging of lots sold
    WRITE_OFF = "write_off"  # the materials of lots stopped (lost seed itself is not)
    OTHER = "other"
