"""Dashboard mini của OE: backend của trang http://127.0.0.1:8765 — xem acc nào đang chạy, dừng / chạy / chạy lại từng acc, xem config (đã giấu bí mật) và log, sửa khối config của một acc hoặc thêm
acc mới (cấu hình nằm trên Redis) rồi để supervisor — hoặc chính dashboard khi supervisor không chạy — chạy / chạy lại đúng acc đó.

Việc duy nhất: ghép các cửa vào (config_store = Redis + YAML, process_control = tiến trình OE, ctrader_oauth = cTrader) cùng logic form của chính trang này thành các thao tác của trang và phục vụ qua HTTP.
Sửa config: kiểm form -> khối KHÔNG bí mật -> bản chờ trên Redis -> bộ nạp config thật đọc bản chờ -> đưa lên thẻ chính (+ mật khẩu MT5 vào file YAML). Form sai thì không ghi gì, không dừng gì.
Chạy:  run\\oe_dashboard.bat  rồi mở http://127.0.0.1:8765 — chỉ nghe trên 127.0.0.1 (trình duyệt trên chính VM này).
Trạng thái lấy từ thứ OE vẫn ghi sẵn: tiến trình của máy, log (run/<nhánh>/logs/<ACC>/oe.log) và nhật ký (run/<nhánh>/state/<ACC>/journal.sqlite, mở chỉ-đọc).
Dừng KHÔNG đóng vị thế: vị thế mở chỉ còn SL/TP trên sàn bảo vệ. Chạy từ chối nếu acc đang có launcher chạy, để không có hai OE cùng đặt lệnh một acc.
Mọi thao tác ghi vào run/dashboard/actions.log. POST cần mã chống giả mạo (đặt trong trang) + Host/Origin đúng — chặn trang web khác trên máy gọi vào cổng này.
"""

import argparse
import difflib
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import config_store  # noqa: E402
import ctrader_oauth  # noqa: E402
import process_control  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # oe_module/
HOST = "127.0.0.1"
PORT = 8765
STALE_SECONDS = {"ctrader": 120, "metatrader": 3900}  # OE đang chạy mà log im quá lâu thì báo "treo?". cTrader ghi nhịp tim mỗi 10 s (đo: khoảng lặng dài nhất 13 s); MT5 không có nhịp tim, giữa hai tín hiệu chỉ có
# SESSION_SUMMARY mỗi giờ (đo: khoảng lặng ≤ 3596 s) nên ngưỡng = 1 giờ + dư; nghĩa là OE MT5 treo chỉ bị báo sau ~65 phút
MAX_LOG_LINES = 500
_SECRET_KEY = re.compile(r"password|secret|token|api_key|webhook|key$", re.I)
_EVENT = re.compile(r"event=(\w+)")
_ERROR = re.compile(r'error="([^"]*)"')
NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
TIMEFRAME_RE = re.compile(r"[MHD]\d{1,3}")
SYMBOL_RE = re.compile(r"[A-Za-z0-9._#-]{1,24}")
CHANNEL_KEYS = ("strategy", "symbol", "timeframe", "broker_symbol", "source", "risk_percent")
SECTIONS = ("account_id", "tag", "platform", "state_backend", "risk", "protection", "channels")
SECRET_PLATFORM_KEYS = ("password", "client_secret", "api_key", "access_token", "refresh_token", "webhook_url")  # cùng danh sách với configuration.SECRET_PLATFORM_KEYS của lõi: không bao giờ lên Redis


# --------------------------------------------------------------------------------------------------
# Đọc config / log / nhật ký (chỉ đọc)
# --------------------------------------------------------------------------------------------------

