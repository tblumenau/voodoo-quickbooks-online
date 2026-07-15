"""Translate QuickBooks entities into predictable Voodoo actions.

This is the adapter's main business-mapping layer.  It is intentionally pure:
the functions read dictionaries and configuration and return normalized action
dictionaries, but they do not contact QuickBooks or Voodoo.  That makes mapping
easy to preview offline and safe to customize before enabling live traffic.

The path is: flatten QBO lines, normalize their product/quantity fields, resolve
each product through the customer CSV, render friendly templates, then return
one of four modes: direct commands, a Voodoo Order, order lifecycle actions, or
a low-stock command.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from .errors import MappingError
from .item_map import ItemLocationMap, ResolvedLocation
from .rules import QBORule, RuleSet


class _SafeFormat(dict[str, Any]):
    """Render an unknown ``{placeholder}`` as an empty string.

    This makes optional fields convenient in customer templates.  It also means
    a misspelled placeholder can appear blank instead of raising, so the offline
    mapping preview should be part of every rule change.
    """

    def __missing__(self, key: str) -> str:
        """Supply an empty value for a template key that is not available."""

        return ""


@dataclass(slots=True)
class NormalizedLine:
    """The QBO line fields needed by every mapping mode.

    Quantities and prices use :class:`~decimal.Decimal` instead of binary floats
    so values such as ``0.1`` retain their exact accounting representation.
    ``index`` follows the flattened item-line list; ``line_id`` preserves the
    QBO identifier when one is supplied.
    """

    index: int
    line_id: str
    item_id: str | None
    item_name: str | None
    sku: str | None
    description: str | None
    quantity: Decimal
    unit_price: Decimal | None
    item_type: str | None

    @property
    def quantity_text(self) -> str:
        """Return a non-scientific quantity string suitable for a display."""

        value = self.quantity.normalize()
        return format(value, "f")

    @property
    def integer_quantity(self) -> int | None:
        """Return an integer only when the QBO quantity is exactly integral."""

        if self.quantity == self.quantity.to_integral_value():
            return int(self.quantity)
        return None


def _decimal(value: Any, *, default: Decimal | None = None) -> Decimal | None:
    """Convert a QBO number safely, preserving a caller-selected empty default."""

    if value is None or value == "":
        return default
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise MappingError(f"invalid quantity or price value {value!r}") from exc


def _flatten_lines(lines: list[Any]) -> list[dict[str, Any]]:
    """Return supported item lines, recursively expanding QBO group lines.

    Sales and item-based purchase lines have product/quantity detail that this
    example can map.  Subtotals, descriptions, and account-based expense lines
    are deliberately ignored because they do not identify a physical item.
    """

    result: list[dict[str, Any]] = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        group = line.get("GroupLineDetail")
        if isinstance(group, dict) and isinstance(group.get("Line"), list):
            result.extend(_flatten_lines(group["Line"]))
            continue
        if "SalesItemLineDetail" in line or "ItemBasedExpenseLineDetail" in line:
            result.append(line)
    return result


def extract_transaction_lines(
    entity: dict[str, Any],
    *,
    item_loader: Callable[[str], dict[str, Any]] | None = None,
) -> list[NormalizedLine]:
    """Normalize positive-quantity item lines from one QBO transaction.

    QBO transaction lines usually contain an Item reference but may omit its
    SKU and type.  When ``item_loader`` is supplied, each distinct Item is read
    once and cached for this transaction.  Omitting the loader remains useful
    for fully offline previews whose sample references already contain enough
    identity information.
    """

    cache: dict[str, dict[str, Any]] = {}
    result: list[NormalizedLine] = []
    for index, line in enumerate(_flatten_lines(entity.get("Line") or [])):
        detail = line.get("SalesItemLineDetail") or line.get("ItemBasedExpenseLineDetail") or {}
        if not isinstance(detail, dict):
            continue
        ref = detail.get("ItemRef") or {}
        if not isinstance(ref, dict):
            ref = {}
        item_id = str(ref.get("value") or "").strip() or None
        item_name = str(ref.get("name") or "").strip() or None
        quantity = _decimal(detail.get("Qty"), default=Decimal("1"))
        if quantity is None or quantity <= 0:
            continue
        unit_price = _decimal(detail.get("UnitPrice"), default=None)
        item_info: dict[str, Any] = {}
        if item_id and item_loader:
            if item_id not in cache:
                cache[item_id] = item_loader(item_id)
            item_info = cache[item_id]
        sku = str(item_info.get("Sku") or "").strip() or None
        item_name = item_name or str(item_info.get("Name") or "").strip() or None
        item_type = str(item_info.get("Type") or "").strip() or None
        result.append(
            NormalizedLine(
                index=index,
                line_id=str(line.get("Id") or index),
                item_id=item_id,
                item_name=item_name,
                sku=sku,
                description=str(line.get("Description") or "").strip() or None,
                quantity=quantity,
                unit_price=unit_price,
                item_type=item_type,
            )
        )
    return result


def _party_name(entity: dict[str, Any], key: str) -> str:
    """Read a customer/vendor reference in QBO's common ``name``/``value`` shape."""

    ref = entity.get(key) or {}
    if isinstance(ref, dict):
        return str(ref.get("name") or ref.get("value") or "").strip()
    return ""


