"""A3, A4 (TASK-DE-20261224-001): ``--list-processes`` / ``--status`` và menu mỏng ``run_de.sh``, trên Redis TẠM, với ``systemctl`` GIẢ (script ghi lại mọi lệnh) và python mồi trỏ ``load_bootstrap`` vào yaml tạm.
Không unit thật, không ``de/src/de_config.yaml``, không Redis của de8."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from engine_support import sample_document, shared_config

from de.src import configuration

ROOT = Path(__file__).resolve().parents[2]
PY_WRAPPER = r'''#!/usr/bin/env bash
# python mồi: `-m de.src.main ARGS` chạy main với load_bootstrap trỏ vào yaml tạm và thư mục log tạm
shift 2
exec "$DE_TEST_PYTHON" -c '
import os, sys
from pathlib import Path
from de.src import configuration, log
log.LOG_DIR = Path(os.environ["DE_LOG_DIR"])
yaml_path = Path(os.environ["DE_TEST_YAML"])
configuration.load_bootstrap = lambda path=None: configuration._bootstrap(configuration.load_yaml(yaml_path))
from de.src import main
raise SystemExit(main.main(sys.argv[1:]))
' "$@"
'''
SYSTEMCTL = r'''#!/usr/bin/env bash
# systemctl GIẢ: ghi lệnh; trạng thái của unit là nội dung file $STUB_STATE/unit.<tên>, "enabled" là symlink trong default.target.wants; list-units TÔN TRỌNG --state; STUB_UNITS=none thì `cat` báo không có unit
echo "$*" >> "$STUB_STATE/calls.log"
shift  # --user
wants="$HOME/.config/systemd/user/default.target.wants"
mkdir -p "$wants"
verb="$1"; shift
states=""; units=()
for a in "$@"; do case "$a" in --state=*) states=",${a#--state=}," ;; --*|-*) ;; *) units+=("$a") ;; esac; done
case "$verb" in
  cat) [[ "${STUB_UNITS:-all}" == none ]] && exit 1; exit 0 ;;
  start) for u in "${units[@]}"; do echo active > "$STUB_STATE/unit.$u"; done ;;
  stop) for u in "${units[@]}"; do rm -f "$STUB_STATE/unit.$u"; done ;;
  enable) for u in "${units[@]}"; do ln -sfn /dev/null "$wants/$u"; [[ " $* " == *" --now "* ]] && echo active > "$STUB_STATE/unit.$u"
      if [[ -n "${STUB_LOG:-}" ]]; then  # tiến trình "ghi" log khởi động như thật, thêm dòng STUB_LOG
        label="${u#de-runner@}"; label="${label%.service}"; [[ "$u" == de-publisher.service ]] && file=de_run_publisher.log || file="de_run_runner_$label.log"
        { echo "$(date -u '+%F %T'),000 INFO    x[1] a.b:1: event=startup lane=x config_version=1"; echo "$(date -u '+%F %T'),000 $STUB_LOG"; } >> "$DE_LOG_DIR/$file"
      fi
    done ;;
  disable) for u in "${units[@]}"; do rm -f "$wants/$u"; [[ " $* " == *" --now "* ]] && rm -f "$STUB_STATE/unit.$u"; done ;;
  is-active) cat "$STUB_STATE/unit.${units[0]}" 2>/dev/null || echo inactive ;;
  list-units) for f in "$STUB_STATE"/unit.*; do [[ -e "$f" ]] || continue; st="$(cat "$f")"; [[ -z "$states" || "$states" == *",$st,"* ]] && echo "${f##*/unit.} loaded $st x x"; done ;;
  show) echo 0 ;;
esac
exit 0
'''


class Setup:
    def __init__(self, tmp: Path, port: int) -> None:
        self.tmp, self.port = tmp, port
        self.state = tmp / "state"
        self.state.mkdir()
        self.bin = tmp / "bin"
        self.bin.mkdir()
        (self.bin / "systemctl").write_text(SYSTEMCTL, encoding="utf-8")
        (self.bin / "py").write_text(PY_WRAPPER, encoding="utf-8")
        for name in ("systemctl", "py"):
            (self.bin / name).chmod(0o755)
        self.home = tmp / "home"
        self.wants = self.home / ".config" / "systemd" / "user" / "default.target.wants"
        self.wants.mkdir(parents=True)
        self.logs = tmp / "logs"
        self.logs.mkdir()
        self.yaml = tmp / "de_config.yaml"
        document = sample_document()
        for server in document["redis"]["servers"].values():
            server.update(host="127.0.0.1", port=port, password="")  # valores của TEST
        self.yaml.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
        self.document = document

    def env(self, **extra: str) -> dict[str, str]:
        return {**os.environ, "HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}", "STUB_STATE": str(self.state), "DE_PY": str(self.bin / "py"), "DE_TEST_PYTHON": sys.executable, "DE_TEST_YAML": str(self.yaml),
                "DE_CONFIG_FILE": str(self.yaml), "DE_LOG_DIR": str(self.logs), "DE_LAUNCH_MODE": "current", "DE_SAFE_WAIT": "off", "DE_VERIFY_WAIT": "1", "DE_START_WAIT": "0", "PYTHONPATH": str(ROOT), **extra}

    def menu(self, keys: str, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(ROOT / "run_de.sh")], input=keys, capture_output=True, text=True, env=self.env(**extra), cwd=ROOT, timeout=180, check=False)

    def main(self, *args: str, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([str(self.bin / "py"), "-m", "de.src.main", *args], capture_output=True, text=True, env=self.env(**extra), cwd=ROOT, timeout=120, check=False)

    def unit(self, name: str, state: str = "", *, enabled: bool = False) -> None:
        if state:
            (self.state / f"unit.{name}").write_text(state + "\n", encoding="utf-8")
        if enabled:
            (self.wants / name).symlink_to("/dev/null")

    def disabled(self) -> list[str]:
        return [line.split()[-1] for line in self.calls() if " disable " in f" {line} "]

    def calls(self) -> list[str]:
        path = self.state / "calls.log"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def started(self) -> list[str]:
        return [line for line in self.calls() if " enable " in f" {line} " or line.startswith("start ")]


@pytest.fixture
def setup(tmp_path: Path, temp_redis) -> Setup:
    return Setup(tmp_path, temp_redis.port)


def test_A3_list_processes_va_status_chi_doc(setup: Setup, temp_redis) -> None:
    empty = setup.main("--list-processes")
    assert empty.returncode == 3 and empty.stdout == "" and "no config" in empty.stderr
    assert setup.main("--status").returncode == 3
    assert configuration.load_config(setup.yaml, client=temp_redis) == 1
    before = temp_redis.dbsize()
    listed = setup.main("--list-processes")
    assert listed.returncode == 0 and listed.stdout.split() == ["combo", "ma_cross", "macd", "sma20"]
    status = setup.main("--status")
    assert status.returncode == 0 and status.stdout.startswith("config_version=1 trading_hours=off window=00:00-21:00 modules=4")
    assert temp_redis.dbsize() == before and temp_redis.hget("L_CONFIG:CHANGED", "_version") == "1"  # không ghi gì
    broken = yaml.safe_load(setup.yaml.read_text(encoding="utf-8"))
    for server in broken["redis"]["servers"].values():
        server["port"] = 1  # không ai nghe
    setup.yaml.write_text(yaml.safe_dump(broken), encoding="utf-8")
    down = setup.main("--list-processes")
    assert down.returncode == 4 and "cannot read the config" in down.stderr and "127.0.0.1" not in down.stderr + down.stdout


def test_A3_load_servers_tu_choi_host_trong_hoac_port_0() -> None:
    for host, port in (("", 6379), ("127.0.0.1", 0), ("  ", 1)):
        with pytest.raises(ValueError, match=r"fill redis\.servers\.aen in de_config\.yaml"):
            configuration.load_servers({"servers": {"aen": {"host": host, "port": port, "password": ""}}})
    assert configuration.load_servers({"servers": {"aen": {"host": "h", "port": 1, "password": ""}}})


def test_A4_start_tren_redis_trong_nap_roi_bat_publisher_cuoi(setup: Setup, temp_redis) -> None:
    result = setup.menu("1\ny\n\n0\n")
    assert result.returncode == 0, result.stderr
    assert temp_redis.hget("L_CONFIG:CHANGED", "_version") == "1"  # đã nạp MỘT lần
    started = [line.split()[-1] for line in setup.started()]
    assert started == ["de-runner@combo.service", "de-runner@ma_cross.service", "de-runner@macd.service", "de-runner@sma20.service", "de-publisher.service"]  # runner trước, publisher sau cùng
    assert "replace" not in " ".join(setup.calls())


def test_A4_start_tren_redis_da_co_config_khong_nap_lai(setup: Setup, temp_redis) -> None:
    assert configuration.load_config(setup.yaml, client=temp_redis) == 1
    result = setup.menu("1\ny\n\n0\n", DE_CONFIG_FILE=str(setup.tmp / "khong_co.yaml"))  # nếu nó thử nạp thì file này làm lỗi
    assert result.returncode == 0 and "NOT loaded again" in result.stdout
    assert temp_redis.hget("L_CONFIG:CHANGED", "_version") == "1" and len(setup.started()) == 5


def test_A4_R1_yaml_dang_cu_bi_tu_choi_khong_co_gi_len_redis_khong_tien_trinh_nao(setup: Setup, temp_redis) -> None:
    legacy = shared_config()  # dạng LỒNG cũ
    legacy["redis"]["servers"] = {"aen": {"host": "127.0.0.1", "port": setup.port, "password": ""}}
    legacy["redis"]["store"] = {"server": "aen", "db": 0, "key_prefix": "L_CONFIG"}
    old_file = setup.tmp / "old_form.yaml"
    old_file.write_text(yaml.safe_dump(legacy), encoding="utf-8")
    result = setup.menu("1\ny\n\n0\n", DE_CONFIG_FILE=str(old_file))
    assert "The load was refused" in result.stdout and "CLUSTER form" in result.stdout
    assert temp_redis.dbsize() == 0 and setup.started() == []


def test_A4_R2_chua_cai_unit_thi_bao_ro_khong_bat_gi_khong_dung_redis(setup: Setup, temp_redis) -> None:
    result = setup.menu("1\ny\n\n0\n", STUB_UNITS="none")
    assert "units" in result.stdout and "not installed" in result.stdout and "Redis was not touched" in result.stdout
    assert temp_redis.dbsize() == 0 and setup.started() == []  # chưa nạp (kiểm unit TRƯỚC khi nạp)
    assert not any(" enable " in f" {line} " or " start " in f" {line} " for line in setup.calls())


def test_A4_menu_khong_bao_gio_co_lenh_replace_va_khong_bao_gio_cai_unit() -> None:
    text = (ROOT / "run_de.sh").read_text(encoding="utf-8")
    for line in text.splitlines():
        if "--replace" in line:
            assert line.lstrip().startswith(("#", "echo")), line
    assert "install -D" not in text and "daemon-reload" not in text and "de_config.yaml\", encoding" not in text and "strategies" not in text.replace("strategy", "")


def test_A4_stop_chay_duoc_khi_redis_trong(setup: Setup, temp_redis) -> None:
    setup.unit("de-runner@macd.service", "active", enabled=True)
    setup.unit("de-publisher.service", "active", enabled=True)
    result = setup.menu("2\ny\n\n0\n")
    assert result.returncode == 0 and "DE is stopped" in result.stdout
    assert setup.disabled() == ["de-publisher.service", "de-runner@macd.service"]  # publisher trước
    assert temp_redis.dbsize() == 0


def test_C1_stop_xu_ly_ca_unit_dang_tu_bat_lai_loi_hoac_con_enabled(setup: Setup) -> None:
    setup.unit("de-runner@combo.service", "activating", enabled=True)  # auto-restart
    setup.unit("de-runner@ma_cross.service", "failed", enabled=True)
    setup.unit("de-runner@macd.service", "failed")  # lỗi, không enabled
    setup.unit("de-runner@sma20.service", enabled=True)  # không chạy nhưng còn enabled: sẽ chạy lại khi đăng nhập
    setup.unit("de-publisher.service", "activating")
    result = setup.menu("2\ny\n\n0\n")
    assert result.returncode == 0 and "DE is stopped" in result.stdout, result.stdout
    assert setup.disabled() == ["de-publisher.service", "de-runner@combo.service", "de-runner@ma_cross.service", "de-runner@macd.service", "de-runner@sma20.service"]
    assert list(setup.wants.iterdir()) == []


def test_C1_stop_khong_co_unit_nao_thi_noi_ro_va_khong_disable(setup: Setup) -> None:
    result = setup.menu("2\ny\n\n0\n")
    assert "No DE process is running or enabled" in result.stdout and setup.disabled() == []


KNOWN = "WARNING x[1] redis_connector.check_flags:1: event=notify_flags_unverified reason=config_denied: cannot check"


def test_B3_canh_bao_da_biet_khong_lam_start_bao_hong(setup: Setup) -> None:
    result = setup.menu("1\ny\n\n0\n", STUB_LOG=KNOWN)
    assert "RESULT: OK" in result.stdout, result.stdout


def test_B3_canh_bao_khac_van_bi_tinh_la_loi(setup: Setup) -> None:
    result = setup.menu("1\ny\n\n0\n", STUB_LOG="WARNING x[1] a.b:1: event=something_else")
    assert "RESULT: OK" not in result.stdout and "1 warning/error line(s)" in result.stdout


def _combo_labels(temp_redis) -> list[str]:
    return sorted(key.removeprefix("L_CONFIG:") for key in temp_redis.keys("L_CONFIG:DEPLOY:COMBO_*"))


def _running(setup: Setup) -> None:
    for name in ("de-runner@combo.service", "de-runner@ma_cross.service", "de-publisher.service"):
        setup.unit(name, "active", enabled=True)


def test_A6_chien_luoc_bi_tat_giu_runner_bat_lai_van_co(setup: Setup, temp_redis) -> None:
    assert configuration.load_config(setup.yaml, client=temp_redis) == 1
    local = configuration._bootstrap(setup.document)
    for label in _combo_labels(temp_redis):
        configuration.config_set(temp_redis, local, label, ["enabled=false"])
    _running(setup)
    result = setup.menu("1\ny\n\n0\n")
    assert "de-runner@combo.service" not in setup.disabled() and "de-runner@combo.service" in " ".join(setup.started()), result.stdout


@pytest.mark.parametrize("keys", ["1\ny\n\n0\n", "3\ny\n\n0\n"])
def test_A6_chien_luoc_bi_xoa_thi_runner_cua_no_bi_dung_va_tat(setup: Setup, temp_redis, keys: str) -> None:
    assert configuration.load_config(setup.yaml, client=temp_redis) == 1
    configuration.config_remove(temp_redis, configuration._bootstrap(setup.document), _combo_labels(temp_redis))
    _running(setup)
    result = setup.menu(keys)
    assert setup.disabled() == ["de-runner@combo.service"], result.stdout
    assert "no longer in the config" in result.stdout and "OLD-version" not in result.stdout
    assert not (setup.state / "unit.de-runner@combo.service").exists() and (setup.state / "unit.de-publisher.service").exists()
    assert (setup.wants / "de-runner@sma20.service").is_symlink()  # runner mới được bật lại cùng máy


@pytest.mark.parametrize("keys", ["1\ny\n\n0\n", "3\ny\n\n0\n"])
def test_A6_config_khong_co_chien_luoc_chi_bat_publisher(setup: Setup, temp_redis, keys: str) -> None:
    setup.yaml.write_text(yaml.safe_dump({key: value for key, value in setup.document.items() if key not in ("triggers", "modules", "deploys")}, sort_keys=False), encoding="utf-8")
    result = setup.menu(keys)
    if keys.startswith("3"):
        assert configuration.load_config(setup.yaml, client=temp_redis) == 1
        result = setup.menu(keys)
    assert (setup.state / "unit.de-publisher.service").exists(), result.stdout
    assert [path.name for path in setup.state.glob("unit.*")] == ["unit.de-publisher.service"]


def test_A6_log_co_byte_NUL_khong_lam_menu_bao_hong_gia(setup: Setup) -> None:
    for name in ("combo", "ma_cross", "macd", "sma20"):
        (setup.logs / f"de_run_runner_{name}.log").write_bytes(b"\x00" * 600)
    (setup.logs / "de_run_publisher.log").write_bytes(b"\x00" * 600)
    result = setup.menu("1\ny\n\n0\n", STUB_LOG=KNOWN)
    assert "RESULT: OK" in result.stdout, result.stdout


@pytest.mark.parametrize("keys", ["1\nn\n\n0\n", "3\n\n0\n"])
def test_K4_redis_trong_menu_noi_ro_va_chi_cach_khoi_phuc(setup: Setup, temp_redis, keys: str) -> None:
    result = setup.menu(keys)
    assert "publish NOTHING" in result.stdout and "BEFORE Start" in result.stdout and "--load-config <that file>" in result.stdout, result.stdout
    assert temp_redis.dbsize() == 0 and not setup.started()  # chỉ thêm chữ: trả lời N thì không nạp, không bật
