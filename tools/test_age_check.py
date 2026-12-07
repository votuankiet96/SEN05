#!/usr/bin/env python3
"""Tests for tools/age_check.py (stdlib unittest).

Each test copies the whole repository (including .git) into a temporary directory, applies one mutation and
runs the validator on the copy with `python3 -I`. The repository itself is never modified.

Usage:  python3 -I tools/test_age_check.py
"""
from __future__ import annotations

import hashlib
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "governance/source/SEN05_AGE_Governance_v1.2.md"
C01_SENTENCE = "Understand the actual problem and one's position in the system before acting."


def edit(repo: Path, rel: str, old: str, new: str) -> None:
    path = repo / rel
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{rel}: expected exactly one occurrence of {old[:50]!r}"
    path.write_text(text.replace(old, new), encoding="utf-8")


def edit_yaml(repo: Path, rel: str, change) -> None:
    path = repo / rel
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def append(repo: Path, rel: str, text: str) -> None:
    with open(repo / rel, "a", encoding="utf-8") as fh:
        fh.write(text)


class AgeCheckTests(unittest.TestCase):
    def run_check(self, mutate=None) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns("__pycache__"))
            if mutate:
                mutate(repo)
            run = subprocess.run([sys.executable, "-I", str(repo / "tools" / "age_check.py"), str(repo)],
                                 capture_output=True, text=True)
            return run.returncode, run.stdout + run.stderr

    def assert_fails(self, mutate, expected: str) -> None:
        code, out = self.run_check(mutate)
        self.assertEqual(code, 1, out)
        self.assertIn(expected, out)

    def test_baseline(self):
        code, out = self.run_check()
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"source_sha256: [0-9a-f]{64}")
        self.assertRegex(out, r"HEAD: [0-9a-f]{40}")

    # --- governance text ---
    def test_edited_slice_fails(self):
        self.assert_fails(lambda r: edit(r, "governance/levels/L1_constitution.md", "actual problem", "real problem"),
                          "body_sha256 mismatch")

    def test_forged_body_sha256_fails(self):
        def mutate(repo: Path) -> None:
            path = repo / "governance/levels/L2_domain.md"
            path.write_text(re.sub(r"body_sha256: [0-9a-f]{64}", "body_sha256: " + "0" * 64,
                                   path.read_text(encoding="utf-8")), encoding="utf-8")
        self.assert_fails(mutate, "body_sha256 mismatch")

    def test_edited_source_fails(self):
        self.assert_fails(lambda r: edit(r, SOURCE, "actual problem", "real problem"),
                          "VERSION source_sha256 does not match")

    # --- decisions ---
    def test_d3_approved_by_ma_fails(self):
        self.assert_fails(lambda r: edit(r, "records/decisions/DEC-20261207-002-authorize-phase1.md",
                                         'approver: {role: Owner, identity: "System Owner"}',
                                         'approver: {role: MA, identity: "System Owner"}'),
                          "approver role MA not allowed for D3")

    def test_p3_provenance_fails(self):
        self.assert_fails(lambda r: edit(r, "records/decisions/DEC-20261207-003-approve-phase1-correction.md",
                                         "level: P1", "level: P3"), "provenance level")

    def test_approved_with_p0_fails(self):
        self.assert_fails(lambda r: edit(r, "records/decisions/DEC-20261207-003-approve-phase1-correction.md",
                                         "level: P1", "level: P0"), "approved without evidence")

    def test_random_subject_sha256_fails(self):
        self.assert_fails(lambda r: edit(r, "records/decisions/DEC-20261207-001-adopt-v1.1-design-baseline.md",
                                         "61bc501616e4837f3676c3c9a43225ddffa5aba823e5bb804fe61562a329c649",
                                         secrets.token_hex(32)), "matches no file in git ls-files")

    def test_missing_git_commit_fails(self):
        self.assert_fails(lambda r: edit(r, "records/decisions/DEC-20261207-003-approve-phase1-correction.md",
                                         "2060153f4c094418bb15b48cc4a24a0179ec904f", "a" * 40),
                          "not a full commit hash existing in this repository")

    def test_task_with_unknown_approval_fails(self):
        self.assert_fails(lambda r: edit(r, "records/tasks/TASK-20261207-002-phase1-correction.md",
                                         "approval: DEC-20261207-003\nworkspace:", "approval: DEC-20261207-099\nworkspace:"),
                          "active task needs an existing approval decision")

    def test_unknown_related_id_fails(self):
        self.assert_fails(lambda r: edit(r, "records/decisions/DEC-20261207-003-approve-phase1-correction.md",
                                         "related: [TASK-20261207-002,", "related: [DEC-99999999-999, TASK-20261207-002,"),
                          "related id not found")

    def test_duplicate_id_fails(self):
        def mutate(repo: Path) -> None:
            d = repo / "records/decisions"
            shutil.copy(d / "DEC-20261207-001-adopt-v1.1-design-baseline.md", d / "DEC-20261207-001-copy.md")
        self.assert_fails(mutate, "duplicate id DEC-20261207-001")

    # --- registries and roles ---
    def test_wrong_evidence_label_fails(self):
        self.assert_fails(lambda r: edit_yaml(r, "registry/systems.yaml",
                                              lambda d: d["hosts"][0]["verification"].update(status="CERTAIN")),
                          "verification.status must be one of")

    def test_unknown_dependency_fails(self):
        self.assert_fails(lambda r: edit_yaml(r, "registry/modules.yaml",
                                              lambda d: d["modules"][0]["dependencies"].append("NO-SUCH-THING")),
                          "unknown dependency")

    def test_missing_ie_card_fails(self):
        self.assert_fails(lambda r: (r / "roles/cards/IE.md").unlink(), "card file missing")

    def test_active_instance_fails(self):
        self.assert_fails(lambda r: edit_yaml(r, "registry/roles.yaml",
                                              lambda d: d["instances"][0].update(status="active")),
                          "only 'planned' is valid")

    # --- secrets (literals are built from pieces so this file does not trip the scanner itself) ---
    def test_requirepass_fails(self):
        self.assert_fails(lambda r: append(r, "README.md", "\nrequire" + "pass hunter2hunter2\n"), "possible secret in README.md")

    def test_password_assignment_fails(self):
        self.assert_fails(lambda r: append(r, "README.md", "\npass" + "word: 'hunter2hunter2'\n"), "possible secret in README.md")

    def test_acl_password_fails(self):
        self.assert_fails(lambda r: append(r, "README.md", "\nuser age-writer on >" + "hunter2hunter2 ~sen05:age:* +@all\n"),
                          "possible secret in README.md")

    # --- SOURCES.md ---
    def test_sources_row_format_change_fails(self):
        self.assert_fails(lambda r: edit(r, "governance/source/SOURCES.md",
                                         "`9648977463478042c30d4a529a64893088ea5879cbb60779a8dbf68d320cb419`",
                                         "9648977463478042c30d4a529a64893088ea5879cbb60779a8dbf68d320cb419"),
                          "SOURCES.md lists 2 digests but 3 source documents exist")

    # --- known limit ---
    def test_known_limit_consistent_rewrite_passes(self):
        """Known limit, see RISK-011: the validator checks internal consistency, not what the Owner approved.

        A session that edits a sentence of C01 and updates every digest consistently (source, slices, VERSION,
        SOURCES.md) still gets exit 0. Only the Owner comparing the printed SHA-256 with an Owner-held copy
        detects this (RISK-017).
        """
        def mutate(repo: Path) -> None:
            old_sha = hashlib.sha256((repo / SOURCE).read_bytes()).hexdigest()
            edit(repo, SOURCE, C01_SENTENCE, "Understand the real problem and one's position in the system before acting.")
            new_sha = hashlib.sha256((repo / SOURCE).read_bytes()).hexdigest()
            self.assertNotEqual(old_sha, new_sha)
            edit(repo, "VERSION", old_sha, new_sha)
            edit(repo, "governance/source/SOURCES.md", old_sha, new_sha)
            split = subprocess.run([sys.executable, "-I", str(repo / "tools" / "age_split.py")], capture_output=True, text=True)
            self.assertEqual(split.returncode, 0, split.stderr)
        code, out = self.run_check(mutate)
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
