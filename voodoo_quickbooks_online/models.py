"""Validated JSON shapes at the QuickBooks/Voodoo HTTP boundary.

Pydantic models turn ordinary request dictionaries into predictable Python
objects before a device lights or an order changes.  FastAPI automatically
turns validation failures into clear HTTP 422 responses.  Models allow extra
fields where Voodoo payloads are intentionally extensible and forbid them in
small control envelopes where a typo should be reported immediately.
"""

from __future__ import annotations

from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator


class DeviceCommand(BaseModel):
    """One instruction for an exact Voodoo device or a Location Alias.

    Common display fields are explicit for validation and editor help.  Extra
    Voodoo fields are allowed, so adding a supported optional feature usually
    requires only a mapping/configuration change.
    """

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    # Choose an exact device OR a location alias.  AliasChoices accepts common
    # source-system capitalizations while exposing one Python attribute.
    device_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("device_id", "deviceid", "deviceID", "DeviceID"),
    )
    location: str | None = None

    # These defaults provide a useful green flash for two minutes.  A mapping
    # can override only the fields that matter for its workflow.
    command: str = "flash"
    line1: str | None = None
    line2: str | None = None
    line3: str | None = None
    line4: str | None = None
    line5: str | None = None
    seconds: int = Field(default=120, ge=0)
    color: str | None = "g"
    sound: str | None = "none"

    # The nonce travels back in device callbacks and correlates the response
    # with the QBO transaction and line that created this command.
    nonce: str | None = None

    # Optional display/scanning hints pass through when a rule supplies them.
    quantity: int | None = None
    barcode: str | None = None
    qrcode: str | None = None
    arrow: str | None = None
    icon: str | None = None

    @model_validator(mode="after")
    def validate_target(self) -> DeviceCommand:
        """Require exactly one target and normalize its surrounding whitespace."""

        device = (self.device_id or "").strip()
        location = (self.location or "").strip()
        if not device and not location:
            raise ValueError("each command needs device_id or location")
        if device and location:
            raise ValueError("use either device_id or location, not both")
        self.device_id = device or None
        self.location = location or None
        return self

    def to_voodoo_payload(self) -> dict[str, Any]:
        """Build the JSON body for the selected Voodoo endpoint.

        ``device_id`` chooses the singular endpoint URL, so it is removed from
        the body.  A ``location`` remains in the JSON because the plural
        ``devices/`` endpoint uses that alias to resolve a physical target.
        """

        data = self.model_dump(exclude_none=True)
        data.pop("device_id", None)
        return data


class CommandBatchRequest(BaseModel):
    """A caller-supplied batch containing at least one direct command."""

    model_config = ConfigDict(extra="forbid")

    # A stable event ID makes retries recognizable.  The HTTP
    # X-Idempotency-Key header supplies the same role and takes precedence.
    event_id: str | None = None
    commands: list[DeviceCommand] = Field(min_length=1)


class VoodooOrderItem(BaseModel):
    """One product line that a picker will fulfill in a Voodoo Order.

    At least one human- or machine-readable identity is required.  Upper- and
    lower-case SKU/UPC inputs are accepted, while outgoing Voodoo JSON uses the
    API's expected upper-case field names.
    """

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    # Human-readable and scannable identifiers.  Supplying all values available
    # from QBO makes the resulting pick task easier to understand.
    name: str | None = None
    description: str | None = None
    sku: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SKU", "sku"),
        serialization_alias="SKU",
    )
    upc: str | None = Field(
        default=None,
        validation_alias=AliasChoices("UPC", "upc"),
        serialization_alias="UPC",
    )
    # Voodoo Orders use non-negative integer quantities.  Direct commands can
    # still display a fractional QBO quantity as text.
    ordered_quantity: int = Field(ge=0)
    quantity_fulfilled: int = Field(default=0, ge=0)
    warehouse_location: str | None = None
    deviceid: str | None = Field(
        default=None,
        validation_alias=AliasChoices("deviceid", "device_id", "deviceID", "DeviceID"),
    )

    @field_validator("name", "sku", "upc", mode="before")
    @classmethod
    def normalize_identity_text(cls, value: Any) -> Any:
        """Strip identity text so whitespace cannot masquerade as a product name."""

        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def validate_identity(self) -> VoodooOrderItem:
        """Reject an item that a picker and the API cannot identify."""

        if not any((self.name, self.sku, self.upc)):
            raise ValueError("an order item needs at least one of name, SKU, or UPC")
        return self


class VoodooShipment(BaseModel):
    """A named, non-empty group of items within a Voodoo Order."""

    model_config = ConfigDict(extra="allow")

    shipment_number: str = Field(min_length=1)
    items: list[VoodooOrderItem] = Field(min_length=1)

    @field_validator("shipment_number", mode="before")
    @classmethod
    def normalize_shipment_number(cls, value: Any) -> Any:
        """Trim the required shipment identity before length validation."""

        return value.strip() if isinstance(value, str) else value


class VoodooOrder(BaseModel):
    """An order using either shipments or one top-level item list.

    Supporting both shapes makes the starter adaptable to simple and grouped
    workflows.  Requiring exactly one prevents an ambiguous API request.
    """

    model_config = ConfigDict(extra="allow")

    order_number: str = Field(min_length=1)
    # Most QBO mappings in this repository use one generated shipment, while
    # direct integrations may prefer the simpler top-level item collection.
    shipments: list[VoodooShipment] | None = Field(default=None, min_length=1)
    items: list[VoodooOrderItem] | None = Field(default=None, min_length=1)

    @field_validator("order_number", mode="before")
    @classmethod
    def normalize_order_number(cls, value: Any) -> Any:
        """Trim the required Order identity before length validation."""

        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_contents(self) -> VoodooOrder:
        """Require exactly one of ``shipments`` and ``items``."""

        if (self.shipments is None) == (self.items is None):
            raise ValueError("provide exactly one of shipments or items")
        return self

    def to_voodoo_payload(self) -> dict[str, Any]:
        """Serialize with Voodoo field aliases and omit absent optional values."""

        return self.model_dump(by_alias=True, exclude_none=True)


class OrderSyncRequest(BaseModel):
    """Request to create/replace an order and optionally launch it."""

    model_config = ConfigDict(extra="forbid")

    event_id: str | None = None
    order: VoodooOrder
    # Independent switches let one shape cover initial creation, replacement
    # after a QBO update, and immediate launch without custom endpoint code.
    replace_existing: bool = True
    launch: bool = False


class OrderActionRequest(BaseModel):
    """Optional event identity for a launch or abort request."""

    model_config = ConfigDict(extra="forbid")

    event_id: str | None = None


class QBOEntityRequest(BaseModel):
    """Ask the adapter to fetch and process one QBO entity manually.

    ``rule=None`` allows every matching rule; naming a rule is useful for a
    controlled test.  ``operation`` simulates the event operation used by rule
    filters, and ``event_id`` gives the request a stable retry identity.
    """

    model_config = ConfigDict(extra="forbid")

    rule: str | None = None
    operation: str = "Manual"
    event_id: str | None = None


class CDCRequest(BaseModel):
    """Request QuickBooks Change Data Capture for selected entity types.

    ``changed_since`` is an ISO-8601 watermark within Intuit's CDC history
    window.  With ``process=False`` the response is inspection-only; enabling
    it also queues recognized records for normal worker processing.
    """

    model_config = ConfigDict(extra="forbid")

    entities: list[str] = Field(default_factory=lambda: ["Invoice", "SalesReceipt", "Estimate"])
    changed_since: str
    process: bool = False