def load_accounts(store):
    """Mọi acc có thẻ trên Redis: [{name, branch, tag, account_id, channels, strategies, total_percent, state_backend, config_version, enabled}]. Đọc lại mỗi lần để thấy config mới sửa."""
    accounts = []
    for name in store.names():
        card = store.card(name)
        block = json.loads(card["block"])
        accounts.append({"name": name, "branch": card["branch"], "tag": block.get("tag", ""), "account_id": block["account_id"], "channels": len(block["channels"]),
                         "strategies": sorted({channel["strategy"] for channel in block["channels"]}), "total_percent": block["risk"]["total_percent"],
                         "state_backend": block.get("state_backend", "redis"), "config_version": int(card["version"]), "enabled": card.get("enabled", "1") != "0"})
    return accounts


def sanitize(node):
    """Bản sao của config với mọi giá trị của khoá có vẻ là bí mật (password, secret, token, api_key, webhook, ...key) thay bằng ***."""
    if isinstance(node, dict):
        return {key: ("***" if _SECRET_KEY.search(str(key)) else sanitize(value)) for key, value in node.items()}
    if isinstance(node, list):
        return [sanitize(item) for item in node]
    return node


def read_log(path, now, stale_seconds):
    """Tình trạng log: tuổi file, số lần đăng nhập broker lỗi trong 10 phút, lỗi cuối, và `conn`: ok | login_failed | unknown (log im quá `stale_seconds` thì không thể khẳng định ok)."""
    info = {"age_s": None, "failures_10m": 0, "last_error": None, "conn": "unknown"}
    if not os.path.exists(path):
        return info
    info["age_s"] = max(0, round(now - os.path.getmtime(path)))
    last_start = last_fail = None
    for line in process_control.tail_lines(path):
        match = _EVENT.search(line)
        if not match:
            continue
        event, stamp = match.group(1), process_control.parse_stamp(line)
        if event == "STARTUP_COMPLETE":
            last_start = stamp
        elif event == "BROKER_CONNECT_FAILED":
            last_fail = stamp
            if stamp is not None and stamp >= now - 600:
                info["failures_10m"] += 1
                error = _ERROR.search(line)
                info["last_error"] = error.group(1)[:120] if error else None
    recovered = last_start is not None and (last_fail is None or last_start > last_fail)  # OE đã lên (STARTUP_COMPLETE) sau lần đăng nhập lỗi cuối
    if info["failures_10m"] and not recovered:
        info["conn"] = "login_failed"
    elif info["age_s"] <= stale_seconds and (not info["failures_10m"] or recovered):
        info["conn"] = "ok"
    return info


def read_journal(path, strategies):
    """Từ journal.sqlite (chỉ đọc): equity của snapshot cuối, tín hiệu cuối, số chân đang mở. None nếu chưa có file hoặc chưa có bảng.
    Chỉ đếm chân của `strategies` (các chiến lược acc đang chạy): chân FILLED của chiến lược đã bỏ khỏi config (combo cũ) không còn ai quản, không bao giờ được đóng sổ nên không phải vị thế đang mở."""
    if not os.path.exists(path):
        return None
    try:
        conn = sqlite3.connect("file:" + path.replace("\\", "/") + "?mode=ro", uri=True, timeout=5)
        try:
            snap = conn.execute("SELECT at, equity FROM snapshots ORDER BY at DESC LIMIT 1").fetchone()
            sig = conn.execute("SELECT received_at, strategy, symbol, timeframe, side FROM signals ORDER BY received_at DESC LIMIT 1").fetchone()
            open_legs = conn.execute("SELECT COUNT(*) FROM orders o WHERE o.status='FILLED' AND EXISTS (SELECT 1 FROM signals s WHERE s.signal_id = o.signal_id AND s.strategy IN (%s))"
                                     % ",".join("?" * len(strategies)), strategies).fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return {"snapshot": dict(zip(("at", "equity"), snap)) if snap else None, "last_signal": dict(zip(("at", "strategy", "symbol", "timeframe", "side"), sig)) if sig else None, "open_legs": open_legs}


