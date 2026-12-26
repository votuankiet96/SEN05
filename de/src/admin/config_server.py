"""Trang cấu hình của DE: thêm, sửa, bật tắt, xoá lần triển khai bằng cách CHỌN, xem trước rồi mới ghi, hoàn tác lần ghi gần nhất. Tiến trình RIÊNG, chạy khi người dùng mở (mục của run_de.sh); chart vẫn chỉ đọc.

Ghi: chỉ qua ``configuration.apply_change_set`` (kiểm trọn, so phiên bản), sau khi đã xuất toàn bộ config cũ vào ``de/config_history/``. Không đụng ``GLOBAL:*``, địa chỉ Redis, nạp file, hay bật/tắt tiến trình: trạng thái
runner chỉ ĐỌC bằng ``systemctl --user is-active``.

Bảo vệ (rào chắn, không phải ranh giới bảo mật: mọi tiến trình của tài khoản này đều gọi được, như dòng lệnh): chỉ nghe loopback; MỌI yêu cầu phải có Host đúng; yêu cầu ghi cần mã riêng của tiến trình, Origin đúng và JSON.

Chạy: ``./.venv/bin/python -m de.src.admin.config_server`` rồi mở http://127.0.0.1:8519
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import secrets
import subprocess
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import redis
from flask import Flask, Response, request
from werkzeug.serving import BaseWSGIServer, WSGIRequestHandler, make_server

from de.src import configuration
from de.src.admin import changes
from de.src.redis_connector import make_client, read_clusters

LOOPBACK = ("127.0.0.1", "localhost", "::1")
DEFAULT_PORT = 8519
HISTORY_DIR = Path(__file__).resolve().parents[2] / "config_history"
_HERE = Path(__file__).resolve().parent
_PREVIEWS_KEPT = 20
READ_TIMEOUT = 10  # giây: kết nối không gửi gì bị đóng
LOGGER = logging.getLogger(__name__)


def runner_state(name: str) -> str:
    """``running`` chỉ khi systemd nói ``active``; không đọc được thì ``unknown``, không bao giờ đoán là đang chạy."""
    if not re.fullmatch(r"[a-z0-9_]+", name):
        return changes.UNKNOWN
    try:
        result = subprocess.run(["systemctl", "--user", "is-active", f"de-runner@{name}.service"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return changes.UNKNOWN
    word = result.stdout.strip()
    if word == "active":
        return changes.RUNNING
    return changes.NOT_RUNNING if word in ("inactive", "failed", "activating", "deactivating", "reloading") else changes.UNKNOWN


def _decoded(fields: dict[str, str]) -> dict[str, Any]:
    return {key: configuration.decode_value(value) for key, value in fields.items() if not key.startswith("_")}


class Page:
    """Trạng thái của MỘT tiến trình trang: bản xem trước đang chờ xác nhận và lần ghi có thể hoàn tác (chỉ trong bộ nhớ)."""

    def __init__(self, local: dict[str, Any], *, state_of: Callable[[str], str], history_dir: Path) -> None:
        self.local, self.state_of, self.history_dir = local, state_of, history_dir
        store = local["store"]
        self.prefix = store["key_prefix"]
        self.client = make_client(host=store["host"], port=store["port"], password=store["password"], db=store["db"])
        self.pending: dict[str, tuple[int, changes.Change]] = {}
        self.undo: tuple[int, changes.Change] | None = None
        self.lock = threading.Lock()  # mỗi kết nối một luồng; pending và undo dùng chung nên xem trước và ghi chạy từng cái một

    def snapshot(self) -> tuple[int, dict[str, dict[str, str]]]:
        found = read_clusters(self.client, self.prefix)
        if found is None:
            raise configuration.ConfigRefused("no config on Redis; load the first config with run_de.sh (Start DE)")
        return found

    def state(self) -> dict[str, Any]:
        version, clusters = self.snapshot()
        deploys = []
        runners: dict[str, str] = {}
        undo = self.undo  # một lần đọc: luồng ghi có thể đổi nó
        for label in sorted(label for label in clusters if label.startswith("DEPLOY:")):
            deploy = _decoded(clusters[label])
            trigger = _decoded(clusters[f"TRIGGER:{label.partition(':')[2]}"])
            modules = [{**_decoded(clusters[ref]), "timeframe": ref.rsplit("_", 1)[1]} for ref in deploy["trends"]]
            for name in (trigger["type"], *(module["name"] for module in modules)):
                runners.setdefault(name, self.state_of(name))
            _, symbol, frame = label.partition(":")[2].split("_")
            deploys.append({"label": label, "symbol": symbol, "timeframe": frame, "trigger": trigger, "deploy": deploy, "trends": modules})
        return {"version": version, "choices": changes.choices(clusters), "deploys": deploys, "runners": runners, "undo": undo is not None and undo[0] == version}

    def _offer(self, version: int, clusters: dict[str, dict[str, str]], change: changes.Change) -> dict[str, Any]:
        shown = changes.preview(clusters, self.local["servers"], change, self.state_of)
        token = secrets.token_urlsafe(16)
        self.pending[token] = (version, change)
        while len(self.pending) > _PREVIEWS_KEPT:
            del self.pending[next(iter(self.pending))]
        return {"preview_id": token, "version": version, **shown}

    def preview(self, body: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            return self._preview(body)

    def _preview(self, body: dict[str, Any]) -> dict[str, Any]:
        version, clusters = self.snapshot()
        if body.get("action") == "undo":
            if self.undo is None:
                raise configuration.ConfigRefused("nothing to undo (undo is kept only while this page process runs)")
            if self.undo[0] != version:
                raise configuration.ConfigRefused("the config changed since that write: it cannot be undone from here")
            return self._offer(version, clusters, self.undo[1])
        return self._offer(version, clusters, changes.build(clusters, body))

    def apply(self, body: dict[str, Any]) -> dict[str, Any]:
        """Ghi ĐÚNG bản đã xem trước, trên phiên bản mà nó được dựng."""
        with self.lock:
            return self._apply(body)

    def _apply(self, body: dict[str, Any]) -> dict[str, Any]:
        offered = self.pending.pop(str(body.get("preview_id")), None)
        if offered is None:
            raise configuration.ConfigRefused("that preview is gone: preview again")
        version, change = offered
        current, clusters = self.snapshot()
        if current != version:
            raise configuration.ConfigRefused("the config changed since the preview; nothing written; preview again")
        shown = changes.preview(clusters, self.local["servers"], change, self.state_of)  # cảnh báo lặp lại SAU khi ghi, theo trạng thái runner lúc này
        self.history_dir.mkdir(parents=True, exist_ok=True)
        export = self.history_dir / f"{datetime.now(UTC):%Y%m%dT%H%M%S%f}_v{version}.yaml"
        configuration.config_export(self.client, self.prefix, export)
        new_version = configuration.apply_change_set(self.client, self.local, version, clusters, put=change.put, remove=change.remove)
        self.undo = None if change.action == "undo" else (new_version, changes.inverse(clusters, change))
        LOGGER.info("event=config_page_write version=%d action=%s clusters=%s", new_version, change.action, ",".join((*change.put, *change.remove)))
        return {"version": new_version, "notes": shown["notes"], "export": export.name}


def _json(payload: dict[str, Any], status: int = 200) -> Response:
    response = Response(json.dumps(payload, separators=(",", ":")), status=status, mimetype="application/json")
    response.headers["Cache-Control"] = "no-store"
    return response


def create_app(local: dict[str, Any] | None = None, *, port: int = DEFAULT_PORT, state_of: Callable[[str], str] = runner_state, history_dir: Path = HISTORY_DIR) -> Flask:
    app = Flask(__name__)
    page = Page(local or configuration.load_bootstrap(), state_of=state_of, history_dir=history_dir)
    token = secrets.token_urlsafe(32)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

    def guard() -> Response | None:
        if request.headers.get("Host") not in hosts:  # chặn DNS rebinding, kể cả trang phát mã ghi
            return _json({"error": "wrong Host"}, 403)
        if request.method == "POST":
            if request.headers.get("Origin") != f"http://{request.headers.get('Host')}":
                return _json({"error": "wrong Origin"}, 403)
            if not secrets.compare_digest(request.headers.get("X-DE-Token", "").encode(), token.encode()):
                return _json({"error": "wrong token: reload the page"}, 403)
            if not request.is_json:
                return _json({"error": "JSON only"}, 415)
        return None

    @app.after_request
    def headers(response: Response) -> Response:
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        response.headers["Cache-Control"] = "no-store"
        return response

    def respond(build: Callable[[], dict[str, Any]]) -> Response:
        try:
            return _json(build())
        except configuration.ConfigRefused as exc:
            return _json({"error": str(exc)}, 409)
        except redis.RedisError:
            return _json({"error": "Redis is not responding"}, 503)  # không chép lỗi gốc: nó có địa chỉ
        except (KeyError, TypeError, ValueError) as exc:
            return _json({"error": str(exc).strip('"')}, 400)
        except OSError:
            LOGGER.exception("event=config_page_error")
            return _json({"error": "cannot write the export of the previous config; nothing written"}, 500)

    def body() -> dict[str, Any]:
        found = request.get_json(silent=True)
        if not isinstance(found, dict):
            raise TypeError("send a JSON object")
        return found

    def index() -> Response:
        page_text = (_HERE / "config_page.html").read_text(encoding="utf-8").replace("/*de-frame*/", (_HERE.parent / "chart" / "frame.css").read_text(encoding="utf-8"), 1)
        return Response(page_text.replace("__TOKEN__", token), mimetype="text/html")

    def health() -> Response:
        return _json({"status": "ok", "page": "config"})

    def api_state() -> Response:
        return respond(page.state)

    def api_preview() -> Response:
        return respond(lambda: page.preview(body()))

    def api_apply() -> Response:
        return respond(lambda: page.apply(body()))

    app.before_request(guard)
    for path, view, method in (("/", index, "GET"), ("/health", health, "GET"), ("/api/state", api_state, "GET"), ("/api/preview", api_preview, "POST"), ("/api/apply", api_apply, "POST")):
        app.add_url_rule(path, view.__name__, view, methods=[method])
    return app


class _Handler(WSGIRequestHandler):
    timeout = READ_TIMEOUT


def serve(app: Flask, host: str, port: int) -> BaseWSGIServer:
    """Mỗi kết nối một luồng, có hạn chờ đọc: một kết nối nằm im không chặn được trang."""
    return make_server(host, port, app, threaded=True, request_handler=_Handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DE configuration page (loopback only).")
    parser.add_argument("--host", default=LOOPBACK[0])
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    if args.host not in LOOPBACK:
        parser.error("this page has no login: it listens on 127.0.0.1, localhost or ::1 only")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(f"de config page: http://{args.host}:{args.port}  (Ctrl+C to stop)")
    serve(create_app(port=args.port), args.host, args.port).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
