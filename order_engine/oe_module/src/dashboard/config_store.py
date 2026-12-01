"""Nơi LƯU cấu hình acc — cửa DUY NHẤT tới cả hai chỗ (dashboard và supervisor dùng chung):
  1. Redis: thẻ cấu hình OE_CFG_<ACC> (khối acc KHÔNG bí mật), bản chờ, lịch sử, lệnh dashboard -> supervisor, trạng thái + nhịp tim supervisor, sự kiện keyspace mà supervisor nghe.
  2. File YAML của các nhánh (src/ctrader/ctrader_config.yaml, src/metatrader/mt5_config.yaml): `config_redis:` (địa chỉ Redis), mục dùng chung (`strategies:`, `platform:`) và BÍ MẬT —
     chỉ mật khẩu MT5 được ghi vào đây (một dòng, sửa tại chỗ), không bao giờ lên Redis.
Không import engine, không chạy tiến trình, không biết form. Lỗi Redis nổi lên thành RedisError để nơi gọi quyết định.

Khoá Redis:
  OE_CFG_<ACC>          HASH  version (int), enabled ("1"|"0"), branch, block (JSON của khối acc KHÔNG bí mật), updated_at, updated_by — OE đọc thẻ này lúc khởi động; supervisor nghe sự kiện của nó
  OE_CFG_<ACC>:STAGED   HASH  cùng dạng, version = version hiện tại + 1: bản CHỜ để bộ nạp config thật kiểm (OE_CFG_SUFFIX=:STAGED) trước khi đưa lên thẻ chính
  OE_CFG_<ACC>:HIST     LIST  20 phiên bản trước (JSON {version, block, updated_at, updated_by}), mới nhất ở đầu — để khôi phục
  OE_RUN_<ACC>          HASH  supervisor ghi (state, desired, running_version, last_error...); dashboard chỉ ghi field `command` (start|stop|restart) vào đây
  OE_SUPERVISOR         HASH  nhịp tim của supervisor (pid, beat_at, ...)
Đưa bản chờ lên thẻ chính là MỘT giao dịch (MULTI): đẩy bản cũ vào lịch sử, HSET thẻ chính một lần (nên chỉ MỘT sự kiện keyspace), xoá bản chờ.
"""

import json
import os
import re
from datetime import datetime, timezone

import redis
import yaml

RedisError = redis.RedisError
CFG_PREFIX, RUN_PREFIX, SUPERVISOR_KEY = "OE_CFG_", "OE_RUN_", "OE_SUPERVISOR"
HISTORY_KEEP = 20
STAMP = "%Y-%m-%dT%H:%M:%SZ"  # dạng mốc giờ của các field trong thẻ (updated_at, beat_at)
BRANCH_FILES = {"ctrader": "ctrader_config.yaml", "metatrader": "mt5_config.yaml"}


# --------------------------------------------------------------------------------------------------
# Redis
# --------------------------------------------------------------------------------------------------

