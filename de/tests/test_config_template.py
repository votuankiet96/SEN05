"""A1 (TASK-DE-20261224-001): mẫu config ``de/src/de_config.example.yaml`` (dạng cụm, được git theo dõi, KHÔNG bí mật). Test KHÔNG mở ``de/src/de_config.yaml`` của máy."""

from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

from de.src import configuration

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "de" / "src" / "de_config.example.yaml"


def template() -> dict:
    return yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))


def test_A1_mau_duoc_git_theo_doi_va_khoi_redis_chi_co_cho_trong() -> None:
    tracked = subprocess.run(["git", "ls-files", "de/src/de_config.example.yaml"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    assert tracked == ["de/src/de_config.example.yaml", "de/src/de_config.minimal.example.yaml"]  # hai file mẫu, không có bí mật
    document = template()
    assert sorted(document["redis"]["servers"]) == ["aen", "de"]
    assert all(server == {"host": "", "port": 0, "password": ""} for server in document["redis"]["servers"].values())
    assert set(document["redis"]["store"]) == {"server", "db", "key_prefix"}
    assert TEMPLATE.read_text(encoding="utf-8").startswith("# DE config template, CLUSTER form")


def test_A1_khong_co_mat_khau_hay_dia_chi_o_bat_ky_dau() -> None:
    found: list[str] = []

    def walk(node: object, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if "password" in str(key).lower() and value not in ("", None):
                    found.append(f"{path}/{key}")
                walk(value, f"{path}/{key}")
        elif isinstance(node, list):
            for number, value in enumerate(node):
                walk(value, f"{path}/{number}")

    walk(template(), "")
    assert found == []
    text = "\n".join(line for line in TEMPLATE.read_text(encoding="utf-8").splitlines() if not line.startswith("#"))  # bỏ dòng chú thích đầu file
    assert "token" not in text.lower() and "secret" not in text.lower()
    assert not [line for line in text.splitlines() if "host:" in line and line.split("host:")[1].strip() not in ("''", '""')]  # không có địa chỉ nào ngoài chỗ trống


def test_A1_ban_da_dien_nap_duoc_va_khop_mau(tmp_path: Path, temp_redis) -> None:
    document = template()
    for server in document["redis"]["servers"].values():
        server.update(host="127.0.0.1", port=temp_redis.port, password="")  # giá trị của TEST, không phải của host thật
    filled = tmp_path / "de_config.yaml"
    filled.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    assert configuration.load_config(filled, client=temp_redis) == 1
    local = configuration._bootstrap(document)
    version, plan = configuration.fetch_plan(local, client=temp_redis)
    assert version == 1
    assert (len(document["triggers"]), len(document["modules"]), len(document["deploys"])) == (80, 128, 80)
    assert plan.trading_hours.enabled is False
    expected = configuration.parse_plan(configuration.shared_config(document), local["servers"])
    assert plan.cfgs == expected.cfgs  # cụm đã nạp lên Redis cho đúng dấu vân tay như mẫu


def test_A7_chi_co_mot_file_yaml_duoc_theo_doi_la_mau() -> None:
    tracked = subprocess.run(["git", "ls-files", "*.yaml", "*.yml"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    assert tracked == ["de/src/de_config.example.yaml", "de/src/de_config.minimal.example.yaml"]  # hai file mẫu, không có bí mật