# --------------------------------------------------------------------------------------------------
# Form <-> khối acc (logic thuần: không đọc file, không nối Redis, không chạy tiến trình)
# Khối acc (dict, từ thẻ Redis) -> FORM để hiện; FORM người dùng gửi lên -> khối acc KHÔNG bí mật để ghi vào thẻ Redis; so sánh trước/sau; kiểm các trường người dùng gõ.
# Các mục của form đè lên khối cũ, khoá lạ của khối cũ (risk.risk_decimals, discord_thread_id, de_redis...) giữ nguyên. Mật khẩu MT5 để trống khi sửa = giữ giá trị cũ (nó không nằm trên Redis).
# Mọi thứ còn lại (strategy/source hợp lệ, risk_basis, T, kSL, kênh trùng...) bộ nạp config thật kiểm lại ở validate_staged trước khi đưa lên thẻ chính.
# --------------------------------------------------------------------------------------------------

def _norm_channel(channel):
    result = {key: str(channel[key]).strip() for key in CHANNEL_KEYS[:5] if channel.get(key) not in (None, "")}
    result.setdefault("source", "raw")
    if channel.get("risk_percent") not in (None, ""):
        result["risk_percent"] = float(channel["risk_percent"])
    return result


def form_from_dict(branch, name, block):
    """Giá trị hiện tại của một acc (khối dict) dưới dạng form. Mật khẩu MT5 không nằm trong khối nên form luôn có password = ""."""
    platform, risk, protection = block["platform"], block["risk"], block["protection"]
    form = {"branch": branch, "name": name, "account_id": block["account_id"], "tag": block.get("tag", ""), "state_backend": block.get("state_backend", "redis"),
            "total_percent": risk["total_percent"], "risk_basis": risk.get("risk_basis", "balance"), "ksl": protection["ksl"], "legs_ktp": list(protection["legs_ktp"]),
            "channels": [_norm_channel(c) for c in block["channels"]]}
    if branch == "ctrader":
        form.update(environment=platform.get("environment", ""), token_file=platform["token_file"])
    else:
        form.update(password="", host=list(platform["host"]), server_timezone=platform["server_timezone"])
    return form


def template_form(branch, base=None):
    """Form trống cho acc mới: rủi ro / bảo vệ / kênh chép từ `base` (form của một acc có sẵn của nhánh; tên symbol là của broker đó — người dùng phải sửa nếu khác broker).
    Không có `base` thì dùng giá trị chuẩn và danh sách kênh rỗng."""
    base = base or {"state_backend": "redis", "total_percent": 10.0, "risk_basis": "balance", "ksl": 2.618, "legs_ktp": [2.618, 3.33, 4.236], "channels": []}
    form = {"branch": branch, "name": "", "account_id": None, "tag": "", **{key: base[key] for key in ("state_backend", "total_percent", "risk_basis", "ksl", "legs_ktp", "channels")}}
    if branch == "ctrader":
        form.update(environment="", token_file="")
    else:
        form.update(password="", host=[], server_timezone=base.get("server_timezone", ""))
    return form


def block_from_form(branch, form, old=None):
    """Khối acc để ghi vào thẻ Redis: các mục của form đè lên `old` (khối Redis hiện tại, giữ khoá lạ), KHÔNG có bí mật (mật khẩu MT5 đi đường file YAML)."""
    old = old or {}
    platform = {key: value for key, value in (old.get("platform") or {}).items() if key not in SECRET_PLATFORM_KEYS}
    if branch == "ctrader":
        platform["token_file"] = form["token_file"]
        if form.get("environment"):
            platform["environment"] = form["environment"]
        else:
            platform.pop("environment", None)
    else:
        platform.update(host=[str(h).strip() for h in form["host"]], server_timezone=str(form["server_timezone"]).strip())
    block = dict(old, account_id=int(form["account_id"]), tag=str(form.get("tag") or ""), platform=platform, state_backend=form["state_backend"],
                 risk=dict(old.get("risk") or {}, total_percent=float(form["total_percent"]), risk_basis=form["risk_basis"]),
                 protection=dict(old.get("protection") or {}, ksl=float(form["ksl"]), legs_ktp=[float(x) for x in form["legs_ktp"]]),
                 channels=[_norm_channel(c) for c in form["channels"]])
    for key in ("de_redis", "state_redis"):
        if isinstance(block.get(key), dict):
            block[key] = {k: v for k, v in block[key].items() if k != "password"}
    return block


