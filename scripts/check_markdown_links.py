#!/usr/bin/env python3
"""Report Markdown links whose local file target does not exist.

This intentionally small check ignores external URLs and does not validate
section anchors.  It catches the most common repository-maintenance mistake:
renaming/moving a document without updating another document's relative link.
"""

from __future__ import annotations

import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
pattern = re.compile(r"\[[^]]+\]\(([^)]+)\)")
errors: list[str] = []
for path in sorted(root.rglob("*.md")):
    text = path.read_text(encoding="utf-8")
    for target in pattern.findall(text):
        target = target.strip().split("#", 1)[0]
        if not target or "://" in target or target.startswith(("mailto:", "#")):
            # Network checks would make local validation slow and unreliable;
            # external reference freshness is reviewed separately.
            continue
        candidate = (path.parent / target).resolve()
        if not candidate.exists():
            errors.append(f"{path.relative_to(root)} -> {target}")
if errors:
    raise SystemExit("Broken local Markdown links:\n" + "\n".join(errors))
print("Local Markdown links OK")
