from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from voodoo_quickbooks_online.errors import MappingError
from voodoo_quickbooks_online.item_map import ItemLocationMap
from voodoo_quickbooks_online.rules import RuleSet
from voodoo_quickbooks_online.transactions import TransactionMapper, extract_transaction_lines


@pytest.fixture
def mapper(repo_root: Path) -> TransactionMapper:
    return TransactionMapper(
        RuleSet(repo_root / "config/qbo_rules.yaml"),
        ItemLocationMap(repo_root / "config/item_locations.csv"),
    )


def test_extract_sales_lines_skips_subtotal(invoice) -> None:
    lines = extract_transaction_lines(invoice)
    assert len(lines) == 2
    assert lines[0].item_id == "101"
    assert lines[0].quantity == Decimal("2")
    assert lines[0].integer_quantity == 2


def test_extract_group_lines() -> None:
    entity = {
        "Line": [
            {
                "GroupLineDetail": {
                    "Line": [
                        {
                            "Id": "7",
                            "Description": "inside",
                            "SalesItemLineDetail": {
                                "ItemRef": {"value": "101", "name": "Widget A"},
                                "Qty": 1,
                            },
                        }
                    ]
                }
            }
        ]
    }
    assert extract_transaction_lines(entity)[0].line_id == "7"


def test_extract_hydrates_item() -> None:
    entity = {
        "Line": [
            {
                "SalesItemLineDetail": {
                    "ItemRef": {"value": "101"},
                    "Qty": 1,
                }
            }
        ]
    }
    lines = extract_transaction_lines(
        entity,
        item_loader=lambda _item_id: {"Sku": "ABC", "Name": "Hydrated", "Type": "Inventory"},
    )
    assert lines[0].sku == "ABC"
    assert lines[0].item_name == "Hydrated"
    assert lines[0].item_type == "Inventory"


@pytest.mark.parametrize("qty", [0, -1, "0"])
def test_extract_skips_nonpositive_quantity(qty) -> None:
    entity = {"Line": [{"SalesItemLineDetail": {"ItemRef": {"value": "1"}, "Qty": qty}}]}
    assert extract_transaction_lines(entity) == []


def test_extract_rejects_bad_quantity() -> None:
    entity = {"Line": [{"SalesItemLineDetail": {"ItemRef": {"value": "1"}, "Qty": "bad"}}]}
    with pytest.raises(MappingError):
        extract_transaction_lines(entity)


def test_direct_mapping(invoice, mapper: TransactionMapper) -> None:
    rule = mapper.rules.get("invoice_created_direct")
    result = mapper.map_rule(
        rule,
        realm_id="R",
        entity_type="Invoice",
        entity=invoice,
        operation="Manual",
        event_id="E",
    )
    assert result["mode"] == "direct"
    assert len(result["commands"]) == 2
    first = result["commands"][0]
    assert first["device_id"] == "DEMO-DEVICE-001"
    assert first["line1"] == "VR-WIDGET-A  x2"
    assert first["quantity"] == 2
    assert first["nonce"].endswith("line:1:sync:2")
    second = result["commands"][1]
    assert second["location"] == "PICK-B-02-03"


def test_direct_mapping_skips_unmapped(invoice, mapper: TransactionMapper) -> None:
    invoice["Line"].append(
        {
            "Id": "99",
            "Description": "Unknown",
            "SalesItemLineDetail": {"ItemRef": {"value": "999", "name": "Unknown"}, "Qty": 1},
        }
    )
    result = mapper.map_rule(
        mapper.rules.get("invoice_created_direct"),
        realm_id="R",
        entity_type="Invoice",
        entity=invoice,
        operation="Manual",
        event_id="E",
    )
    assert len(result["commands"]) == 2
    assert result["skipped"][0]["item_id"] == "999"


def test_direct_mapping_all_unmapped_is_ignored(mapper: TransactionMapper) -> None:
    entity = {
        "Id": "1",
        "Line": [
            {
                "Id": "1",
                "SalesItemLineDetail": {"ItemRef": {"value": "999", "name": "Nope"}, "Qty": 1},
            }
        ],
    }
    result = mapper.map_rule(
        mapper.rules.get("invoice_created_direct"),
        realm_id="R",
        entity_type="Invoice",
        entity=entity,
        operation="Manual",
        event_id="E",
    )
    assert result["mode"] == "ignored"


def test_no_item_lines_raise(mapper: TransactionMapper) -> None:
    with pytest.raises(MappingError):
        mapper.map_rule(
            mapper.rules.get("invoice_created_direct"),
            realm_id="R",
            entity_type="Invoice",
            entity={"Id": "1", "Line": []},
            operation="Manual",
            event_id="E",
        )


