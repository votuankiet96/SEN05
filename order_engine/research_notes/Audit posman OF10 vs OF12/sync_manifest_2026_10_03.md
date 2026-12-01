# Manifest đồng bộ OF10 (ctrader/) ← OF12 — 2026-10-03

Nguồn: bản code OF12 đang chạy (kéo về từ VM 10.11.12.12, `order_following/src` + `tests`).
Đích: `ctrader/src` + `ctrader/tests` của OF10. Trạng thái khi ghi: **mới xong staging, OF10 live CHƯA đổi**.

## Khác biệt CỐ Ý so với OF12 (mọi thứ khác giống từng byte)

| # | Khác biệt | File | Lý do |
|---|---|---|---|
| 1 | Mặc định 1 leg: mẫu config `legs_ktp: [2.618]`, risk mẫu 0.5 | `src/config.example.yaml` | Người dùng chốt: số lệnh mỗi tín hiệu mặc định = 1 |
| 2 | Bỏ phẳng adapter: `strategies/combo/adapter.py` → `strategies/combo.py`, `strategies/ma_cross/adapter.py` → `strategies/macross.py` | 2 file đó + import ở `main.py`, docstring `og_signal.py`, 4 test | Người dùng chọn tên; nội dung adapter không đổi (chỉ 1 dòng docstring) |
| 3 | `close_all` chuyển từ `engine/orders.py` sang `engine/posman.py` | `orders.py` (−34), `posman.py` (+41 −4), `main.py`, 2 test | OF12 có vòng import orders ⇄ posman; chuyển về posman để luồng 1 chiều: posman → orders (orders không import ai trong engine trừ connection/log) |

Không thêm logic mới. Hành vi `close_all` giữ nguyên (cùng vòng lặp, cùng lọc `label_in_family`, cùng log/Discord).

## Config live (`ctrader/src/config.yaml`) — chỉ đổi tên khoá, giá trị giữ nguyên

8 dòng (4 account): `fallback_ksl: 1.618` → `ksl: 1.618`, `fallback_ktp: 2.618` → `legs_ktp: [2.618]`; viết lại chú thích dòng ksl đầu tiên
(OF không còn đọc ksl/ktp từ tín hiệu OG). Không thêm khoá `strategy`/`ma_cross` → cả 4 account mặc định `combo`, macross.py nằm im.
Công cụ: `migrate_config.py` (dry-run trước, chỉ in dòng đã đổi; từ chối ghi nếu không đúng 4 + 4).

## File trên OF10 live

- Thêm: `src/engine/posman.py`, `src/strategies/og_signal.py`, `src/strategies/combo.py`, `src/strategies/macross.py`, `tests/test_posman.py`, `tests/test_hardening.py`, `tests/test_ma_cross.py`
- Xoá: `src/engine/exposure.py`, `src/strategies/combo/` (cả thư mục)
- Thay: `src/main.py`, `src/configuration.py`, `src/config.example.yaml`, `src/engine/{connection,converter,discord,listener,orders,sizing,state}.py`, `tests/{test_combo_adapter,test_connection,test_engine_smoke}.py`
- Giữ nguyên: `src/engine/log.py`, 4 `.proto` + 4 `_pb2.py`, `of_ctrader.bat`, Scheduled Tasks, tokens, `state/` (SQLite tự migrate thêm cột `group_id`, `leg`), `logs/`

## Kiểm định staging (2026-10-03)

- 222 test pass (staging và bản diễn tập trên cây sao chép live không secret)
- Không vòng import; luồng: main → strategies.combo/macross → og_signal → posman → orders/sizing → converter → connection → log
- 12/12 luật quyết định exposure tương đương bản OF12; StateStore mới mở được bản sao 4 SQLite thật, code cũ vẫn đọc được DB đã migrate (rollback an toàn)
- Diễn tập đổi config trên bản sao không secret: 4 account nạp đúng risk 0.5/0.5/0.5/0.05, ksl 1.618, legs_ktp [2.618], cap 4/4/4/999, strategy combo
- Lưu ý một chiều: lệnh mới mang label `combo_<TF>_L1`; nếu rollback, code cũ không nhận label này là của mình (vị thế mở sau swap phải xử lý tay)