class ConfigStore:
    def __init__(self, client, db=0):
        self._c, self.db, self._pubsub = client, db, None

    @classmethod
    def connect(cls, host, port, db, password, username=None, *, timeout=10):
        return cls(redis.Redis(host=host, port=port, db=db, password=password or None, username=username or None, decode_responses=True, socket_timeout=timeout,
                               socket_connect_timeout=5, socket_keepalive=True, health_check_interval=15), db)

    # ---- đọc ----
    def names(self):
        return sorted(key[len(CFG_PREFIX):] for key in self._c.scan_iter(match=CFG_PREFIX + "*", count=200) if ":" not in key[len(CFG_PREFIX):])

    def card(self, name, suffix=""):
        return self._c.hgetall(f"{CFG_PREFIX}{name}{suffix}")

    def block(self, name, suffix=""):
        card = self.card(name, suffix)
        return json.loads(card["block"]) if card else None

    def run_card(self, name):
        return self._c.hgetall(RUN_PREFIX + name)

    def supervisor(self):
        """Nhịp tim của supervisor + `alive` (nhịp tim trong 30 giây gần nhất) + `age_s`."""
        beat = self._c.hgetall(SUPERVISOR_KEY)
        age = max(0, int((datetime.now(timezone.utc) - datetime.strptime(beat["beat_at"], STAMP).replace(tzinfo=timezone.utc)).total_seconds())) if beat else None
        return dict(beat, alive=age is not None and age <= 30, age_s=age)

    # ---- ghi (dashboard) ----
    def stage(self, name, branch, block, by):
        """Ghi bản CHỜ (version = hiện tại + 1) và trả số phiên bản. Chưa ảnh hưởng gì: OE và supervisor không đọc :STAGED."""
        live = self.card(name)
        version = int(live.get("version", 0)) + 1
        self._c.hset(f"{CFG_PREFIX}{name}:STAGED", mapping={"version": version, "enabled": live.get("enabled", "1"), "branch": branch,
                                                              "block": json.dumps(block, ensure_ascii=False), "updated_at": datetime.now(timezone.utc).strftime(STAMP), "updated_by": by})
        return version

    def drop_staged(self, name):
        self._c.delete(f"{CFG_PREFIX}{name}:STAGED")

    def promote(self, name):
        """Bản chờ -> thẻ chính, MỘT giao dịch. ValueError nếu không có bản chờ hoặc thẻ chính đã đổi từ lúc chuẩn bị. Trả số phiên bản mới."""
        live_key = f"{CFG_PREFIX}{name}"
        staged, live = self._c.hgetall(live_key + ":STAGED"), self._c.hgetall(live_key)
        if not staged:
            raise ValueError("no staged card to promote")
        if int(staged["version"]) != int(live.get("version", 0)) + 1:
            raise ValueError("the config card changed after the staged copy was prepared — start over")
        pipe = self._c.pipeline(transaction=True)
        if live:
            pipe.lpush(live_key + ":HIST", json.dumps({"version": int(live["version"]), "block": json.loads(live["block"]), "updated_at": live["updated_at"], "updated_by": live["updated_by"]},
                                                      ensure_ascii=False))
            pipe.ltrim(live_key + ":HIST", 0, HISTORY_KEEP - 1)
        pipe.hset(live_key, mapping=staged)
        pipe.delete(live_key + ":STAGED")
        pipe.execute()
        return int(staged["version"])

    def rollback(self, name, by):
        """Đưa lên phiên bản liền trước (từ lịch sử) dưới dạng phiên bản MỚI; bản đang dùng vào lịch sử nên bấm lần nữa là quay lại. Trả (version mới, version được khôi phục)."""
        newest = self._c.lindex(f"{CFG_PREFIX}{name}:HIST", 0)
        if newest is None:
            raise ValueError("no previous version to restore")
        previous = json.loads(newest)
        self.stage(name, self.card(name)["branch"], previous["block"], by)
        return self.promote(name), previous["version"]

    def command(self, name, command):
        self._c.hset(RUN_PREFIX + name, "command", command)

    # ---- ghi và nghe (supervisor) ----
    def subscribe(self):
        self._pubsub = self._c.pubsub(ignore_subscribe_messages=True)
        self._pubsub.psubscribe(f"__keyspace@{self.db}__:{CFG_PREFIX}*", f"__keyspace@{self.db}__:{RUN_PREFIX}*")

    def next_event(self, timeout):
        """("cfg" | "run", tên acc) hoặc None. Bỏ qua thẻ phụ (OE_CFG_<ACC>:STAGED / :HIST) và các khoá khác."""
        message = self._pubsub.get_message(timeout=timeout)
        if not message:
            return None
        key = message["channel"].split(":", 1)[1]
        for kind, prefix in (("cfg", CFG_PREFIX), ("run", RUN_PREFIX)):
            if key.startswith(prefix) and ":" not in key[len(prefix):]:
                return kind, key[len(prefix):]
        return None

    def pop_command(self, name):
        pipe = self._c.pipeline(transaction=True)
        pipe.hget(RUN_PREFIX + name, "command")
        pipe.hdel(RUN_PREFIX + name, "command")
        return pipe.execute()[0]

    def write_run(self, name, mapping):
        self._c.hset(RUN_PREFIX + name, mapping={key: "" if value is None else str(value) for key, value in mapping.items()})

    def heartbeat(self, mapping):
        self._c.hset(SUPERVISOR_KEY, mapping={key: str(value) for key, value in mapping.items()})

    def close(self):
        try:
            if self._pubsub is not None:
                self._pubsub.close()
            self._c.close()
        except (redis.RedisError, OSError):  # đóng một kết nối đã chết không được che lỗi gốc
            pass


