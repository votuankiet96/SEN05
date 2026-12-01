"""Chốt an toàn của đợt đổi tên OF -> OE (2026-10-08): tên cũ không còn được đọc — biến môi trường OF_ACCOUNT, file log và file .bat chạy chung mang tên mới."""

import inspect
import os
import sys

import oe_paths

import main


def test_the_old_environment_variable_name_is_not_accepted(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("OE_ACCOUNT", raising=False)
    monkeypatch.setenv("OF_ACCOUNT", "acc1")  # tên cũ: cố ý KHÔNG còn được đọc (đổi tên trọn vẹn, không để 2 tên cùng sống)
    monkeypatch.setattr(sys, "argv", ["main.py"])
    assert main.main() == 1
    assert "OE_ACCOUNT" in capsys.readouterr().out


def test_the_log_file_and_the_batch_file_use_the_new_names():
    from engine.record import log
    assert inspect.signature(log.configure_logging).parameters["name"].default == "oe"
    run_dir = os.path.join(oe_paths.ROOT, "run")  # bộ khởi chạy chung của hai nhánh: run/oe_run.bat BRANCH ACCOUNT [chế độ]
    text = open(os.path.join(run_dir, "oe_run.bat"), encoding="utf-8").read()
    assert 'set "OE_ACCOUNT=%~2"' in text and "OF_ACCOUNT" not in text
    assert not os.path.exists(os.path.join(run_dir, "of_mt5.bat")) and not os.path.exists(os.path.join(run_dir, "of_run.bat"))
