"""
Máy chủ chart của DE: trang web CHỈ ĐỌC, chạy khi người dùng mở nó (không phải một tiến trình của DE, không có unit systemd).

Vẽ nến mà Core ghi (Redis nguồn), tín hiệu thô của chiến lược (``{strategy_signal}_*``), tín hiệu cuối đã lọc trend (``{final_signal}_*``) và các yếu tố trend (``{trend_result}_*``) của DE đang chạy; việc dựng dữ liệu là của ``chart_data.py``.
``/overview`` (``overview_page.html``, dữ liệu ở ``overview_data.py``) là trang tổng quan: tiến trình, nến mới nhất, mọi lần triển khai.
Ba trang riêng: ``/`` (``chart_page.html``: biểu đồ) và ``/audit`` (``audit_page.html``: kiểm DE có chạy đúng cơ chế keyspace và luật epoch không, dữ liệu ở ``audit_data.py``) nhớ cùng lựa chọn qua địa chỉ: chọn một khung nhìn (chiến lược hoặc chiến lược.profile) rồi symbol; khung trigger và các yếu tố trend (mỗi yếu tố một khung) do config quy định nên không chọn tự do.
``/stats`` (``stats_page.html``, dữ liệu ở ``stats_data.py``) đếm tín hiệu của CẢ HỆ THỐNG từ lần nạp config mới nhất: thô, được phát, tại điểm epoch, OE đặt lệnh đúng lúc; không chọn khung nhìn và không tự làm mới (tính khi mở trang và khi bấm Refresh).

Config lấy từ Redis (phiên bản MỚI NHẤT, ``configuration.fetch_plan``) và nạp lại mỗi ``CONFIG_REFRESH_SECONDS`` giây, nên ``--load-config`` rồi thì chart tự theo. Địa chỉ và mật khẩu Redis lấy từ ``de_config.yaml``
(``configuration.load_bootstrap``), chỉ giữ trong bộ nhớ. Trình duyệt hỏi ``/api/view`` mỗi vài giây kèm "dấu vân tay" của khung nhìn đang giữ; không đổi thì server chỉ trả ``changed: false``.

File này KHÔNG làm các việc sau:
    - Không ghi, xoá hay đặt hạn gì ở Redis: chỉ lệnh đọc, trên kết nối riêng của chart (``redis_connector.make_client``), không dùng chung với tiến trình DE nào. Mọi route đều là GET.
    - Không sửa hay khởi động lại DE; không có route nào làm thay đổi trạng thái.

Chạy (từ gốc repo, khi cần xem): ``./.venv/bin/python -m de.src.chart.chart_server`` rồi mở http://127.0.0.1:8518 ; dừng bằng Ctrl+C. Mặc định chỉ nghe ở 127.0.0.1.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

import redis
from flask import Flask, Response, jsonify, request

from de.src import configuration
from de.src.chart import audit_data, chart_data, overview_data, stats_data
from de.src.redis_connector import make_client

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8518
CONFIG_REFRESH_SECONDS = 10
_HERE = Path(__file__).resolve().parent
_VENDOR_JS_PATH = _HERE / "vendor" / "lightweight-charts.js"
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
LOGGER = logging.getLogger(__name__)


class BadParameter(ValueError):
    """Tham số sai của một yêu cầu: lời của ``parse_request`` (do mã DE viết) là lời DUY NHẤT của ngoại lệ được trả ra ngoài."""


def _host_name(header: str) -> str:
    """Phần tên của header ``Host`` (bỏ cổng; ``[::1]`` bỏ ngoặc)."""
    if header.startswith("["):
        return header[1:].partition("]")[0]
    return header.partition(":")[0]


class Provider:
    """Giữ ``Context`` hiện hành và nạp lại config từ Redis tối đa mỗi ``CONFIG_REFRESH_SECONDS`` giây. Nạp lỗi mà đã có config cũ thì giữ bản cũ; chưa có bản nào thì để lỗi nổi lên cho route trả 503."""

    def __init__(
        self,
        local: dict[str, Any],
        *,
        loader: Callable[[], tuple[int, configuration.Plan]] | None = None,
        connect: Callable[[dict[str, Any], int], redis.Redis] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._loader = loader or (lambda: configuration.fetch_plan(local))
        self._connect = connect or self._cached_connect
        self._clock = clock
        self._clients: dict[tuple[Any, ...], redis.Redis] = {}
        self._context: chart_data.Context | None = None
        self._loaded_at = 0.0

    def _cached_connect(self, endpoint: dict[str, Any], db: int) -> redis.Redis:
        timeouts = self._context.plan.timeouts if self._context is not None else {}
        key = (endpoint["host"], endpoint["port"], db)
        if key not in self._clients:
            self._clients[key] = make_client(host=endpoint["host"], port=endpoint["port"], password=endpoint["password"], db=db, **timeouts)
        return self._clients[key]

    def get(self) -> chart_data.Context:
        if self._context is None or self._clock() - self._loaded_at >= CONFIG_REFRESH_SECONDS:
            try:
                version, plan = self._loader()
            except (redis.RedisError, RuntimeError, ValueError, KeyError, TypeError):
                if self._context is None:
                    raise
            else:
                self._context = chart_data.Context(version, plan, self._connect)
            self._loaded_at = self._clock()
        assert self._context is not None
        return self._context


@lru_cache(maxsize=8)
def _read_page(name: str) -> str:
    """Nội dung một trang HTML nằm cạnh file này (``chart_page.html``, ``audit_page.html``, ``stats_page.html``, ``overview_page.html``), đã chèn khung chung ``frame.css``; đọc một lần, nhớ lại."""
    return (_HERE / name).read_text(encoding="utf-8").replace("/*de-frame*/", (_HERE / "frame.css").read_text(encoding="utf-8"), 1)


@lru_cache(maxsize=1)
def _read_vendor_js() -> str:
    """Thư viện Lightweight Charts v4.2.1 (Apache 2.0) đã chép sẵn trong ``vendor/``: phục vụ từ chính máy chủ này, không cần internet."""
    return _VENDOR_JS_PATH.read_text(encoding="utf-8")


def _json(payload: dict[str, Any], status: int = 200) -> Response:
    """JSON gọn, không cache (trang hỏi lại liên tục)."""
    response = Response(json.dumps(payload, separators=(",", ":")), status=status, mimetype="application/json")
    response.headers["Cache-Control"] = "no-store"
    return response


def create_app(provider: Provider | None = None, *, overview: overview_data.Overview | None = None, host: str = DEFAULT_HOST) -> Flask:
    """Dựng app Flask. ``provider`` và ``overview`` truyền vào (test) thay cho việc đọc config và mở kết nối Redis thật. ``host`` là địa chỉ máy chủ nghe: ngoài loopback, chỉ tên đó được chấp nhận ở header ``Host``."""
    app = Flask(__name__)
    if provider is None:
        local = configuration.load_bootstrap()
        provider = Provider(local)
        overview = overview or overview_data.Overview(local)
    source = provider
    hosts = LOOPBACK | {host}

    def check_host() -> Response | None:
        if _host_name(request.headers.get("Host", "")) not in hosts:  # chặn DNS rebinding
            return _json({"error": "wrong Host"}, 403)
        return None

    app.before_request(check_host)

    def guarded(build: Callable[[], dict[str, Any]]) -> Response:
        """Biên HTTP chung: tham số sai thì 400, Redis lỗi hoặc chưa có config thì 503, lỗi khác thì 500, đều JSON gọn. KHÔNG trả nguyên văn ngoại lệ (lỗi Redis có thể chứa địa chỉ); log chỉ ghi tên lớp."""
        try:
            return _json(build())
        except BadParameter as exc:
            return _json({"error": str(exc)}, 400)
        except (KeyError, ValueError) as exc:
            status, message = 400, "bad request"
            failure = exc
        except redis.RedisError as exc:
            status, message, failure = 503, "Redis is not responding", exc
        except RuntimeError as exc:
            status, message, failure = 503, "cannot read the configuration", exc
        except Exception as exc:  # noqa: BLE001 -- Biên HTTP: trả lỗi JSON gọn cho trang.
            status, message, failure = 500, "internal error", exc
        LOGGER.warning("event=chart_request_failed status=%d error=%s", status, type(failure).__name__)
        return _json({"error": message}, status)

    def respond(build: Callable[[chart_data.Context], dict[str, Any]]) -> Response:
        return guarded(lambda: build(source.get()))

    def chosen(ctx: chart_data.Context) -> chart_data.ViewRequest:
        try:
            return chart_data.parse_request(request.args, ctx.plan)
        except (KeyError, ValueError) as exc:
            raise BadParameter(str(exc).strip('"')) from exc

    def page(name: str) -> Response:
        response = Response(_read_page(name), mimetype="text/html")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def index() -> Response:
        return page("chart_page.html")

    @app.get("/audit")
    def audit_page() -> Response:
        return page("audit_page.html")

    @app.get("/stats")
    def stats_page() -> Response:
        return page("stats_page.html")

    def overview_page() -> Response:
        return page("overview_page.html")

    def api_overview() -> Response:
        if overview is None:
            return _json({"error": "the overview is not available"}, 503)
        return guarded(overview.snapshot)

    app.add_url_rule("/overview", "overview_page", overview_page, methods=["GET"])
    app.add_url_rule("/api/overview", "api_overview", api_overview, methods=["GET"])

    @app.get("/vendor/lightweight-charts.js")
    def vendor_js() -> Response:
        return Response(_read_vendor_js(), mimetype="text/javascript")

    @app.get("/favicon.ico")
    def favicon() -> Response:
        return Response(status=204)

    @app.get("/api/catalog")
    def api_catalog() -> Response:
        return respond(chart_data.build_catalog)

    @app.get("/api/view")
    def api_view() -> Response:
        return respond(lambda ctx: chart_data.build_view(ctx, chosen(ctx), request.args.get("token")))

    @app.get("/api/audit")
    def api_audit() -> Response:
        return respond(lambda ctx: audit_data.build_audit(ctx, chosen(ctx), request.args.get("token")))

    @app.get("/api/audit/history")
    def api_audit_history() -> Response:
        return respond(audit_data.build_history)

    @app.get("/api/stats")
    def api_stats() -> Response:
        return respond(stats_data.build_stats)

    @app.get("/health")
    def health() -> Response:
        return jsonify({"status": "ok"})

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DE chart (read-only viewer of Core candles and DE results). Run it when you want to look; stop it with Ctrl+C.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    print(f"de chart: http://{args.host}:{args.port}  (Ctrl+C to stop)")
    create_app(host=args.host).run(host=args.host, port=args.port, debug=False, use_reloader=False, threaded=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
