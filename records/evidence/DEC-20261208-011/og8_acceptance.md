# [D-OG8] acceptance: AGE v1.4 on OG8 (DEC-20261208-011, TASK-20261208-004)

Recorded by MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880 on 2026-12-09. This is clean-up condition C1
(SA A3).

## Owner statement (verbatim; attributed, not authenticated, RISK-011)

> Owner chính thức nghiệm thu [D-OG8]: AGE v1.4 (source_commit 69618a9, manifest 319b964e…4446) trên OG8 đạt mọi
> tiêu chí trước cleanup, kể cả A1 và A2, theo bằng chứng tới commit 5b3b43d.
>
> Ghi chú: catchup WE vượt 1500 ký tự để MA-WE xử lý; lỗi wrapper D-W1, D-W2 đã được ghi nhận.
>
> Cho phép MA chuẩn bị cleanup theo các điều kiện C1–C5.
>
> Yêu cầu cleanup script sử dụng hoàn toàn tiếng Anh, xử lý đúng môi trường D-Bus và tự kiểm tra mọi điều kiện trước
> khi thực hiện.
>
> Owner chỉ muốn chạy một khối lệnh duy nhất sau khi phê duyệt cleanup.
>
> Không mở rộng phạm vi, không thay đổi package v1.4 và tuyệt đối không ảnh hưởng các thành phần trading.

## What was accepted

The installed release is framework 1.4:
- source_commit 69618a9a180bf8ae5baf5bf70e40c826e14c18c4;
- manifest 319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446;
- zip a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888.

`released` is 91363439abaceb969d0bb94e37ee2fdc91c4ee4a. The evidence runs up to commit 5b3b43d:
- `deploy_2026-12-09.txt` (this folder);
- the [D-OG8] status in the Handoff and Log of TASK-20261208-004.

| Criterion | Result | Evidence |
|---|---|---|
| Sessions closed, install with the three values, merge, verify --repo | passed | run_deploy_20261209T022000Z.log |
| A2: `verify` after deploy | passed | run log; MA rerun 2026-12-09 |
| A1: panel designation, one roles.jsonl line with 9 fields | passed | session d8b728d9 |
| A1: CLI designation, one roles.jsonl line with 9 fields | passed | session 411cb212 |
| A1: nested `claude -p "ROLE: SA"` refused, no designation, gate exit 2 | passed | session d64e9272 |
| Resume of an old session, REALITY, governance once | passed | session d8b728d9 |
| Handoff between two sessions; /compact | passed | session 411cb212 |
| WE workspace: WE record and REALITY | passed | dry run with a synthetic session |
| WE catchup | noted | `## Now` 1609 > 1500 characters; MA-WE to trim |
| Tokens measured | done | 28,389 characters in 4 parts (about 8.1k tokens, estimate) |
| Redis 6379/6380 MainPIDs unchanged; we-worker and age-redis not restarted | passed | pre/post_deploy_state.txt |

Known items carried forward:
- Wrapper defects D-W1 and D-W2 (`deploy_2026-12-09.txt`). Approved artifacts are not changed.
- The clean-up of TASK-20261208-004 Plan section 6 is not part of this acceptance. It needs its own approval
  (DEC-20261209-002) and C2–C5.

## Clean-up (completed 2026-12-09)

DEC-20261209-002 (approved at 935d7cd; C4 deferred, RISK-017 open) was run by the Owner:
- run_cleanup.sh a6de1660…3f94, log run_cleanup_20261209T025108Z.log 66735007…41c4: CLEANUP OK.
- MA's independent check is in `cleanup_2026-12-09.txt`:
  - the legacy v1.3 runtime and Redis 6381 are removed;
  - Redis 6379/6380 and we-worker MainPIDs are unchanged;
  - v1.4 verify OK;
  - the audit folder is complete (SHA256SUMS 20 entries OK).

With this, every [D-OG8] criterion of TASK-20261208-004 holds on OG8. [B] (BO20) is a separate decision.