def _format(template: Any, values: dict[str, Any]) -> Any:
    """Render one string template while leaving non-string configuration intact."""

    if not isinstance(template, str):
        return template
    return template.format_map(_SafeFormat(values)).strip()


def _target_values(location: ResolvedLocation) -> dict[str, Any]:
    """Expose resolved location fields under friendly YAML placeholder names."""

    return {
        "device_id": location.device_id or "",
        "location": location.location or "",
        "bin": location.bin or "",
        "warehouse": location.warehouse or "",
        "barcode": location.barcode or "",
        "mapped_sku": location.mapped_sku or "",
        "mapped_item_name": location.mapped_item_name or "",
    }


class TransactionMapper:
    """Map a selected QBO rule and entity into a normalized action.

    ``item_loader`` is an optional boundary to the QBO Item API.  Injecting it
    keeps this class testable and lets offline callers work without a network.
    The returned dictionaries are validated by the web layer before any Voodoo
    side effect occurs.
    """

    def __init__(
        self,
        rules: RuleSet,
        item_map: ItemLocationMap,
        *,
        item_loader: Callable[[str, str], dict[str, Any]] | None = None,
    ) -> None:
        """Store the rule/map dependencies and optional QBO Item lookup."""

        self.rules = rules
        self.item_map = item_map
        self.item_loader = item_loader

    def _base_values(
        self,
        *,
        realm_id: str,
        entity_type: str,
        entity: dict[str, Any],
        operation: str,
        event_id: str | None,
    ) -> dict[str, Any]:
        """Build transaction-wide values available to every string template.

        Templates may use ``realm_id``, ``entity_type``, ``entity_id``,
        ``doc_number``, ``txn_date``, ``customer``, ``vendor``, ``operation``,
        ``event_id``, and ``sync_token``.
        """

        return {
            "realm_id": realm_id,
            "entity_type": entity_type,
            "entity_id": str(entity.get("Id") or ""),
            "doc_number": str(entity.get("DocNumber") or entity.get("Id") or ""),
            "txn_date": str(entity.get("TxnDate") or ""),
            "customer": _party_name(entity, "CustomerRef"),
            "vendor": _party_name(entity, "VendorRef"),
            "operation": operation,
            "event_id": event_id or "",
            "sync_token": str(entity.get("SyncToken") or "0"),
        }

    def _resolve_line(
        self,
        realm_id: str,
        line: NormalizedLine,
        direction: str,
    ) -> ResolvedLocation | None:
        """Resolve one normalized line through the customer item-location map."""

        return self.item_map.resolve(
            realm_id=realm_id,
            item_id=line.item_id,
            sku=line.sku,
            item_name=line.item_name,
            direction=direction,
        )

    def _line_values(
        self,
        base: dict[str, Any],
        line: NormalizedLine,
        target: ResolvedLocation,
    ) -> dict[str, Any]:
        """Combine transaction, line, and target values for command templates.

        In addition to base values, templates can use ``line_index``,
        ``line_id``, ``item_id``, ``item_name``, ``sku``, ``description``,
        ``qty``/``quantity``, ``unit_price``, ``item_type``, ``device_id``,
        ``location``, ``bin``, ``warehouse``, ``barcode``, and mapped item names.
        """

        values = {
            **base,
            **_target_values(target),
            "line_index": line.index,
            "line_id": line.line_id,
            "item_id": line.item_id or "",
            "item_name": line.item_name or "",
            "sku": line.sku or target.mapped_sku or line.item_name or line.item_id or "",
            "description": line.description or "",
            "qty": line.quantity_text,
            "quantity": line.quantity_text,
            "unit_price": format(line.unit_price, "f") if line.unit_price is not None else "",
            "item_type": line.item_type or "",
        }
        return values

    def _load_lines(self, realm_id: str, entity: dict[str, Any]) -> list[NormalizedLine]:
        """Normalize transaction lines and explain when none are actionable."""

        loader = None
        if self.item_loader:

            def loader(item_id: str) -> dict[str, Any]:
                """Bind this transaction's realm to the injected two-argument loader."""

                return self.item_loader(realm_id, item_id)

        lines = extract_transaction_lines(entity, item_loader=loader)
        if not lines:
            raise MappingError("QuickBooks transaction has no positive-quantity item lines")
        return lines

    def map_rule(
        self,
        rule: QBORule,
        *,
        realm_id: str,
        entity_type: str,
        entity: dict[str, Any],
        operation: str,
        event_id: str | None,
    ) -> dict[str, Any]:
        """Dispatch one rule to its small, action-specific mapper.

        To add a genuinely new action mode, validate its name in ``rules.py``,
        add a mapper alongside the methods below, and teach ``app.execute_mapped``
        how to validate and execute the normalized result.
        """

        if rule.action == "direct":
            return self._map_direct(rule, realm_id, entity_type, entity, operation, event_id)
        if rule.action == "order":
            return self._map_order(rule, realm_id, entity_type, entity, operation, event_id)
        if rule.action == "order_actions":
            return self._map_order_actions(rule, realm_id, entity_type, entity, operation, event_id)
        if rule.action == "low_stock":
            return self._map_low_stock(rule, realm_id, entity_type, entity, operation, event_id)
        raise MappingError(f"unsupported QBO rule action {rule.action!r}")

    def _map_direct(
        self,
        rule: QBORule,
        realm_id: str,
        entity_type: str,
        entity: dict[str, Any],
        operation: str,
        event_id: str | None,
    ) -> dict[str, Any]:
        """Create one independent Voodoo command for each mapped item line.

        ``on_unmapped: skip`` keeps usable lines and reports the skipped ones;
        ``error`` rejects the complete transaction.  A stable nonce includes the
        QBO entity, line, and ``SyncToken`` so later device callbacks can be
        correlated with the exact entity version that produced the light.
        """

        base = self._base_values(
            realm_id=realm_id,
            entity_type=entity_type,
            entity=entity,
            operation=operation,
            event_id=event_id,
        )
        lines = self._load_lines(realm_id, entity)
        on_unmapped = str(rule.config.get("on_unmapped", "skip")).lower()
        if on_unmapped not in {"skip", "error"}:
            raise MappingError("on_unmapped must be skip or error")
        specs = rule.config.get("command") or {}
        if not isinstance(specs, dict):
            raise MappingError(f"QBO rule {rule.name!r} command must be a mapping")
        commands: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        for line in lines:
            target = self._resolve_line(realm_id, line, rule.direction)
            if target is None:
                # Retaining these identifiers in ``skipped`` turns a missing CSV
                # row into an actionable setup result instead of a silent omission.
                detail = {
                    "line_id": line.line_id,
                    "item_id": line.item_id,
                    "sku": line.sku,
                    "item_name": line.item_name,
                    "reason": "not present in item_locations.csv",
                }
                if on_unmapped == "skip":
                    skipped.append(detail)
                    continue
                raise MappingError(f"unmapped QuickBooks item on line {line.line_id}: {detail}")
            values = self._line_values(base, line, target)
            command: dict[str, Any] = {
                "device_id": target.device_id,
                "location": target.location,
                "command": _format(specs.get("command", "flash"), values),
                "seconds": int(rule.config.get("seconds", 120)),
                "color": _format(rule.config.get("color", "g"), values),
                "sound": _format(rule.config.get("sound", "none"), values),
            }
            for key in (
                "line1",
                "line2",
                "line3",
                "line4",
                "line5",
                "barcode",
                "qrcode",
                "arrow",
                "icon",
            ):
                template = specs.get(key)
                if template is None:
                    continue
                value = _format(template, values)
                if value != "":
                    command[key] = value
            if rule.config.get("send_quantity", True) and line.integer_quantity is not None:
                command["quantity"] = line.integer_quantity
            nonce_template = specs.get("nonce")
            # Customers can provide their own correlation format.  The default
            # is deterministic and changes with QBO's entity-version SyncToken.
            command["nonce"] = (
                _format(nonce_template, values)
                if nonce_template
                else (
                    f"qbo:{realm_id}:{entity_type}:{base['entity_id']}:"
                    f"line:{line.line_id}:sync:{base['sync_token']}"
                )
            )
            command = {key: value for key, value in command.items() if value not in {None, ""}}
            commands.append(command)
        if not commands:
            # ``ignored`` is a successful no-op rather than a remote failure.
            # Operators can inspect ``skipped`` and add map rows incrementally.
            return {
                "mode": "ignored",
                "rule": rule.name,
                "reason": "all transaction lines were unmapped",
                "skipped": skipped,
            }
        return {
            "mode": "direct",
            "rule": rule.name,
            "event_id": event_id,
            "commands": commands,
            "skipped": skipped,
        }

    def _map_order(
        self,
        rule: QBORule,
        realm_id: str,
        entity_type: str,
        entity: dict[str, Any],
        operation: str,
        event_id: str | None,
    ) -> dict[str, Any]:
        """Build one validated Voodoo Order from all mapped transaction lines.

        Orders represent a complete multi-line workflow, so an Order rule should
        normally set ``on_unmapped: error`` explicitly; the supplied Order rule
        does. The shared YAML default is ``skip`` and otherwise applies to every
        action. Quantities must be integers because that is the Voodoo Order
        contract. ``replace_existing`` and ``launch`` remain independent YAML
        switches, making update and immediate-pick behavior easy to adapt.

        The generated order identity omits mutable ``SyncToken`` so an updated
        Invoice can replace the same Voodoo Order instead of creating a new one.
        """

        base = self._base_values(
            realm_id=realm_id,
            entity_type=entity_type,
            entity=entity,
            operation=operation,
            event_id=event_id,
        )
        lines = self._load_lines(realm_id, entity)
        order_number = _format(
            rule.config.get("order_number", "QBO-{realm_id}-{entity_type}-{entity_id}"),
            base,
        )
        shipment_number = (
            _format(rule.config.get("shipment_number", "{doc_number}"), base) or order_number
        )
        items: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        on_unmapped = str(rule.config.get("on_unmapped", "error")).lower()
        for line in lines:
            target = self._resolve_line(realm_id, line, rule.direction)
            if target is None:
                detail = {"line_id": line.line_id, "item_id": line.item_id, "reason": "unmapped"}
                if on_unmapped == "skip":
                    skipped.append(detail)
                    continue
                raise MappingError(f"unmapped QuickBooks item on line {line.line_id}")
            if line.integer_quantity is None:
                # Direct display commands may show a fraction as text, but an
                # Order must never silently round an accounting quantity.
                raise MappingError(
                    f"Voodoo Orders require integer quantity; line {line.line_id} has "
                    f"{line.quantity_text}"
                )
            values = self._line_values(base, line, target)
            item: dict[str, Any] = {
                "name": line.item_name or target.mapped_item_name or line.sku or line.item_id,
                "SKU": line.sku or target.mapped_sku or line.item_name or line.item_id,
                "description": line.description,
                "ordered_quantity": line.integer_quantity,
                "quantity_fulfilled": 0,
                "warehouse_location": target.location or target.bin,
                "deviceid": target.device_id,
                "voodoo_nonce": (
                    f"qbo:{realm_id}:{entity_type}:{base['entity_id']}:line:{line.line_id}"
                ),
            }
            if target.barcode:
                item["UPC"] = target.barcode
            item = {key: value for key, value in item.items() if value not in {None, ""}}
            extra = rule.config.get("order_item") or {}
            if isinstance(extra, dict):
                # Extra configured fields make the example adaptable to newer
                # or site-specific Voodoo Order attributes without Python edits.
                for key, template in extra.items():
                    value = _format(template, values)
                    if value != "":
                        item[key] = value
            items.append(item)
        if not items:
            raise MappingError("QBO order rule produced no Voodoo order items")
        order = {
            "order_number": order_number,
            "voodoo_nonce": f"qbo:{realm_id}:{entity_type}:{base['entity_id']}",
            "shipments": [
                {
                    "shipment_number": shipment_number,
                    "voodoo_nonce": (
                        f"qbo:{realm_id}:{entity_type}:{base['entity_id']}:shipment:{shipment_number}"
                    ),
                    "items": items,
                }
            ],
        }
        return {
            "mode": "order",
            "rule": rule.name,
            "event_id": event_id,
            "order": order,
            "replace_existing": bool(rule.config.get("replace_existing", True)),
            "launch": bool(rule.config.get("launch", False)),
            "skipped": skipped,
        }

    def _map_order_actions(
        self,
        rule: QBORule,
        realm_id: str,
        entity_type: str,
        entity: dict[str, Any],
        operation: str,
        event_id: str | None,
    ) -> dict[str, Any]:
        """Resolve a stable order number and validate lifecycle actions.

        This mode is useful for a void/delete event whose full QBO transaction
        may no longer be readable.  Actions run in configured order; the sample
        commonly aborts before deleting.
        """

        base = self._base_values(
            realm_id=realm_id,
            entity_type=entity_type,
            entity=entity,
            operation=operation,
            event_id=event_id,
        )
        order_number = _format(
            rule.config.get("order_number", "QBO-{realm_id}-{entity_type}-{entity_id}"),
            base,
        )
        actions = [str(value).lower() for value in rule.config.get("actions", ["abort", "delete"])]
        if any(value not in {"launch", "abort", "delete"} for value in actions):
            raise MappingError("order_actions may contain only launch, abort, and delete")
        return {
            "mode": "order_actions",
            "rule": rule.name,
            "event_id": event_id,
            "order_number": order_number,
            "actions": actions,
        }

    def _map_low_stock(
        self,
        rule: QBORule,
        realm_id: str,
        entity_type: str,
        entity: dict[str, Any],
        operation: str,
        event_id: str | None,
    ) -> dict[str, Any]:
        """Create one visual alert when on-hand quantity is at/below a threshold.

        Omitting a rule-level ``threshold`` uses the QBO Item ``ReorderPoint``.
        The nonce includes ``SyncToken``, so another Item update while still low
        is a distinct alert.  A site that needs exactly one alert per threshold
        crossing can replace this small method with stateful crossing logic.
        """

        item_id = str(entity.get("Id") or "")
        sku = str(entity.get("Sku") or "").strip() or None
        item_name = str(entity.get("Name") or "").strip() or None
        on_hand = _decimal(entity.get("QtyOnHand"), default=Decimal("0")) or Decimal("0")
        configured_threshold = rule.config.get("threshold")
        threshold = (
            _decimal(configured_threshold, default=Decimal("0"))
            if configured_threshold is not None
            else _decimal(entity.get("ReorderPoint"), default=Decimal("0"))
        ) or Decimal("0")
        # Equality is intentionally alert-worthy: the command is suppressed only
        # when stock is strictly above the configured/reorder threshold.
        if on_hand > threshold:
            return {
                "mode": "ignored",
                "rule": rule.name,
                "reason": f"QtyOnHand {on_hand} is above threshold {threshold}",
            }
        target = self.item_map.resolve(
            realm_id=realm_id,
            item_id=item_id,
            sku=sku,
            item_name=item_name,
            direction=rule.direction,
        )
        if target is None:
            raise MappingError(f"low-stock item {item_id} is not present in item_locations.csv")
        base = self._base_values(
            realm_id=realm_id,
            entity_type=entity_type,
            entity=entity,
            operation=operation,
            event_id=event_id,
        )
        values = {
            **base,
            **_target_values(target),
            "item_id": item_id,
            "sku": sku or item_name or item_id,
            "item_name": item_name or "",
            "qty": format(on_hand.normalize(), "f"),
            "quantity": format(on_hand.normalize(), "f"),
            "reorder_point": format(threshold.normalize(), "f"),
        }
        specs = rule.config.get("command") or {}
        command = {
            "device_id": target.device_id,
            "location": target.location,
            "command": _format(specs.get("command", "flash"), values),
            "seconds": int(rule.config.get("seconds", 120)),
            "color": _format(rule.config.get("color", "r"), values),
            "sound": _format(rule.config.get("sound", "beep"), values),
            "nonce": f"qbo:{realm_id}:Item:{item_id}:sync:{base['sync_token']}",
        }
        for key in ("line1", "line2", "line3", "line4", "line5", "barcode", "icon"):
            if key in specs:
                value = _format(specs[key], values)
                if value:
                    command[key] = value
        command = {key: value for key, value in command.items() if value not in {None, ""}}
        return {
            "mode": "direct",
            "rule": rule.name,
            "event_id": event_id,
            "commands": [command],
            "skipped": [],
        }
