# 07 — Nguồn tham khảo (truy cập 2026-10-12)

## Website
- https://mtapi.one/ — trang chủ → `nguon/website/trang_chu_mtapi.one.txt`
- https://mtapi.one/docs → `nguon/website/docs_mtapi.one.txt`
- https://mtapi.one/pricing → `nguon/website/pricing_mtapi.one.txt`
- https://mtapi.one/dashboard — cần đăng nhập (307 → /login); tab Overview / API keys / Downloads / Billing (ảnh chụp của người dùng)
- Dịch vụ license: https://auth5.mtapi.one (MT5), https://auth4.mtapi.one (MT4) — Cloudflare, `/` trả 404
- LinkedIn: https://www.linkedin.com/company/mtapi , https://www.linkedin.com/in/dong-nguyen-van

## PyPI
- https://pypi.org/project/pmt5api/ (1.0.0, author "Sen Trading", Proprietary, requires `pythonnet>=3.0.3`, Python ≥3.9)
- https://pypi.org/project/pmt4api/ (1.0.0, như trên)

| File | Byte | SHA256 |
|---|---|---|
| pmt5api-1.0.0-py3-none-any.whl | 195 328 | ad4cfbe6396867bf06e5e368aaabe2d746fad575e90954fc47e42a2fb9d9f44f |
| pmt5api-1.0.0-py3-none-manylinux_2_28_x86_64.whl | 33 699 032 | 1988ad9b6d0c6b75a31473b46bcb9479cfe71d7e7e699c5cf7607700e1d05d0a |
| pmt5api-1.0.0.tar.gz | 61 049 | 804d8747822fdd77ce853bf630d3a4e1bdace8c2f15f59cd15abc46928350d41 |
| pmt4api-1.0.0-py3-none-any.whl | 135 220 | 5161f2087807771cf175752d20521ed8a292d15ab22b7203285ad7903a349bfd |
| pmt4api-1.0.0-py3-none-manylinux_2_28_x86_64.whl | 33 638 926 | 95f1a72bb0bd1b215117340b1c23d24c5a45399e32cacc7e84dcc8e3d9712314 |
| pmt4api-1.0.0.tar.gz | 63 907 | 176a33f43cab0b4ed049840da4fffb031e18dbcc1953f4071fb24964af1b4ed8 |
| wmt5api.dll (trong cả hai wheel MT5, giống hệt nhau) | 249 344 | 96dda8645839394e098d6d52f3b1adbc3ea91ea1fbfb604a3b42d55b3caae5ea |
| wmt4api.dll (trong wheel MT4) | 89 088 | da055ae4865abab84f74d2b4e90cd12283371bf7ae6b4e4d53f74ff305a8c8ee |

Tải lại: `pip download pmt5api==1.0.0 --no-deps -d <thư mục trống>`; giải nén wheel bằng unzip (wheel = zip). DLL và .NET runtime **không** được chép vào research_notes (nhị phân, giấy phép cấm phân phối lại).

## Bản sao trong `nguon/` (nguyên văn)
- `pmt5api/`: README.md, CHANGELOG.md, LICENSE.txt, pyproject.toml; `docs/API.md`, `docs/FROM-CSHARP.md`; `core_docs/` (CHANGELOG_wmt5api.md, LICENSING.md, SECURITY.md, ERRORS.md, THIRD-PARTY-NOTICES.txt); `examples/*.py`; `src/*.py` (mã wrapper Python).
- `pmt4api/`: cùng bố cục (CHANGELOG_wmt4api.md).

## Chưa lấy được (cần đăng nhập dashboard)
`wmt5api.xml`/`wmt4api.xml` (IntelliSense đầy đủ), `Sample.cs`, `sizing.cs`, `connect.cs`, `pnl.cs`, `MIGRATION.md`, README của gói .NET. Changelog có nhắc tới chúng.

## Nghiên cứu liên quan trong repo
- `research_notes/MT5 Open API/00…12` — gói `MetaTrader5` chính thức, kế hoạch E0–E10.
- `research_notes/MT4 Automation/` — MT4.
- Mã `metatrader/` (OF-MT5, viết cho gói chính thức, chưa chạy thật).
