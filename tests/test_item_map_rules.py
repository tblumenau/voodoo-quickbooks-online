from __future__ import annotations

from pathlib import Path

import pytest

from voodoo_quickbooks_online.errors import MappingError
from voodoo_quickbooks_online.item_map import ItemLocationMap
from voodoo_quickbooks_online.rules import RuleSet


def test_item_map_resolves_id_and_outbound(repo_root: Path) -> None:
    mapping = ItemLocationMap(repo_root / "config/item_locations.csv")
    result = mapping.resolve(
        realm_id="ANY", item_id="101", sku=None, item_name=None, direction="outbound"
    )
    assert result is not None
    assert result.device_id == "DEMO-DEVICE-001"
    assert result.bin == "A-01-01"
    assert result.mapped_sku == "VR-WIDGET-A"


def test_item_map_resolves_location_alias(repo_root: Path) -> None:
    mapping = ItemLocationMap(repo_root / "config/item_locations.csv")
    result = mapping.resolve(
        realm_id="ANY", item_id="102", sku=None, item_name=None, direction="outbound"
    )
    assert result is not None
    assert result.location == "PICK-B-02-03"
    assert result.device_id is None


def test_item_map_resolves_receiving_override(repo_root: Path) -> None:
    mapping = ItemLocationMap(repo_root / "config/item_locations.csv")
    result = mapping.resolve(
        realm_id="ANY", item_id="101", sku=None, item_name=None, direction="inbound"
    )
    assert result is not None
    assert result.device_id == "RECEIVE-001"
    assert result.bin == "RECEIVING"


def test_item_map_exact_realm_beats_wildcard(tmp_path: Path) -> None:
    path = tmp_path / "map.csv"
    path.write_text(
        "realm_id,item_id,sku,item_name,device_id,location,bin,warehouse,receive_device_id,receive_location,receive_bin,barcode,enabled\n"
        "*,1,,,WILD,,A,,,,,,,true\n"
        "R,1,,,EXACT,,B,,,,,,,true\n"
    )
    result = ItemLocationMap(path).resolve(realm_id="R", item_id="1", sku=None, item_name=None)
    assert result is not None and result.device_id == "EXACT"


def test_item_map_disabled_and_no_match(repo_root: Path) -> None:
    mapping = ItemLocationMap(repo_root / "config/item_locations.csv")
    assert mapping.resolve(realm_id="R", item_id="999", sku="NONE", item_name="No") is None


@pytest.mark.parametrize(
    "rows",
    [
        "realm_id,item_id,sku,item_name,device_id,location,bin,warehouse,receive_device_id,receive_location,receive_bin,barcode,enabled\n*,1,,,A,B,,,,,,,,true\n",
        "realm_id,item_id,sku,item_name,device_id,location,bin,warehouse,receive_device_id,receive_location,receive_bin,barcode,enabled\n*,,,,A,,,,,,,,,true\n",
    ],
)
def test_item_map_invalid_rows(tmp_path: Path, rows: str) -> None:
    path = tmp_path / "bad.csv"
    path.write_text(rows)
    if "*,1" in rows:
        mapping = ItemLocationMap(path)
        with pytest.raises(MappingError):
            mapping.resolve(realm_id="R", item_id="1", sku=None, item_name=None)
    else:
        with pytest.raises(MappingError):
            ItemLocationMap(path)


def test_rules_load_and_describe(repo_root: Path) -> None:
    rules = RuleSet(repo_root / "config/qbo_rules.yaml")
    assert "invoice_created_direct" in rules.names()
    assert rules.get("invoice_created_direct").enabled
    assert rules.describe()["rules"][0]["entity"] == "Invoice"


def test_rules_match_operation_and_status(repo_root: Path) -> None:
    rules = RuleSet(repo_root / "config/qbo_rules.yaml")
    assert len(rules.matching("Invoice", "Create", {})) == 1
    assert rules.matching("Invoice", "Update", {}) == []
    selected = rules.matching(
        "Estimate", "Manual", {"TxnStatus": "Accepted"}, named_rule="accepted_estimate_direct"
    )
    assert selected == []  # disabled in the shipped configuration


def test_rules_normalize_an_existing_inbound_alias(tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "rules:\n"
        "- name: receiving\n"
        "  entity: PurchaseOrder\n"
        "  operations: [Manual]\n"
        "  direction: receiving\n"
    )
    assert RuleSet(path).get("receiving").direction == "inbound"


def test_custom_field_condition(tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "rules:\n"
        "- name: gated\n  entity: Invoice\n  operations: [Create]\n  action: direct\n"
        '  custom_field:\n    name: Voodoo Ready\n    values: ["Yes"]\n    missing: deny\n'
    )
    rules = RuleSet(path)
    yes = {"CustomField": [{"Name": "Voodoo Ready", "StringValue": "Yes"}]}
    no = {"CustomField": [{"Name": "Voodoo Ready", "StringValue": "No"}]}
    assert rules.matching("Invoice", "Create", yes)
    assert not rules.matching("Invoice", "Create", no)
    assert not rules.matching("Invoice", "Create", {})


def test_invalid_rule_files(tmp_path: Path) -> None:
    with pytest.raises(MappingError):
        RuleSet(tmp_path / "missing.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("rules: not-a-list\n")
    with pytest.raises(MappingError):
        RuleSet(bad)


@pytest.mark.parametrize(
    "invalid_setting",
    [
        "operations: Create",
        "operations: []",
        "direction: sideways",
        'enabled: "false"',
        'send_quantity: "false"',
        'replace_existing: "true"',
    ],
)
def test_rules_reject_ambiguous_scalar_settings(tmp_path: Path, invalid_setting: str) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        f"rules:\n- name: invalid\n  entity: Invoice\n  action: direct\n  {invalid_setting}\n"
    )
    with pytest.raises(MappingError):
        RuleSet(path)
