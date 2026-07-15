#!/usr/bin/env python3
"""Compute an Intuit-style signature for a local webhook fixture.

The HMAC covers the payload file's exact bytes; editing whitespace changes the
result.  This is for synthetic/local delivery tests.  A real verifier token is a
secret and should not be saved in shell history, fixtures, or source control.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
from pathlib import Path

parser = argparse.ArgumentParser(description="Compute an Intuit-style webhook signature")
parser.add_argument("verifier_token")
parser.add_argument("payload")
args = parser.parse_args()
raw = Path(args.payload).read_bytes()
# Intuit sends this Base64 representation in the ``intuit-signature`` header.
digest = hmac.new(args.verifier_token.encode(), raw, hashlib.sha256).digest()
print(base64.b64encode(digest).decode())