# --------------------------------------------------------------------------------------------------
# YAML
# --------------------------------------------------------------------------------------------------

def yaml_path(root, branch):
    """Đường dẫn file config của nhánh; ValueError nếu nhánh lạ."""
    if branch not in BRANCH_FILES:
        raise ValueError(f"branch must be one of {', '.join(BRANCH_FILES)}")
    return os.path.join(root, "src", branch, BRANCH_FILES[branch])


def read_yaml(root, branch):
    with open(yaml_path(root, branch), encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def yaml_strategies(root, branch):
    return sorted(read_yaml(root, branch)["strategies"])


def redis_settings(root):
    """(host, port, db, password, username) của `config_redis:` trong file config cTrader; mật khẩu dạng ${BIẾN} lấy từ biến môi trường (như bộ nạp config của OE)."""
    block = read_yaml(root, "ctrader")["config_redis"]
    password = str(block.get("password", ""))
    match = re.fullmatch(r"\$\{([A-Z0-9_]+)\}", password)
    return str(block["host"]), int(block["port"]), int(block["db"]), os.environ[match.group(1)] if match else password, block.get("username")


def write_text(root, branch, text):
    """Ghi nguyên tử (file tạm cạnh đó rồi os.replace), không đổi kiểu xuống dòng."""
    file = yaml_path(root, branch)
    with open(file + ".tmp", "wb") as handle:
        handle.write(text.encode("utf-8"))
    os.replace(file + ".tmp", file)


def set_password(root, branch, name, value):
    """Đặt `platform.password` của acc `name` trong file config nhánh: sửa đúng MỘT dòng tại chỗ (chú thích và kiểu xuống dòng giữ nguyên); acc chưa có khối thì thêm khối tối thiểu ngay dưới
    `accounts:`. Đọc lại bằng YAML để chắc mật khẩu nằm đúng chỗ TRƯỚC khi ghi. Trả văn bản trước khi ghi để nơi gọi trả file về cũ nếu bước sau lỗi."""
    with open(yaml_path(root, branch), "rb") as handle:
        before = handle.read().decode("utf-8")
    newline = "\r\n" if "\r\n" in before else "\n"
    lines = before.split(newline)
    item = "      password: " + json.dumps(value)  # chuỗi JSON cũng là chuỗi YAML trong nháy kép hợp lệ
    start = next((i for i, line in enumerate(lines) if line.rstrip() == f"  {name}:"), None)
    if start is None:
        top = next(i for i, line in enumerate(lines) if line.startswith("accounts:"))
        lines[top + 1:top + 1] = [f"  {name}:", "    config_source: redis", "    platform:", item]
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].strip() and not lines[i].startswith("    ")), len(lines))  # khối kết thúc ở acc kế hoặc khoá cấp 1
        spot = next((i for i in range(start + 1, end) if lines[i].startswith("      password:")), None)
        if spot is not None:
            lines[spot] = item
        else:
            platform = next((i for i in range(start + 1, end) if lines[i].rstrip() == "    platform:"), None)
            if platform is None:
                raise ValueError(f"the {name} block has no `platform:` section in the YAML file — add the password there by hand")
            lines.insert(platform + 1, item)
    after = newline.join(lines)
    if yaml.safe_load(after)["accounts"][name]["platform"]["password"] != value:
        raise ValueError("the password could not be placed safely in the YAML file — add it there by hand")
    write_text(root, branch, after)
    return before
