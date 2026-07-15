from __future__ import annotations

import pytest
from pydantic import ValidationError

from voodoo_quickbooks_online.models import DeviceCommand, VoodooOrder, VoodooOrderItem


def test_device_command_requires_target() -> None:
    with pytest.raises(ValidationError):
        DeviceCommand()


def test_device_command_rejects_two_targets() -> None:
    with pytest.raises(ValidationError):
        DeviceCommand(device_id="A", location="B")


@pytest.mark.parametrize("target", [{"device_id": " A "}, {"location": " PICK-1 "}])
def test_device_command_normalizes_target(target: dict[str, str]) -> None:
    command = DeviceCommand(**target)
    assert (command.device_id or command.location) in {"A", "PICK-1"}


def test_device_payload_omits_device_id() -> None:
    command = DeviceCommand(device_id="A", line1="hello", quantity=2)
    assert command.to_voodoo_payload() == {
        "command": "flash",
        "line1": "hello",
        "seconds": 120,
        "color": "g",
        "sound": "none",
        "quantity": 2,
    }


def test_order_item_requires_identity() -> None:
    with pytest.raises(ValidationError):
        VoodooOrderItem(ordered_quantity=1)
    with pytest.raises(ValidationError):
        VoodooOrderItem(name="   ", ordered_quantity=1)


def test_order_requires_exactly_one_container() -> None:
    item = {"SKU": "ABC", "ordered_quantity": 1}
    with pytest.raises(ValidationError):
        VoodooOrder(order_number="1")
    with pytest.raises(ValidationError):
        VoodooOrder(
            order_number="1", items=[item], shipments=[{"shipment_number": "S", "items": [item]}]
        )
    with pytest.raises(ValidationError):
        VoodooOrder(order_number="1", items=[])
    with pytest.raises(ValidationError):
        VoodooOrder(order_number="1", items=[item], shipments=[])
    with pytest.raises(ValidationError):
        VoodooOrder(order_number="   ", items=[item])
    with pytest.raises(ValidationError):
        VoodooOrder(order_number="1", shipments=[{"shipment_number": "   ", "items": [item]}])


def test_order_serializes_aliases() -> None:
    order = VoodooOrder(order_number="1", items=[{"SKU": "ABC", "ordered_quantity": 1}])
    assert order.to_voodoo_payload()["items"][0]["SKU"] == "ABC"
