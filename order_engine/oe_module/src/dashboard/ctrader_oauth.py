"""Cấp quyền cTrader cho acc mới của dashboard: đổi mã OAuth (`code`) lấy token và liệt kê các tài khoản mà token thấy.

Việc duy nhất: (1) POST mã lên endpoint token (cùng dạng yêu cầu mà OE tự dùng khi làm mới token) rồi ghi file token riêng `run/ctrader/state/<tên>.json` = {access_token, refresh_token, expires_at}
— đúng dạng OE đọc; (2) hỏi cTrader "token này thấy những tài khoản nào" (ApplicationAuth + GetAccountListByAccessToken, chỉ đọc) để form tự điền account_id và environment.
Không import engine: chỉ nạp các lớp protobuf SINH SẴN của nhánh ctrader (dữ liệu thuần). Không đọc file config: mục `platform` (client_id, client_secret, oauth_token_url) do nơi gọi đưa vào (`platform=`).
Mã OAuth sống khoảng 1 phút và dùng được một lần, nên đổi mã và liệt kê tài khoản làm trong cùng một lần gọi. Token / mã không bao giờ xuất hiện trong giá trị trả về hay thông báo lỗi.
Không bao giờ ghi đè một file token đã có (đổi chuỗi token của acc đang chạy sẽ làm OE đó mất phiên): muốn cấp lại thì dùng tên file mới.
"""

import json
import os
import re
import socket
import ssl
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

CODE_RE = re.compile(r"[A-Za-z0-9_.~-]{16,300}")
TOKEN_FILE_RE = re.compile(r"\./state/([A-Za-z0-9_.-]+\.json)")
REDIRECT_URI = "http://localhost:8080/callback"
HOST, PORT = "live.ctraderapi.com", 5035  # danh sách tài khoản của một token giống nhau ở máy chủ live và demo
BAD_TOKEN_FILE = "Token file must look like ./state/<name>.json"
_APP_AUTH, _APP_AUTH_RES, _ACCOUNTS_REQ, _ACCOUNTS_RES, _HEARTBEAT = 2100, 2101, 2149, 2150, 51  # ProtoOAPayloadType


def _token_path(root, token_file):
    match = TOKEN_FILE_RE.fullmatch(str(token_file or ""))
    if not match:
        raise ValueError(BAD_TOKEN_FILE)
    return os.path.join(root, "run", "ctrader", "state", match.group(1))


def token_file_error(root, token_file, *, must_exist=False):
    """Lời báo lỗi nếu tên file token sai dạng `./state/<tên>.json`, hoặc (must_exist) file chưa có; None nếu ổn. Dùng để kiểm form trước khi ghi gì."""
    try:
        path = _token_path(root, token_file)
    except ValueError as error:
        return str(error)
    if must_exist and not os.path.exists(path):
        return f"Token file {token_file} does not exist yet — paste an OAuth code to create it first"
    return None