def _enabled_rule(tmp_path: Path, text: str, name: str):
    path = tmp_path / "rules.yaml"
    path.write_text(text)
    return RuleSet(path).get(name), RuleSet(path)


def test_order_mapping(repo_root: Path, invoice, tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "rules:\n"
        "- name: order\n  entity: Invoice\n  operations: [Manual]\n  action: order\n"
        "  direction: outbound\n  order_number: 'QBO-{realm_id}-{entity_id}'\n"
        "  shipment_number: '{doc_number}'\n  replace_existing: true\n  launch: true\n"
    )
    rules = RuleSet(path)
    mapper = TransactionMapper(rules, ItemLocationMap(repo_root / "config/item_locations.csv"))
    result = mapper.map_rule(
        rules.get("order"),
        realm_id="R",
        entity_type="Invoice",
        entity=invoice,
        operation="Manual",
        event_id="E",
    )
    assert result["mode"] == "order"
    assert result["order"]["order_number"] == "QBO-R-239"
    assert len(result["order"]["shipments"][0]["items"]) == 2
    assert result["order"]["shipments"][0]["items"][0]["SKU"] == "VR-WIDGET-A"
    assert result["launch"] is True


def test_order_rejects_fractional_qty(repo_root: Path, invoice, tmp_path: Path) -> None:
    invoice["Line"][0]["SalesItemLineDetail"]["Qty"] = 1.5
    path = tmp_path / "rules.yaml"
    path.write_text(
        "rules:\n- name: order\n  entity: Invoice\n  operations: [Manual]\n"
        "  action: order\n  direction: outbound\n"
    )
    rules = RuleSet(path)
    mapper = TransactionMapper(rules, ItemLocationMap(repo_root / "config/item_locations.csv"))
    with pytest.raises(MappingError, match="integer quantity"):
        mapper.map_rule(
            rules.get("order"),
            realm_id="R",
            entity_type="Invoice",
            entity=invoice,
            operation="Manual",
            event_id="E",
        )


def test_order_actions(repo_root: Path, tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "rules:\n- name: cleanup\n  entity: Invoice\n  operations: [Delete]\n"
        "  action: order_actions\n  order_number: 'QBO-{realm_id}-{entity_id}'\n"
        "  actions: [abort, delete]\n"
    )
    rules = RuleSet(path)
    mapper = TransactionMapper(rules, ItemLocationMap(repo_root / "config/item_locations.csv"))
    result = mapper.map_rule(
        rules.get("cleanup"),
        realm_id="R",
        entity_type="Invoice",
        entity={"Id": "239"},
        operation="Delete",
        event_id="E",
    )
    assert result["order_number"] == "QBO-R-239"
    assert result["actions"] == ["abort", "delete"]


def test_order_actions_reject_unknown(repo_root: Path, tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "rules:\n- name: bad\n  entity: Invoice\n  operations: [Delete]\n"
        "  action: order_actions\n  actions: [explode]\n"
    )
    rules = RuleSet(path)
    mapper = TransactionMapper(rules, ItemLocationMap(repo_root / "config/item_locations.csv"))
    with pytest.raises(MappingError):
        mapper.map_rule(
            rules.get("bad"),
            realm_id="R",
            entity_type="Invoice",
            entity={"Id": "1"},
            operation="Delete",
            event_id="E",
        )


def test_low_stock_mapping(repo_root: Path, tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "rules:\n- name: low\n  entity: Item\n  operations: [Manual]\n"
        "  action: low_stock\n  color: r\n  sound: beep\n"
        "  command:\n    line1: 'LOW {sku}'\n    line2: 'QTY {qty}'\n"
    )
    rules = RuleSet(path)
    mapper = TransactionMapper(rules, ItemLocationMap(repo_root / "config/item_locations.csv"))
    entity = json.loads((repo_root / "examples/qbo/item_low_stock.json").read_text())
    result = mapper.map_rule(
        rules.get("low"),
        realm_id="R",
        entity_type="Item",
        entity=entity,
        operation="Manual",
        event_id="E",
    )
    assert result["mode"] == "direct"
    assert result["commands"][0]["line1"] == "LOW VR-WIDGET-A"


def test_low_stock_above_threshold_ignored(repo_root: Path, tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "rules:\n- name: low\n  entity: Item\n  operations: [Manual]\n"
        "  action: low_stock\n  threshold: 2\n"
    )
    rules = RuleSet(path)
    mapper = TransactionMapper(rules, ItemLocationMap(repo_root / "config/item_locations.csv"))
    result = mapper.map_rule(
        rules.get("low"),
        realm_id="R",
        entity_type="Item",
        entity={"Id": "101", "Name": "Widget A", "QtyOnHand": 3},
        operation="Manual",
        event_id="E",
    )
    assert result["mode"] == "ignored"
