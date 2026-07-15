"""Connect QuickBooks products to physical Voodoo targets and warehouse bins.

QuickBooks knows products, SKUs, and quantities but is not a bin-level warehouse
system.  The small customer-owned CSV makes that missing relationship visible
and easy to edit.  :class:`ItemLocationMap` is also a clean extension point: a
larger site can replace its lookup with a WMS, database, or API while preserving
the :meth:`ItemLocationMap.resolve` result contract.

The file is loaded once at startup.  Preview and validate changes, then restart
the service to use new rows.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import MappingError

_TRUE = {"1", "true", "yes", "on", "y"}


@dataclass(frozen=True, slots=True)
class ResolvedLocation:
    """The one Voodoo target and display metadata selected for an item.

    Exactly one of ``device_id`` and ``location`` is populated.  ``source_row``
    is the human-friendly CSV line number, which makes a surprising resolution
    straightforward to trace.
    """

    device_id: str | None
    location: str | None
    bin: str | None
    warehouse: str | None
    barcode: str | None
    mapped_sku: str | None
    mapped_item_name: str | None
    source_row: int


@dataclass(frozen=True, slots=True)
class _ItemMapRow:
    """One normalized CSV row, including outbound and receiving choices."""

    row_number: int
    realm_id: str
    item_id: str
    sku: str
    item_name: str
    device_id: str
    location: str
    bin: str
    warehouse: str
    receive_device_id: str
    receive_location: str
    receive_bin: str
    barcode: str
    enabled: bool


class ItemLocationMap:
    """Resolve QBO products to Voodoo targets and physical bins.

    QuickBooks Online tracks products and quantities but does not provide a
    general-purpose bin master suitable for pick-to-light. This file is the
    explicit customer-owned bridge between accounting items and the warehouse.
    """

    def __init__(self, path: str | Path):
        """Load and validate the mapping at ``path`` for repeated fast lookups."""

        self.path = Path(path)
        self.rows = self._load()

    def _load(self) -> list[_ItemMapRow]:
        """Read normalized rows while retaining useful original line numbers.

        ``utf-8-sig`` accepts ordinary UTF-8 and spreadsheet exports containing
        a byte-order mark.  A row may identify an item by ID, SKU, or name; ID
        remains the most stable choice when it is available.
        """

        if not self.path.is_file():
            raise MappingError(f"item-location mapping file not found: {self.path}")
        rows: list[_ItemMapRow] = []
        with self.path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise MappingError("item-location CSV has no header")
            for row_number, raw in enumerate(reader, start=2):
                normalized = {str(k or "").strip(): str(v or "").strip() for k, v in raw.items()}
                enabled_raw = normalized.get("enabled", "true").lower()
                enabled = enabled_raw in _TRUE if enabled_raw else True
                row = _ItemMapRow(
                    row_number=row_number,
                    realm_id=normalized.get("realm_id", "*") or "*",
                    item_id=normalized.get("item_id", ""),
                    sku=normalized.get("sku", ""),
                    item_name=normalized.get("item_name", ""),
                    device_id=normalized.get("device_id", ""),
                    location=normalized.get("location", ""),
                    bin=normalized.get("bin", ""),
                    warehouse=normalized.get("warehouse", ""),
                    receive_device_id=normalized.get("receive_device_id", ""),
                    receive_location=normalized.get("receive_location", ""),
                    receive_bin=normalized.get("receive_bin", ""),
                    barcode=normalized.get("barcode", ""),
                    enabled=enabled,
                )
                if not any((row.item_id, row.sku, row.item_name)):
                    raise MappingError(
                        f"item-location CSV row {row_number} needs item_id, sku, or item_name"
                    )
                rows.append(row)
        return rows

    @staticmethod
    def _eq(left: str | None, right: str) -> bool:
        """Compare non-empty identifiers without case or surrounding whitespace."""

        return bool(left and right) and left.strip().casefold() == right.strip().casefold()

    def resolve(
        self,
        *,
        realm_id: str,
        item_id: str | None,
        sku: str | None,
        item_name: str | None,
        direction: str = "outbound",
    ) -> ResolvedLocation | None:
        """Find the best target for one QBO item and workflow direction.

        Item ID outranks SKU, which outranks item name.  Within an identity
        match, an exact QuickBooks ``realm_id`` outranks the ``*`` wildcard.
        Equal scores use the first CSV row, keeping results deterministic while
        still making duplicate identifiers worth cleaning up.

        Receiving fields fall back independently to their outbound counterpart.
        Consequently, changing target *kind* requires care: an outbound
        ``device_id`` plus only ``receive_location`` resolves both fields and is
        rejected.  Use the same target kind for both directions or adapt this
        resolver when a site needs cross-kind overrides.
        """

        candidates: list[tuple[int, _ItemMapRow]] = []
        for row in self.rows:
            if not row.enabled:
                continue
            # Realm points break ties within the larger identity score; they do
            # not allow a name match to outrank an Item ID match.
            realm_score = 20 if row.realm_id == realm_id else 5 if row.realm_id in {"", "*"} else 0
            if not realm_score:
                continue
            identity_score = 0
            if self._eq(item_id, row.item_id):
                identity_score = 300
            elif self._eq(sku, row.sku):
                identity_score = 200
            elif self._eq(item_name, row.item_name):
                identity_score = 100
            if identity_score:
                candidates.append((realm_score + identity_score, row))
        if not candidates:
            return None
        candidates.sort(key=lambda item: (-item[0], item[1].row_number))
        row = candidates[0][1]
        inbound = direction.strip().lower() in {"inbound", "receive", "receiving", "putaway"}
        # Each receiving field falls back independently.  The exactly-one check
        # below catches ambiguous combinations before any physical command.
        device_id = row.receive_device_id if inbound and row.receive_device_id else row.device_id
        location = row.receive_location if inbound and row.receive_location else row.location
        bin_name = row.receive_bin if inbound and row.receive_bin else row.bin
        if bool(device_id) == bool(location):
            if device_id and location:
                raise MappingError(
                    f"item-location CSV row {row.row_number} sets both device_id and location"
                )
            if not device_id and not location:
                raise MappingError(
                    f"item-location CSV row {row.row_number} has no usable Voodoo target"
                )
        return ResolvedLocation(
            device_id=device_id or None,
            location=location or None,
            bin=bin_name or None,
            warehouse=row.warehouse or None,
            barcode=row.barcode or None,
            mapped_sku=row.sku or None,
            mapped_item_name=row.item_name or None,
            source_row=row.row_number,
        )

    def describe(self) -> dict[str, Any]:
        """Return non-sensitive map metadata for readiness and discovery tools."""

        enabled = sum(1 for row in self.rows if row.enabled)
        realms = sorted({row.realm_id for row in self.rows})
        return {
            "path": str(self.path),
            "rows": len(self.rows),
            "enabled": enabled,
            "realms": realms,
        }