def _post(url):
    request = urllib.request.Request(url, data=b"", method="POST", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:  # cTrader trả lỗi kèm nội dung giải thích: giữ để báo cho người dùng
        return {"errorCode": f"HTTP {error.code}", "description": error.read()[:200].decode("utf-8", "replace")}


def exchange_code(root, code, token_file, *, platform, post=_post, clock=time.time):
    """Đổi mã lấy token và ghi file. Trả {token_file, expires_in_days}. ValueError: đầu vào sai / file đã có. RuntimeError: cTrader từ chối."""
    code = str(code or "").strip()
    if "code=" in code:  # người dùng dán nguyên địa chỉ http://localhost:8080/callback?code=...
        code = urllib.parse.parse_qs(urllib.parse.urlparse(code).query).get("code", [""])[0]
    if not CODE_RE.fullmatch(code):
        raise ValueError("The OAuth code is malformed — copy everything after `code=` from the address bar")
    path = _token_path(root, token_file)
    if os.path.exists(path):
        raise ValueError(f"File token {token_file} already exists — not overwritten (replacing the token of a running account would break that OE session). Use a different file name")
    params = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI,
                                     "client_id": platform["client_id"], "client_secret": platform["client_secret"]})
    body = post(f"{platform['oauth_token_url']}?{params}")
    if body.get("errorCode") or not body.get("accessToken") or not body.get("refreshToken"):
        raise RuntimeError("cTrader rejected the code: " + str(body.get("errorCode") or "no token returned") + " " + str(body.get("description") or "")[:200] + " (the code expires after ~1 minute or was already used — grant again)")
    expires_in = float(body["expiresIn"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump({"access_token": body["accessToken"], "refresh_token": body["refreshToken"], "expires_at": clock() + expires_in}, handle)
    os.replace(path + ".tmp", path)
    return {"token_file": token_file, "expires_in_days": round(expires_in / 86400, 1)}


def _read(sock, size):
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise RuntimeError("cTrader closed the connection")
        data += chunk
    return data


def _probe(client_id, client_secret, access_token):
    """[{ctid, login, live, broker}] — nói chuyện trực tiếp với máy chủ cTrader bằng protobuf sinh sẵn (TLS, khung 4 byte độ dài)."""
    generated = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ctrader", "engine", "proto", "generated")
    if generated not in sys.path:
        sys.path.insert(0, generated)
    import OpenApiCommonMessages_pb2 as common  # noqa: E402
    import OpenApiMessages_pb2 as messages  # noqa: E402

    def send(sock, payload_type, message):
        data = common.ProtoMessage(payloadType=payload_type, payload=message.SerializeToString(), clientMsgId="dash").SerializeToString()
        sock.sendall(struct.pack(">I", len(data)) + data)

    def receive(sock):
        while True:
            wrapper = common.ProtoMessage()
            wrapper.ParseFromString(_read(sock, struct.unpack(">I", _read(sock, 4))[0]))
            if wrapper.payloadType != _HEARTBEAT:
                return wrapper

    try:
        with ssl.create_default_context().wrap_socket(socket.create_connection((HOST, PORT), timeout=20), server_hostname=HOST) as sock:
            sock.settimeout(20)
            send(sock, _APP_AUTH, messages.ProtoOAApplicationAuthReq(clientId=client_id, clientSecret=client_secret))
            if receive(sock).payloadType != _APP_AUTH_RES:
                raise RuntimeError("cTrader rejected the application client_id/client_secret")
            send(sock, _ACCOUNTS_REQ, messages.ProtoOAGetAccountListByAccessTokenReq(accessToken=access_token))
            reply = receive(sock)
            if reply.payloadType != _ACCOUNTS_RES:
                raise RuntimeError("cTrader did not return the account list (wrong or expired token)")
            result = messages.ProtoOAGetAccountListByAccessTokenRes()
            result.ParseFromString(reply.payload)
    except OSError as error:
        raise RuntimeError(f"could not query cTrader: {type(error).__name__}: {error}") from error
    return [{"ctid": a.ctidTraderAccountId, "login": a.traderLogin, "live": bool(a.isLive), "broker": a.brokerTitleShort} for a in result.ctidTraderAccount]


def list_accounts(root, token_file, *, platform, probe=_probe):
    """Các tài khoản mà token trong `token_file` thấy: [{ctid, login, live, broker}]."""
    path = _token_path(root, token_file)
    if not os.path.exists(path):
        raise ValueError(f"Token file does not exist yet: {token_file}")
    with open(path, encoding="utf-8") as handle:
        return probe(platform["client_id"], platform["client_secret"], json.load(handle)["access_token"])


def exchange_and_list(root, code, token_file, *, platform, post=_post, probe=_probe, clock=time.time):
    """Cả hai việc trong một lần gọi (mã chỉ sống ~1 phút). Đổi mã xong mà hỏi danh sách lỗi thì token vẫn đã ghi: trả `warning`, người dùng bấm "List again"."""
    info = exchange_code(root, code, token_file, platform=platform, post=post, clock=clock)
    try:
        info["accounts"] = list_accounts(root, token_file, platform=platform, probe=probe)
    except RuntimeError as error:
        info["accounts"], info["warning"] = [], f"Token saved but the accounts could not be listed: {error}"
    return info
