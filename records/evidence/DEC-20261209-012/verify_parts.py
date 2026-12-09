"""Verify the AGE 1.5 part layout (DEC-20261209-012, option A) on an installed package.

Run from a clean clone:  python3 -I verify_parts.py <clone>/tools
Reuses the helpers of tools/test_age.py (package built from a temporary copy, HOME isolated).
Measures the real hook output (stdout, including the head line and block headers) of parts 1-4.
"""
import itertools
import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, sys.argv.pop(1))
import test_age as T  # noqa: E402

LIMIT = 9500
LEVELS = ["L1_constitution", "L2_domain", "L3_system", "L4_roles", "L5_protocol"]
WIN_PY = "C:/Users/Administrator/AppData/Local/Programs/Python/Python312/python.exe"
WIN_BASE = "C:/Users/Administrator/AppData/Local/sen05_age"
WIN_WS = "C:\\Users\\Administrator\\Desktop"
LABELS = "Updated Scope Branch State Done Approved Pending Next".split()
ROWS = []
setUpModule, tearDownModule = T.setUpModule, T.tearDownModule


def now_text(size: int) -> str:
    lines = [f"- {label}: " for label in LABELS]
    base = "\n".join(lines)
    pad = size - len(base)
    lines[3] += "x" * pad                      # State line carries the padding
    text = "\n".join(lines)
    assert len(text) == size
    return text


class Verify(T.Base):
    def write_catchup(self, ws: Path, size: int) -> None:
        ws.mkdir(exist_ok=True)
        (ws / "catchup.md").write_text(f"# catchup\n\n## Now\n{now_text(size)}\n\n## Log\n- x\n", encoding="utf-8")

    def windows(self, text: str, ws: Path) -> str:
        t = text.replace(sys.executable, WIN_PY).replace(str(self.base), WIN_BASE)
        return t.replace(str(ws.parent), WIN_WS)

    def test_layout_and_sizes(self):
        bodies = {}
        for name in LEVELS:
            raw = (T.ROOT / "governance" / "levels" / f"{name}.md").read_text(encoding="utf-8")
            bodies[name] = raw[raw.index("\n---\n", 4) + 5:].rstrip()
        cases = itertools.product([None, "SA", "MA", "IE"], ["sen05_age", "wisdom_engine", "Robots", "order_engine"],
                                  [1500, 1600])
        for n, (role, wsname, now_size) in enumerate(cases):
            sid = f"00000000-0000-4000-8000-{n:012d}"
            ws = self.tmp / "ws" / f"{n}" / wsname
            ws.parent.mkdir(parents=True, exist_ok=True)
            self.write_catchup(ws, now_size)
            self.project = ws
            self.start(sid)
            if role:
                self.update(f"ROLE: {role}", sid=sid)
                self.assertEqual(self.role(role, sid).returncode, 0)
            out = self.start(sid, source="compact")
            sizes = [len(p) for p in out]
            win = [len(self.windows(p, ws)) for p in out]
            once = all(sum(p.count(bodies[x]) for p in out) == 1 for x in LEVELS)
            m4 = json.loads((self.state / f"{sid}.load" / "part4").read_text())
            card_in = (not role) or (f"----- card:{role} -----" in out[3])
            ROWS.append((role or "-", wsname, now_size, sizes, win, self.complete(sid) if role else None, once,
                         m4.get("mandatory_full"), card_in, "CATCHUP: ## Now of" in out[3], "UNRELEASED" in out[3],
                         "----- module" in out[3]))
            self.assertTrue(once)
            self.assertTrue(all(s <= LIMIT for s in sizes))
            self.assertTrue(m4.get("mandatory_full"))
            self.assertTrue(card_in)
            if role:
                self.assertTrue(self.complete(sid))
                self.assertEqual(self.gate(sid=sid).returncode, 0)


if __name__ == "__main__":
    r = unittest.main(exit=False, verbosity=1).result
    print("\nrole ws now | part sizes (Linux real) | Windows est. | complete once mandatory_full card | catchup-pointer unreleased module")
    for row in ROWS:
        print(" ".join(str(x) for x in row))
    print(f"max part sizes Linux: {[max(r[3][i] for r in ROWS) for i in range(4)]}; Windows estimate: "
          f"{[max(r[4][i] for r in ROWS) for i in range(4)]}; limit {LIMIT}")
    sys.exit(0 if r.wasSuccessful() else 1)