def changed_sections(old_block, new_block):
    """Các mục (SECTIONS) khác nhau giữa hai khối; khối cũ None = khối mới hoàn toàn."""
    return [key for key in SECTIONS if not old_block or old_block.get(key) != new_block[key]]


def block_json_diff(old_block, new_block):
    """So sánh trước/sau dạng JSON thụt lề (khối Redis không có bí mật nên không cần che)."""
    dump = lambda block: json.dumps(block or {}, indent=1, ensure_ascii=False).splitlines()  # noqa: E731
    return "\n".join(difflib.unified_diff(dump(old_block), dump(new_block), "before", "after", lineterm="", n=2))


def _number(value, label, errors, *, high=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        errors.append(f"{label} must be a number")
        return
    if not number > 0 or (high is not None and number > high):
        errors.append(f"{label} must be greater than 0" + (f" and at most {high:g}" if high is not None else ""))


def form_errors(form, branch, kind, others, strategies):
    """Danh sách lỗi (rỗng = form hợp lệ). others = [{name, account_id, branch}] của MỌI acc KHÁC ở cả hai nhánh; strategies = tên các chiến lược có trong config.
    Tên file token cTrader (dạng, có sẵn chưa) do ctrader_oauth kiểm, không phải ở đây."""
    errors = []
    name = str(form.get("name", ""))
    if not NAME_RE.fullmatch(name):
        errors.append("Account name may only contain letters, digits, '-' and '_' (max 64 characters)")
    if any(o["name"] == name for o in others):
        errors.append(f"The name {name} is already used by another account (account names must be unique across both branches)")
    try:
        account_id = int(form.get("account_id"))
        if account_id <= 0:
            raise ValueError
        clash = next((o["name"] for o in others if o["account_id"] == account_id and o["branch"] == branch), None)
        if clash:
            errors.append(f"account_id {account_id} is already used by account {clash} — two OEs would trade the same broker account")
    except (TypeError, ValueError):
        errors.append("account_id must be a positive integer")
    _number(form.get("total_percent"), "T (total_percent)", errors, high=100)
    _number(form.get("ksl"), "kSL", errors)
    ktp = form.get("legs_ktp")
    if not isinstance(ktp, list) or not 1 <= len(ktp) <= 6:
        errors.append("legs_ktp must be a list of 1–6 numbers")
    else:
        for value in ktp:
            _number(value, "legs_ktp", errors)
    if branch == "metatrader":
        if not form.get("host"):
            errors.append("The server list needs at least one host:port line")
        if kind == "new" and not form.get("password"):
            errors.append("A new MT5 account needs a password")
        if not str(form.get("server_timezone") or "").strip():
            errors.append("server_timezone must not be empty (e.g. Europe/Athens)")
    channels = form.get("channels")
    if not isinstance(channels, list) or not channels:
        errors.append("At least one channel is required")
        return errors
    manual = [c.get("risk_percent") not in (None, "") for c in channels]
    if any(manual) and not all(manual):
        errors.append("Per-channel risk_percent: either every channel sets it or none does")
    seen = set()
    for index, channel in enumerate(channels, 1):
        label = f"Channel {index}"
        if str(channel.get("strategy", "")) not in strategies:
            errors.append(f"{label}: strategy {channel.get('strategy')!r} is not in the strategies section ({', '.join(strategies)})")
        if not SYMBOL_RE.fullmatch(str(channel.get("symbol", ""))):
            errors.append(f"{label}: invalid symbol")
        if not TIMEFRAME_RE.fullmatch(str(channel.get("timeframe", ""))):
            errors.append(f"{label}: timeframe must look like M10, H1, D1...")
        if not str(channel.get("broker_symbol", "")).strip():
            errors.append(f"{label}: missing broker_symbol")
        key = (channel.get("strategy"), str(channel.get("symbol", "")).upper(), str(channel.get("timeframe", "")).upper())
        if key in seen:
            errors.append(f"{label}: duplicate channel {key[0]} {key[1]} {key[2]}")
        seen.add(key)
    return errors


def validate_staged(root, branch, name, channel_count):
    """Bộ nạp config thật đọc thẻ CHỜ `OE_CFG_<ACC>:STAGED` với file YAML thật. Danh sách lỗi (rỗng = nạp được và đủ số kênh của form)."""
    count, text = process_control.print_channels(root, branch, name, suffix=":STAGED")
    if count is None:
        return ["The OE config loader refused the staged card: " + (text[-700:] or "no output")]
    if count != channel_count:
        return [f"The config loader sees {count} channels, the form has {channel_count}"]
    return []


# --------------------------------------------------------------------------------------------------
# Các thao tác của trang
# --------------------------------------------------------------------------------------------------

class Dashboard:
    def __init__(self, root=ROOT, *, store=None, processes=process_control.list_processes, kill=process_control.kill_pid, spawn=process_control.spawn_oe,
                 print_channels=process_control.print_channels, clock=time.time, init_state=process_control.init_state, oauth=ctrader_oauth, validate_staged=validate_staged):
        self.root, self.token, self._clock = root, secrets.token_urlsafe(24), clock
        self.store = store or config_store.ConfigStore.connect(*config_store.redis_settings(root))  # redis-py chỉ nối ở lệnh đầu tiên
        self._processes, self._kill, self._spawn, self._print_channels = processes, kill, spawn, print_channels
        self._init_state, self._oauth, self._validate_staged = init_state, oauth, validate_staged
        self._lock = threading.RLock()  # một thao tác dừng/chạy/ghi config tại một thời điểm (apply gọi lại act trong cùng luồng nên phải là RLock)

    def _account(self, name):
        """{name, branch} của acc có thẻ trên Redis; KeyError nếu không có. Tên acc luôn phải nằm trong cấu hình: không bao giờ ghép chuỗi từ người dùng vào đường dẫn hay lệnh."""
        card = self.store.card(name) if NAME_RE.fullmatch(name) else None
        if not card:
            raise KeyError(name)
        return {"name": name, "branch": card["branch"]}

    def _instance(self, account):
        return process_control.find_instances(self._processes(), [account])[0].get(account["name"])

    # ---- trạng thái ----
    def status(self):
        now = self._clock()
        accounts = load_accounts(self.store)
        instances, orphans = process_control.find_instances(self._processes(), accounts)
        rows = []
        for account in accounts:
            name, branch = account["name"], account["branch"]
            stale_seconds = STALE_SECONDS[branch]
            instance, log = instances.get(name), read_log(process_control.log_path(self.root, branch, name), now, stale_seconds)
            if not instance:
                state = "stopped"
            elif len(instance["launchers"]) > 1:
                state = "duplicate"
            elif not instance["mains"]:
                state = "starting"
            elif log["age_s"] is not None and log["age_s"] > stale_seconds:
                state = "stale"
            else:
                state = "running"
            uptime = max(0, round(now - instance["started"])) if instance and instance["started"] else None
            rows.append(dict(account, state=state, pids=sorted(instance["pids"]) if instance else [], uptime_s=uptime, log=log, run=self.store.run_card(name),
                             journal=read_journal(os.path.join(self.root, "run", branch, "state", name, "journal.sqlite"), account["strategies"])))
        return {"now": process_control.stamp(now), "accounts": rows, "orphans": orphans, "supervisor": self.store.supervisor()}

    # ---- thao tác ----
    def act(self, name, action):
        account = self._account(name)
        if action not in ("start", "stop", "restart"):
            raise ValueError(action)
        if self.store.supervisor()["alive"]:  # acc do supervisor quản: gửi lệnh qua Redis (kill tay sẽ bị supervisor "chữa" thành sập)
            self.store.command(name, action)
            return self._done(account, action, {"ok": True, "message": f"sent command {action} to the supervisor (it acts within a few seconds)"})
        with self._lock:
            if action in ("stop", "restart"):
                stopped = self._stop(account)
                if action == "stop":
                    return self._done(account, action, stopped)
            running = self._instance(account)
            if running:
                return self._done(account, action, {"ok": False, "message": "account is already running (launcher " + ", ".join(map(str, running["launchers"])) + ") — not starting another"})
            self._spawn(self.root, account["branch"], name)
            return self._done(account, action, {"ok": True, "message": f"started oe_run.bat {account['branch']} {name}"})

    def _stop(self, account):
        instance = self._instance(account)
        if not instance:
            return {"ok": True, "message": "account was already stopped"}
        if process_control.stop_instance(instance, self._kill, lambda: not self._instance(account), wait=8):
            return {"ok": True, "message": f"stopped {len(instance['pids'])} processes"}
        return {"ok": False, "message": "kill was sent but the processes are still there after 8 seconds"}

    def _audit(self, text):
        folder = os.path.join(self.root, "run", "dashboard")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "actions.log"), "a", encoding="utf-8") as handle:
            handle.write(f"{process_control.stamp(self._clock())} {text}\n")

    def _done(self, account, action, result):
        self._audit(f"{action} {account['name']} ok={result['ok']} {result['message']}")
        return result

    # ---- xem ----
    def log(self, name, lines=100):
        path = process_control.log_path(self.root, self._account(name)["branch"], name)
        return process_control.tail_lines(path)[-max(1, min(int(lines), MAX_LOG_LINES)):] if os.path.exists(path) else []

    def config(self, name):
        account = self._account(name)
        raw, block = config_store.read_yaml(self.root, account["branch"]), self.store.block(name)
        channels = block.pop("channels")
        return {"account": sanitize(block), "channel_count": len(channels), "shared": {key: sanitize(raw[key]) for key in ("platform", "de_redis", "state_redis", "strategies") if key in raw},
                "print_channels": self._print_channels(self.root, account["branch"], name)[1]}

    # ---- sửa config / thêm acc ----
    def form(self, name):
        account = self._account(name)
        return dict(form_from_dict(account["branch"], name, self.store.block(name)), strategies=config_store.yaml_strategies(self.root, account["branch"]))

    def template(self, branch):
        first = next((a for a in load_accounts(self.store) if a["branch"] == branch), None)  # acc đầu tiên của nhánh làm mẫu
        base = form_from_dict(branch, first["name"], self.store.block(first["name"])) if first else None
        return dict(template_form(branch, base), strategies=config_store.yaml_strategies(self.root, branch))  # nhánh lạ: ValueError ở đây

    def apply(self, form, dry_run=False):
        """Kiểm tra form -> khối KHÔNG bí mật -> bản chờ trên Redis -> bộ nạp config thật đọc bản chờ -> (dry_run: bỏ bản chờ, trả so sánh) -> [mật khẩu MT5 vào YAML] -> [acc mới: init-state] ->
        đưa lên thẻ chính (supervisor nghe sự kiện, tự chạy lại; supervisor không chạy thì dashboard tự chạy / chạy lại). Lỗi ở bước nào cũng dọn bản chờ + trả file YAML về như cũ.
        Mọi lỗi ở các bước kiểm tra trả {ok: False, errors: [...]} khi CHƯA ghi gì và chưa dừng gì."""
        branch, store = str(form.get("branch", "")), self.store
        strategies = config_store.yaml_strategies(self.root, branch)  # nhánh lạ: ValueError
        name = str(form.get("name", "")).strip()
        form = dict(form, name=name)
        card = store.card(name) if NAME_RE.fullmatch(name) else None
        kind = "edit" if card and card["branch"] == branch else "new"
        others = [a for a in load_accounts(store) if kind == "new" or a["name"] != name]  # sửa acc cũ thì bỏ chính nó; thêm acc mới thì giữ tất cả (trùng tên với acc nhánh kia cũng bị bắt)
        errors = form_errors(form, branch, kind, others, strategies)
        if branch == "ctrader":
            problem = ctrader_oauth.token_file_error(self.root, form.get("token_file"), must_exist=kind == "new")
            if problem:
                errors.append(problem)
        if errors:
            return {"ok": False, "errors": errors}
        old_block = store.block(name) if kind == "edit" else None
        new_block = block_from_form(branch, form, old_block)
        changed = changed_sections(old_block, new_block)
        password = form.get("password") if branch == "metatrader" else ""
        if not changed and not password:
            return {"ok": True, "dry_run": dry_run, "kind": kind, "changed": [], "message": "no configuration change — use the Restart button if you only want a restart"}
        with self._lock:
            store.stage(name, branch, new_block, "dashboard")
            errors = self._validate_staged(self.root, branch, name, len(form["channels"]))
            if errors or dry_run:
                store.drop_staged(name)
                if errors:
                    return {"ok": False, "errors": errors}
                return {"ok": True, "dry_run": True, "kind": kind, "changed": changed, "diff": block_json_diff(old_block, new_block), "password_changes": bool(password)}
            yaml_before = None
            try:
                if password:
                    yaml_before = config_store.set_password(self.root, branch, name, password)
                if kind == "new":  # sổ lệnh luôn là Redis: tài khoản mới cần thẻ META
                    ok, output = self._init_state(self.root, branch, name, suffix=":STAGED")
                    if not ok:
                        raise ValueError("init-state failed: " + output)
                version = store.promote(name)
            except Exception as error:  # noqa: BLE001 - mọi lỗi sau khi bắt đầu ghi: dọn lại rồi báo
                store.drop_staged(name)
                if yaml_before is not None:
                    config_store.write_text(self.root, branch, yaml_before)
                self._audit(f"apply {kind} {name} ROLLED BACK {type(error).__name__}")
                return {"ok": False, "errors": [str(error) + " (staged card dropped and YAML file restored)"], "rolled_back": True}
            action, note = self._restart_after_write(name, branch)
            self._audit(f"apply {kind} {name} v{version} changed={','.join(changed) or '-'} password={'yes' if password else 'no'} -> {action}")
        return {"ok": True, "kind": kind, "changed": changed, "version": version, "action": action, "message": f"wrote configuration version {version}; {note}"}

    def rollback(self, name):
        account = self._account(name)
        with self._lock:
            version, restored = self.store.rollback(name, "dashboard")
            action, note = self._restart_after_write(name, account["branch"])
            self._audit(f"rollback {name} to v{restored} -> v{version} -> {action}")
        return {"ok": True, "action": action, "message": f"restored the block to version {restored} (written as v{version}; press again to go back); {note}"}

    def _restart_after_write(self, name, branch):
        """Thẻ Redis vừa đổi (apply / rollback): supervisor sống thì nó tự chạy lại acc; không thì dashboard tự chạy lại (acc đang chạy) hoặc chạy (acc đang dừng). -> (action, câu mô tả)."""
        if self.store.supervisor()["alive"]:
            return "supervisor", "the supervisor will restart the account within a few seconds"
        action = "restart" if self._instance({"name": name, "branch": branch}) else "start"
        return action, f"the supervisor is NOT running, so the dashboard did the {action}: {self.act(name, action)['message']}"

    def _mark_used(self, accounts):
        used = {a["account_id"]: a["name"] for a in load_accounts(self.store) if a["branch"] == "ctrader"}
        return [dict(a, used_by=used.get(a["ctid"])) for a in accounts]

    def oauth_exchange(self, code, token_file):
        """Đổi mã OAuth -> file token riêng, rồi liệt kê các tài khoản token thấy. Mã không bao giờ vào nhật ký."""
        info = self._oauth.exchange_and_list(self.root, code, token_file, platform=config_store.read_yaml(self.root, "ctrader")["platform"])
        info["accounts"] = self._mark_used(info["accounts"])
        self._audit(f"oauth token file {token_file} created accounts={len(info['accounts'])}")
        return info

    def oauth_accounts(self, token_file):
        return {"accounts": self._mark_used(self._oauth.list_accounts(self.root, token_file, platform=config_store.read_yaml(self.root, "ctrader")["platform"]))}


