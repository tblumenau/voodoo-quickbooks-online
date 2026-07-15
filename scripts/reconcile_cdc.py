#!/usr/bin/env python3
"""Ask a running adapter to read QBO Change Data Capture (CDC) records.

CDC lists entities changed after an ISO-8601 watermark within Intuit's history
window.  The default call only inspects and prints the response.  ``--process``
also queues recognized records as Update/Delete jobs; it does not persist the
next watermark or turn ordinary records into Create operations.
"""

from __future__ import annotations

import argparse
import json

import requests

parser = argparse.ArgumentParser(description="Ask the adapter to run a QBO CDC reconciliation")
parser.add_argument("base_url")
parser.add_argument("realm_id")
parser.add_argument("changed_since", help="ISO-8601 timestamp within QBO's CDC window")
parser.add_argument(
    "--api-key",
    required=True,
    help="INBOUND_API_KEY value; this helper supports INBOUND_AUTH_TYPE=api_key only",
)
parser.add_argument("--entities", default="Invoice,SalesReceipt,Estimate,Item,PurchaseOrder")
parser.add_argument("--process", action="store_true")
args = parser.parse_args()
# This script calls the adapter, not Intuit directly. It deliberately implements
# only the sample's default API-key administrative authentication. Sites using
# Basic, bearer, or `none` can adapt this small header block or call the endpoint
# with a client that supports their selected INBOUND_AUTH_TYPE.
response = requests.post(
    f"{args.base_url.rstrip('/')}/v1/qbo/cdc/{args.realm_id}",
    headers={"X-API-Key": args.api_key},
    json={
        "entities": [value.strip() for value in args.entities.split(",") if value.strip()],
        "changed_since": args.changed_since,
        "process": args.process,
    },
    timeout=60,
)
response.raise_for_status()
print(json.dumps(response.json(), indent=2))