## Bảng hash (SHA-256, 16 ký tự đầu) — OF12 bản đang chạy vs staging OF10

| File (OF10 mới) | OF12 | OF10 staging | Ghi chú |
|---|---|---|---|
| `src\config.example.yaml` | `8a18c1a2f0379c5c` | `d2a8c1dcf54ac0aa` | KHÁC (cố ý) |
| `src\configuration.py` | `5b0e0c30ac500f0b` | `5b0e0c30ac500f0b` | giống hệt |
| `src\engine\connection.py` | `9b81ba644fb5c120` | `9b81ba644fb5c120` | giống hệt |
| `src\engine\converter.py` | `526fde5f997d364f` | `526fde5f997d364f` | giống hệt |
| `src\engine\discord.py` | `0ce273d0a145f29d` | `0ce273d0a145f29d` | giống hệt |
| `src\engine\listener.py` | `e5ef04ae6f19195f` | `e5ef04ae6f19195f` | giống hệt |
| `src\engine\log.py` | `5c533bb7795ca78f` | `5c533bb7795ca78f` | giống hệt |
| `src\engine\orders.py` | `991eacf2238ff49a` | `25094a8de3fcadcd` | KHÁC (cố ý) |
| `src\engine\posman.py` | `3e698fd1065ba421` | `ca40e2a821d675a4` | KHÁC (cố ý) |
| `src\engine\proto\OpenApiCommonMessages.proto` | `9816cd24b340dcc4` | `9816cd24b340dcc4` | giống hệt |
| `src\engine\proto\OpenApiCommonModelMessages.proto` | `b95d7df670a7e890` | `b95d7df670a7e890` | giống hệt |
| `src\engine\proto\OpenApiMessages.proto` | `a84df9b528e69a49` | `a84df9b528e69a49` | giống hệt |
| `src\engine\proto\OpenApiModelMessages.proto` | `56338dcac45a1492` | `56338dcac45a1492` | giống hệt |
| `src\engine\proto\generated\OpenApiCommonMessages_pb2.py` | `040d586cf7e4e159` | `040d586cf7e4e159` | giống hệt |
| `src\engine\proto\generated\OpenApiCommonModelMessages_pb2.py` | `ee48fc6afa5b6d1c` | `ee48fc6afa5b6d1c` | giống hệt |
| `src\engine\proto\generated\OpenApiMessages_pb2.py` | `d822c928bbdd63f2` | `d822c928bbdd63f2` | giống hệt |
| `src\engine\proto\generated\OpenApiModelMessages_pb2.py` | `fb16620aa98886a5` | `fb16620aa98886a5` | giống hệt |
| `src\engine\sizing.py` | `82efde5e4e139302` | `82efde5e4e139302` | giống hệt |
| `src\engine\state.py` | `9ae5f815c3fcd14c` | `9ae5f815c3fcd14c` | giống hệt |
| `src\main.py` | `897d871e61d2e2eb` | `ed173a68f96de62b` | KHÁC (cố ý) |
| `src\strategies\combo.py` | `f8015b65584581d8` | `e1192ddf4615b825` | KHÁC (cố ý) — chuyển từ src\strategies\combo\adapter.py |
| `src\strategies\macross.py` | `598f40fbdaaab9f7` | `598f40fbdaaab9f7` | giống hệt — chuyển từ src\strategies\ma_cross\adapter.py |
| `src\strategies\og_signal.py` | `ef93aa7589201713` | `17ca4748d86874d9` | KHÁC (cố ý) |
| `tests\test_combo_adapter.py` | `ba0ae30ad44ff014` | `85a9b5591d5e87de` | KHÁC (cố ý) |
| `tests\test_connection.py` | `2192b7af6360bb22` | `2192b7af6360bb22` | giống hệt |
| `tests\test_engine_smoke.py` | `f5ca3213e77e0361` | `0769df9b5de72c41` | KHÁC (cố ý) |
| `tests\test_hardening.py` | `5dc448f627592c98` | `71de06e5e932f61f` | KHÁC (cố ý) |
| `tests\test_ma_cross.py` | `7988141f8cd7a038` | `324d9c6f1d410456` | KHÁC (cố ý) |
| `tests\test_posman.py` | `0d710f9fb28a77c2` | `73eff337dd8a0ef5` | KHÁC (cố ý) |
