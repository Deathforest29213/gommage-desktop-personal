from typing import NotRequired, TypedDict

from constants import Category, OrderBy, Status


class SupplyTypeItem(TypedDict):
    id: int
    name: str
    manufacturer: str
    category: Category
    quantity: int


class AlcoholItem(TypedDict):
    purity_degree: float
    lab_usage: str | None


class ExtraItem(TypedDict):
    usage: str | None
    observation: str | None


class SuppliesRequestPage(TypedDict):
    supply_status: Status | None
    next: str | None
    order_by: OrderBy


class SupplyPayload(TypedDict):
    barcode: str
    name: str
    category: Category
    batch: str
    quantity: int
    manufacturer: str
    entry_date: str
    manufacturing_date: str
    expiration_date: str | None
    purity_degree: float
    lab_usage: str
    usage: str
    observation: str


class UpdateSupplyArgs(TypedDict):
    id: str
    payload: SupplyPayload


class RecordResponseItem(TypedDict):
    recorded_at: str
    user: str
    facility: str
    supply_name: str
    batch: str
    category: Category
    quantity: int


class RecordsResponsePage(TypedDict):
    count: int
    next: int | None
    previous: int | None
    results: list[RecordResponseItem]


class RecordsRequestPage(TypedDict):
    page: int
    page_size: NotRequired[int]


# New API typed dicts ---------------------------------------------------------


class SupplyFamily(TypedDict):
    id: str
    name: str
    description: str
    source: str
    unspsc_code: str
    attribute_schema: dict[str, object]


class SupplyFamilySeedResponse(TypedDict):
    count: int


class SupplyProductCreateRequest(TypedDict):
    name: str
    family_id: str
    manufacturer: str
    quantity: int
    unit: str
    critical_qty: NotRequired[int | None]
    attributes: dict[str, object]
    identifiers: NotRequired[list["SupplyIdentifierPayload"]]


class SupplyProductUpdateRequest(TypedDict, total=False):
    name: NotRequired[str]
    manufacturer: NotRequired[str]
    quantity: NotRequired[int]
    unit: NotRequired[str]
    critical_qty: NotRequired[int | None]
    attributes: NotRequired[dict[str, object]]
    family_id: NotRequired[str]


class SupplyIdentifierPayload(TypedDict):
    kind: str
    value: str


class SupplyIdentifierRequest(TypedDict):
    kind: str
    value: str


class SupplyIdentifier(TypedDict):
    id: int
    kind: str
    value: str
    created_at: str
    updated_at: str


class SupplyProductResponse(TypedDict):
    id: int
    name: str
    sku: str
    family_id: str
    manufacturer: str
    quantity: int
    unit: str
    critical_qty: int | None
    attributes: dict[str, object]
    created_at: str
    updated_at: str
    identifiers: list[SupplyIdentifier]


class SupplyProductListItem(TypedDict):
    id: int
    name: str
    sku: str
    family_id: str
    family_name: str
    manufacturer: str
    quantity: int
    unit: str
    critical_qty: int | None
    identifiers: list[SupplyIdentifier]


class SupplyProductListPage(TypedDict):
    count: int
    next: str | None
    previous: str | None
    results: list[SupplyProductListItem]


class SupplyLocationCreateRequest(TypedDict):
    name: str
    kind: str
    parent_id: int | None


class SupplyLocation(TypedDict):
    id: int
    name: str
    kind: str
    parent_id: int | None
    waste_location_id: NotRequired[int | None]


class SupplyLotCreateRequest(TypedDict):
    supply_id: int
    batch_code: str
    manufacturing_date: str | None
    expiration_date: str | None
    status: str
    notes: str | None
    location_id: int
    initial_quantity: int


class SupplyBatchUpdateRequest(TypedDict, total=False):
    status: NotRequired[str]
    notes: NotRequired[str | None]
    expiration_date: NotRequired[str | None]


class SupplyLotResponse(TypedDict):
    id: int
    supply_id: int
    batch_code: str
    manufacturing_date: str
    expiration_date: str
    status: str
    notes: str
    created_at: str
    updated_at: str


class SupplyItem(TypedDict, total=False):
    id: int
    supply_id: int
    supply_name: str
    sku: str
    family_id: str
    supply_qty: int | None
    supply_unit: str | None
    critical_qty: int | None
    batch_id: int
    batch_code: str
    expiration_date: str
    days_to_expire: int
    quantity: int
    reserved_qty: int | None
    location_id: int
    location_name: str
    is_critical: bool


class SupplyInventoryPage(TypedDict):
    count: int
    next: str | None
    previous: str | None
    results: list[SupplyItem]


class SupplyResolvedSupply(TypedDict):
    supply_id: int
    supply_name: str
    sku: str
    family_id: str
    supply_qty: int | None
    supply_unit: str | None


class SupplyInventoryResolveResponse(TypedDict):
    reference: str
    match_kind: str
    resolved_supply: SupplyResolvedSupply | None
    count: int
    truncated: bool
    results: list[SupplyItem]


class SupplyResiduesPage(TypedDict):
    count: int
    next: str | None
    previous: str | None
    results: list[SupplyItem]


class SupplyExpiringPage(TypedDict):
    count: int
    next: str | None
    previous: str | None
    results: list[SupplyItem]


class SupplyMovementLine(TypedDict):
    batch_id: int
    quantity: int
    from_location_id: NotRequired[int]
    to_location_id: NotRequired[int]


class SupplyMovementCreateRequest(TypedDict):
    movement_type: str
    lines: list[SupplyMovementLine]
    reference: NotRequired[str]
    notes: NotRequired[str]


class SupplyMovementResponse(TypedDict):
    movement_id: int
    movement_ids: NotRequired[list[int]]


class SupplyDispatchItemRequest(TypedDict):
    batch_id: int
    quantity: int


class SupplyDispatchItem(TypedDict):
    id: int
    dispatch_id: int
    batch_id: int
    quantity: int
    received_quantity: int
    status: str
    created_at: str
    updated_at: str


class SupplyDispatchCreateRequest(TypedDict):
    origin_id: int
    destination_id: int
    code: str | None
    items: list[SupplyDispatchItemRequest]


class SupplyDispatchResponse(TypedDict):
    id: int
    code: str | None
    origin_id: int
    destination_id: int
    status: str
    dispatched_at: str
    received_at: str | None
    created_at: str
    updated_at: str
    items: list[SupplyDispatchItem]


class SupplyDispatchConfirmItemRequest(TypedDict):
    item_id: int
    received_quantity: int
    status: str


class SupplyDispatchConfirmRequest(TypedDict):
    items: list[SupplyDispatchConfirmItemRequest]
