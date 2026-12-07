#!/usr/bin/env python3
"""Split the governance source named in VERSION into the seven level files.

Deterministic: the same source always produces the same files. Writes only to governance/levels/.
The part before '## Level 1' is the preamble; each later part starts at its '## ' heading. Bodies are
byte-exact slices of the source (never edited by hand); front matter records the source digest and lines.

Usage:  python3 -I tools/age_split.py
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import yaml

# (file name, id, title, heading that starts the part; None = preamble)
PARTS = [
    ("00_preamble.md", "AGE-GOV-00", "Title, status and revision scope", None),
    ("L1_constitution.md", "AGE-GOV-L1", "Level 1 - AI Constitution", r"## Level 1\b"),
    ("L2_domain.md", "AGE-GOV-L2", "Level 2 - Domain Context & Principles", r"## Level 2\b"),
    ("L3_system.md", "AGE-GOV-L3", "Level 3 - System Governance", r"## Level 3\b"),
    ("L4_roles.md", "AGE-GOV-L4", "Level 4 - Role Governance", r"## Level 4\b"),
    ("L5_protocol.md", "AGE-GOV-L5", "Level 5 - Operating Protocol", r"## Level 5\b"),
    ("TD_technical_direction.md", "AGE-GOV-TD", "Technical design, rollout, acceptance gates, Phase 1 boundary",
     r"## Technical design\b"),
]
VERBATIM_NOTE = "# body below this front matter is a byte-exact slice of the source; edit the source, never the slice"


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    version = yaml.safe_load((root / "VERSION").read_text(encoding="utf-8"))
    data = (root / version["source"]).read_bytes()
    source_sha = hashlib.sha256(data).hexdigest()
    if source_sha != version["source_sha256"]:
        print("VERSION source_sha256 does not match the source file; nothing written", file=sys.stderr)
        return 1
    lines = re.findall(rb"[^\n]*\n|[^\n]+", data)  # split on LF only, keeping each line ending

    starts = [0]  # index of the first line of each part
    for _, _, _, heading in PARTS[1:]:
        hits = [i for i, line in enumerate(lines) if re.match(heading, line.decode("utf-8"))]
        if len(hits) != 1 or hits[0] <= starts[-1]:
            print(f"heading {heading!r}: expected exactly one match in order, got {hits}", file=sys.stderr)
            return 1
        starts.append(hits[0])
    ends = starts[1:] + [len(lines)]

    out_dir = root / "governance" / "levels"
    for (name, gid, title, _), first, end in zip(PARTS, starts, ends):
        body = b"".join(lines[first:end])
        front = (
            "---\n"
            f"id: {gid}\n"
            f'title: "{title}"\n'
            f'framework_version: "{version["version"]}"\n'
            f"source: {version['source']}\n"
            f"source_sha256: {source_sha}\n"
            f'source_lines: "{first + 1}-{end}"\n'
            f"body_sha256: {hashlib.sha256(body).hexdigest()}\n"
            f"verbatim: true  {VERBATIM_NOTE}\n"
            "---\n"
        )
        (out_dir / name).write_bytes(front.encode("utf-8") + body)
        print(f"{name}: lines {first + 1}-{end}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
