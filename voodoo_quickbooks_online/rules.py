"""Load friendly YAML rules that choose how QBO changes affect Voodoo.

A rule answers two questions: "does this entity/operation apply?" and "which
mapping action should run?"  The actual payload transformation lives in
``transactions.py``.  Keeping selection in customer-owned YAML makes common
workflow changes—enabling an entity, filtering a status, changing a display, or
choosing Orders mode—small and reviewable.

Rules are loaded once at startup.  Use the CLI mapping preview while editing and
restart the service after validation.  YAML booleans should be unquoted (write
``false``, not ``"false"``), because quoted values are strings rather than
booleans and are rejected with a focused configuration error.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .errors import MappingError
from .qbo_client import canonical_entity_type


@dataclass(frozen=True, slots=True)
class QBORule:
    """One structurally validated rule plus its defaults-merged configuration.

    ``action`` selects ``direct``, ``order``, ``order_actions``, or
    ``low_stock`` mapping.  ``direction`` selects outbound versus receiving
    columns in the item map.  ``config`` retains template and action-specific
    keys so adding a small option does not require redesigning this dataclass.
    """

    name: str
    enabled: bool
    entity: str
    operations: tuple[str, ...]
    action: str
    direction: str
    config: dict[str, Any]


class RuleSet:
    """Load named rules and find every rule matching a QBO change."""

    def __init__(self, path: str | Path):
        """Load YAML, merge shared defaults, and reject common novice mistakes."""

        self.path = Path(path)
        if not self.path.is_file():
            raise MappingError(f"QBO rules file not found: {self.path}")
        with self.path.open(encoding="utf-8") as handle:
            payload = yaml.safe_load(handle) or {}
        if not isinstance(payload, dict):
            raise MappingError("QBO rules file must contain a mapping")
        self.defaults = payload.get("defaults") or {}
        if not isinstance(self.defaults, dict):
            raise MappingError("QBO rules defaults must be a mapping")
        raw_rules = payload.get("rules") or []
        if not isinstance(raw_rules, list):
            raise MappingError("QBO rules must be a list")
        self.rules: list[QBORule] = []
        names: set[str] = set()
        for index, raw in enumerate(raw_rules):
            if not isinstance(raw, dict):
                raise MappingError(f"QBO rule {index} is not a mapping")
            name = str(raw.get("name") or "").strip()
            if not name or name in names:
                raise MappingError(f"QBO rule {index} has a blank or duplicate name")
            names.add(name)
            entity = canonical_entity_type(str(raw.get("entity") or ""))
            operations_value = raw.get("operations", ["Create"])
            if not isinstance(operations_value, list) or not operations_value:
                raise MappingError(f"QBO rule {name!r} operations must be a non-empty YAML list")
            operations = tuple(str(value).strip().title() for value in operations_value)
            if any(not value for value in operations):
                raise MappingError(f"QBO rule {name!r} operations cannot contain blank values")
            action = str(raw.get("action", "direct")).strip().lower()
            if action not in {"direct", "order", "order_actions", "low_stock"}:
                raise MappingError(f"QBO rule {name!r} has unsupported action {action!r}")
            direction_value = str(raw.get("direction", "outbound")).strip().lower()
            if direction_value in {"inbound", "receive", "receiving", "putaway"}:
                direction = "inbound"
            elif direction_value == "outbound":
                direction = "outbound"
            else:
                raise MappingError(f"QBO rule {name!r} direction must be outbound or inbound")
            enabled = raw.get("enabled", True)
            if not isinstance(enabled, bool):
                raise MappingError(
                    f"QBO rule {name!r} enabled must be the unquoted boolean true or false"
                )
            config = {**self.defaults, **raw}
            for boolean_name in ("send_quantity", "replace_existing", "launch"):
                if boolean_name in config and not isinstance(config[boolean_name], bool):
                    raise MappingError(
                        f"QBO rule {name!r} {boolean_name} must be the unquoted "
                        "boolean true or false"
                    )
            # Rule-level values override defaults with a normal dictionary
            # merge.  This keeps the YAML concise while preserving easy local
            # overrides such as a different color or unmapped-line policy.
            self.rules.append(
                QBORule(
                    name=name,
                    enabled=enabled,
                    entity=entity,
                    operations=operations,
                    action=action,
                    direction=direction,
                    config=config,
                )
            )

    def names(self) -> list[str]:
        """Return available rule names in their configured order."""

        return [rule.name for rule in self.rules]

    def get(self, name: str) -> QBORule:
        """Return one named rule or raise an error that lists available choices."""

        for rule in self.rules:
            if rule.name == name:
                return rule
        raise MappingError(f"unknown QBO rule {name!r}; available: {', '.join(self.names())}")

    @staticmethod
    def _custom_fields(entity: dict[str, Any]) -> dict[str, str]:
        """Flatten QBO custom fields into case-insensitive name/value strings.

        Intuit may identify a field by ``Name`` or ``DefinitionId`` and may put
        its value in a string, boolean, or number slot.  Normalizing those shapes
        here keeps the YAML condition pleasantly simple.
        """

        result: dict[str, str] = {}
        for field in entity.get("CustomField") or []:
            if not isinstance(field, dict):
                continue
            name = str(field.get("Name") or field.get("DefinitionId") or "").strip()
            value = field.get("StringValue")
            if value is None:
                value = field.get("BooleanValue")
            if value is None:
                value = field.get("NumberValue")
            if name and value is not None:
                result[name.casefold()] = str(value)
        return result

    def _conditions_match(self, rule: QBORule, entity: dict[str, Any]) -> bool:
        """Evaluate optional status and custom-field gates for one rule.

        A missing custom field denies by default.  Setting ``missing: allow`` is
        an explicit, more permissive choice useful during gradual rollout.
        """

        config = rule.config
        statuses = config.get("statuses") or []
        if statuses:
            status = str(entity.get("TxnStatus") or entity.get("Status") or "")
            if status.casefold() not in {str(value).casefold() for value in statuses}:
                return False
        trigger = config.get("custom_field")
        if isinstance(trigger, dict) and trigger.get("name"):
            fields = self._custom_fields(entity)
            value = fields.get(str(trigger["name"]).casefold())
            missing = str(trigger.get("missing", "deny")).lower()
            if value is None:
                return missing == "allow"
            allowed = {str(item).casefold() for item in trigger.get("values", [])}
            if allowed and value.casefold() not in allowed:
                return False
        return True

    def matching(
        self,
        entity_type: str,
        operation: str,
        entity: dict[str, Any],
        *,
        named_rule: str | None = None,
    ) -> list[QBORule]:
        """Return enabled rules matching entity, operation, and conditions.

        Naming a rule restricts evaluation to that one rule, which is ideal for
        previews and controlled manual tests.  Without ``named_rule``, multiple
        matches are returned and each action will run; overlapping rules should
        therefore be intentional.
        """

        canonical = canonical_entity_type(entity_type)
        operation_title = operation.title()
        candidates = [self.get(named_rule)] if named_rule else self.rules
        result = []
        for rule in candidates:
            if not rule.enabled or rule.entity != canonical:
                continue
            if operation_title not in rule.operations and "Any" not in rule.operations:
                continue
            if self._conditions_match(rule, entity):
                result.append(rule)
        return result

    def describe(self) -> dict[str, Any]:
        """Return sanitized rule metadata for configuration discovery endpoints."""

        return {
            "path": str(self.path),
            "rules": [
                {
                    "name": rule.name,
                    "enabled": rule.enabled,
                    "entity": rule.entity,
                    "operations": list(rule.operations),
                    "action": rule.action,
                    "direction": rule.direction,
                }
                for rule in self.rules
            ],
        }