# --------------------------------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------------------------------

def make_handler(dash):
    page_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
    get_routes = {  # q(khoá) = giá trị trong query string ("" nếu thiếu)
        "/api/status": lambda q: dash.status(),
        "/api/log": lambda q: {"lines": dash.log(q("account"), int(q("lines") or 100))},
        "/api/config": lambda q: dash.config(q("account")),
        "/api/form": lambda q: dash.form(q("account")),
        "/api/template": lambda q: dash.template(q("branch")),
    }
    post_routes = {
        "/api/action": lambda b: dash.act(str(b.get("account", "")), str(b.get("action", ""))),
        "/api/apply": lambda b: dash.apply(b.get("form") or {}, dry_run=bool(b.get("dry_run"))),
        "/api/rollback": lambda b: dash.rollback(str(b.get("account", ""))),
        "/api/oauth": lambda b: dash.oauth_exchange(b.get("code", ""), b.get("token_file", "")),
        "/api/oauth/accounts": lambda b: dash.oauth_accounts(b.get("token_file", "")),
    }

    class Handler(BaseHTTPRequestHandler):
        server_version = "OEDashboard"

        def log_message(self, fmt, *args):  # im lặng: nhật ký thao tác nằm ở run/dashboard/actions.log
            pass

        def _send(self, code, body, kind="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _guard(self, post=False):
            hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            origin = self.headers.get("Origin")
            if self.headers.get("Host") not in hosts or (origin is not None and origin not in {"http://" + host for host in hosts}):
                self._send(403, {"ok": False, "message": "Invalid Host/Origin"})
            elif post and not secrets.compare_digest(self.headers.get("X-OE-Token", ""), dash.token):
                self._send(403, {"ok": False, "message": "missing anti-forgery token — reload the page"})
            else:
                return True
            return False

        def _reply(self, call):
            try:
                self._send(200, call())
            except KeyError as error:
                self._send(404, {"ok": False, "message": f"{error.args[0]} is not in the configuration"})
            except (ValueError, RuntimeError) as error:
                self._send(400, {"ok": False, "message": str(error)})
            except (OSError, config_store.RedisError) as error:
                self._send(500, {"ok": False, "message": f"{type(error).__name__}: {error}"})

        def do_GET(self):
            if not self._guard():
                return
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if url.path == "/":
                with open(page_path, encoding="utf-8") as handle:
                    self._send(200, handle.read().replace("__TOKEN__", dash.token).encode("utf-8"), "text/html; charset=utf-8")
            elif url.path in get_routes:
                self._reply(lambda: get_routes[url.path](lambda key: query.get(key, [""])[0]))
            else:
                self._send(404, {"ok": False, "message": "no such page"})

        def do_POST(self):
            raw = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 2_000_000))  # luôn đọc hết thân yêu cầu TRƯỚC khi trả lời: trả 403 khi còn byte chưa đọc thì Windows có thể reset kết nối
            if not self._guard(post=True):
                return
            path = urlparse(self.path).path
            if path in post_routes:
                self._reply(lambda: post_routes[path](json.loads(raw or b"{}")))
            else:
                self._send(404, {"ok": False, "message": "no such page"})

    return Handler


def make_server(dash, host=HOST, port=PORT):
    server = ThreadingHTTPServer((host, port), make_handler(dash))
    server.daemon_threads = True
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="OE mini dashboard (listens on 127.0.0.1 only)")
    parser.add_argument("port", nargs="?", type=int, default=PORT)
    args = parser.parse_args(argv)
    server = make_server(Dashboard(), HOST, args.port)
    print(f"OE dashboard: http://{HOST}:{args.port}  (Ctrl+C to stop; running OEs are not affected)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
