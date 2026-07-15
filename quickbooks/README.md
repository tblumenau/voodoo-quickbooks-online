# QuickBooks Online material in this repository

This directory groups the Intuit-specific setup note and machine-readable JSON
Schemas. It is supporting material for the Python adapter, not a second service
you need to run.

If you are new to the project, begin with
[Getting started](../docs/GETTING_STARTED.md). That walkthrough uses synthetic
data and dry-run mode, so it does not require an Intuit account. Return here when
you are ready to configure a QuickBooks sandbox webhook or inspect payload
contracts.

## The three editable parts of a QBO workflow

QuickBooks-to-Voodoo behavior is deliberately separated:

1. **QuickBooks entities** remain the accounting source. An Invoice, Sales
   Receipt, Estimate, Purchase Order, or Item tells the adapter which business
   data changed.
2. **`config/item_locations.csv`** supplies the physical bin and Voodoo target
   that QBO does not provide as a general warehouse bin master.
3. **`config/qbo_rules.yaml`** decides which entity/operation matters and how it
   becomes direct commands, a Voodoo Order, Order actions, or a low-stock alert.

A different display line or trigger usually changes YAML. A different device or
bin usually changes CSV. The webhook/OAuth Python machinery can stay the same.

## Directory contents

```text
quickbooks/
├── README.md                 this orientation
├── webhooks/README.md        Intuit dashboard setup and first webhook test
└── schemas/                  JSON Schemas for selected integration payloads
```

The schemas cover:

- current Intuit CloudEvents-style webhook arrays;
- legacy Intuit webhook objects;
- normalized Voodoo command batches;
- Voodoo Order synchronization requests accepted by `/v1/orders/sync`;
- Voodoo callbacks;
- item-location mapping records.

Read [the schema guide](schemas/README.md) before treating validation as proof of
vendor compatibility.

## What is authoritative

| Material | What you can rely on it for |
|---|---|
| Current Intuit/Voodoo official documentation | Authoritative vendor contract, supported fields, limits, and platform behavior. |
| `quickbooks/schemas/*.json` | The subset and constraints this example chooses to validate. |
| `examples/qbo/*.json` | Safe synthetic shapes for learning and automated tests. |
| A sanitized customer sandbox capture | Evidence of that customer's current QBO product/configuration. |
| `config/*.yaml` and `*.csv` | This deployment's chosen workflow and physical assignment. |

The committed examples are synthetic. Their IDs, items, companies, and devices
do not exist in a real tenant. A schema-valid example can still be unsuitable for
a customer's accounting workflow, so confirm in a sandbox.

## A safe adaptation loop

1. Save or create a sanitized synthetic QBO entity shaped like the customer
   sandbox object.
2. Copy the closest disabled rule under a new descriptive name.
3. Add matching Item IDs to a non-production item map.
4. Run the offline `voodoo-qbo ... map` preview.
5. Inspect the complete normalized result.
6. Add/update mapping tests and schemas only when the reusable contract changed.
7. Connect a sandbox and keep `DRY_RUN=true` for the first real entity.

Nothing in steps 1 through 6 contacts QBO or Voodoo. You can repeat them as often
as needed.

## Next guides

- [QBO setup](../docs/QBO_SETUP.md) — staged Intuit app, sandbox, mapping, OAuth,
  webhook, and production setup.
- [OAuth](../docs/OAUTH.md) — authorization-code, state, token storage, refresh,
  and reconnection.
- [Webhooks and CDC](../docs/WEBHOOKS.md) — exact-byte signature verification,
  job processing, retries, simulation, and reconciliation limits.
- [Item mapping](../docs/ITEM_MAPPING.md) — CSV fields and resolution examples.
- [Workflow recipes](../docs/WORKFLOWS.md) — YAML keys, actions, templates, and
  easy customer variations.
- [Official references](../docs/REFERENCES.md) — current vendor sources and when
  each is useful.
