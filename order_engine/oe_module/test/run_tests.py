"""Chạy cả nhánh test oe_module: mỗi phần một process pytest riêng (hai nhánh nền tảng không dùng chung process), rồi in một bảng.

    python run_tests.py                 chạy cả sáu phần, in một bảng
    python run_tests.py --failures      in thêm danh sách test trượt của từng phần
Biến môi trường tuỳ chọn OE_PYTHON_CTRADER / OE_PYTHON_METATRADER: python dùng cho từng nhánh (mặc định: python đang chạy file này).
"""

import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PARTS = (
    ("core_engine @ ctrader", "core_engine", "ctrader"),
    ("core_engine @ metatrader", "core_engine", "metatrader"),
    ("ctrader", "ctrader", "ctrader"),
    ("metatrader", "metatrader", "metatrader"),
    ("dashboard", "dashboard", "ctrader"),
    ("supervisor", "supervisor", "ctrader"),  # like dashboard: independent of the platform branch; runs in the ctrader process only because conftest needs one
)
_COUNT = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)")


def run(folder: str, branch: str, extra: list):
    python = os.environ.get("OE_PYTHON_" + branch.upper(), sys.executable)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    started = time.time()
    proc = subprocess.run([python, "-X", "utf8", "-B", "-m", "pytest", folder, "--branch=" + branch, "-q", "--tb=line", "--continue-on-collection-errors", *extra],
                          cwd=HERE, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    for number, word in _COUNT.findall(lines[-1] if lines else ""):
        counts["error" if word.startswith("error") else word] = counts.get(word, 0) + int(number)
    bad = [line for line in lines if line.startswith(("FAILED ", "ERROR "))]
    return counts, time.time() - started, bad, proc.returncode


def main(argv):
    extra = []
    print(f"{'part':28}{'passed':>8}{'failed':>8}{'errors':>8}{'skipped':>9}{'seconds':>9}")
    all_bad = {}
    for label, folder, branch in PARTS:
        counts, seconds, bad, code = run(folder, branch, extra)
        all_bad[label] = bad
        print(f"{label:28}{counts['passed']:>8}{counts['failed']:>8}{counts['error']:>8}{counts['skipped']:>9}{seconds:>9.0f}" + ("" if counts["passed"] + counts["failed"] + counts["error"] else f"   (pytest exit code {code})"))
    if "--failures" in argv:
        for label, bad in all_bad.items():
            if bad:
                print(f"\n== {label}: {len(bad)} failing ==")
                print("\n".join(bad))


if __name__ == "__main__":
    main(sys.argv[1:])
