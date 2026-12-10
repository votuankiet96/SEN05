"""Test VÉT CẠN luật reality epoch + cửa sổ chờ của decision_engine.py bằng một MÔ HÌNH LUẬT độc lập: viết bằng số nguyên, không dùng pandas và không dùng chung mã với decision_engine.

Mô hình chỉ nói lại luật chủ hệ đã chốt (23/11/2026, sửa 29/11/2026: cửa sổ chờ là TỐI ĐA, epoch xác định trước): nến trigger đóng lúc Ce chỉ nhìn nến của một yếu tố trend ĐÃ ĐÓNG không muộn hơn Ce, lấy nến gần nhất; nến chỉ được quyết khi đã hết cửa sổ chờ HOẶC khi MỌI yếu tố đã PRESENT (nến đóng đúng Ce đã về: quyết sớm); lúc quyết, yếu tố
nào ở điểm epoch (chưa có nến đóng đúng Ce mà nến trend mới nhất đã về cách Ce ĐÚNG MỘT độ dài khung, hoặc chưa có nến trend nào) mà nến chưa về thì BỎ tín hiệu thô; mọi yếu tố cùng chiều thì phát, lệch thì dời tối đa N
nến; có tín hiệu NGƯỢC chiều đứng sau thì tín hiệu đang xét bị hủy; tín hiệu thô đã bị bỏ thì không phát (nhưng vẫn hủy được tín hiệu ngược chiều đứng trước nó). Giờ tính bằng phút kể từ một mốc 0: nến trigger số k đóng lúc
k + 1; nến trend đã về là một tập giờ đóng BẤT KỲ (không giả định lưới đều), mỗi nến có một chiều.

  1. ``reference_state`` + ``merge_closed_reference`` trên MỌI tập nến trend đã về (tới 3 nến) của miền nhỏ, mọi độ dài khung và mọi giờ đóng nến trigger: trạng thái đúng mô hình, nến được chọn luôn là nến đóng gần nhất không
     muộn hơn Ce (an toàn vô điều kiện: không bao giờ nhìn nến trend đóng sau Ce).
  2. ``evaluate`` và ``decide`` so với mô hình trên mọi (số nến dời, vị trí tín hiệu thô, tín hiệu ngược chiều, trạng thái nến trend) của một miền thu nhỏ, mỗi lần gọi gồm NHIỀU tín hiệu thô (xen kẽ, cùng chiều liên tiếp) nên
     một lần gọi kiểm nhiều tín hiệu; mọi tập nến đã hết cửa sổ; cộng thêm một mẫu ngẫu nhiên có hạt giống cố định với hai yếu tố trend khung khác nhau.
  3. Quyết SỚM (mọi yếu tố PRESENT) cho đúng kết quả như quyết sau khi hết cửa sổ: tập tín hiệu phát sớm luôn nằm trong tập phát sau cửa sổ và không bao giờ bỏ tín hiệu nào.

Hai chỗ bộ test khác từng bỏ sót và test này bắt: dời THỪA một nến, và BỎ luật hủy khi có tín hiệu ngược chiều.
"""

from __future__ import annotations

import itertools
import random

import pandas as pd

from de.src.decision_engine import (
    DUE,
    NONE,
    PRESENT,
    TrendRef,
    decide,
    evaluate,
    merge_closed_reference,
    reference_state,
    register,
)

ORIGIN = pd.Timestamp("2026-01-05 00:00")
MINUTE = pd.Timedelta(minutes=1)


def at(minutes: int) -> pd.Timestamp:
    return ORIGIN + minutes * MINUTE


def _closes(minutes: list[int], length: int) -> pd.DataFrame:
    """Nến trend đầy đủ (không bị cắt): đóng lúc ``m`` thì mở ``length`` phút trước."""
    return pd.DataFrame(
        {"bartime": pd.Series([at(m - length) for m in minutes], dtype="datetime64[us]"), "close_time": pd.Series([at(m) for m in minutes], dtype="datetime64[us]")}
    )


# =============================================================================
# 1. reference_state + merge_closed_reference trên mọi tập nến trend đã về và mọi giờ đóng nến trigger.
# =============================================================================


def model_state(arrived: dict[int, int], ce: int, length: int) -> str:
    """Trạng thái nến trend theo luật chủ hệ, bằng số nguyên. ``arrived``: {giờ đóng: chiều} của các nến trend ĐÃ VỀ."""
    if not arrived:
        return DUE  # chưa có nến trend nào để dùng
    if ce in arrived:
        return PRESENT
    newest = max(arrived)
    return DUE if newest < ce and ce - newest == length else NONE


def test_reference_state_va_merge_dung_voi_moi_tap_nen_trend_da_ve_moi_do_dai_khung_va_moi_gio_dong() -> None:
    domain = range(9)
    subsets = [combo for size in range(4) for combo in itertools.combinations(domain, size)]
    seen = {PRESENT: 0, DUE: 0, NONE: 0}
    for length in (2, 3):
        for ce in range(1, 9):
            for number, combo in enumerate(subsets):
                reference = _closes(list(combo), length)
                state = reference_state(reference, at(ce), length * MINUTE)
                assert state == model_state({close: 1 for close in combo}, ce, length), (length, ce, combo)
                seen[state] += 1
                if number % 4:
                    continue  # ghép nến kiểm trên một phần tư số tập (chậm hơn nhiều so với hỏi trạng thái)
                entry = pd.DataFrame({"bartime": pd.Series([at(ce - 1)], dtype="datetime64[us]"), "close_time": pd.Series([at(ce)], dtype="datetime64[us]")})
                chosen = merge_closed_reference(entry, reference.assign(value=1.0), ["value"], ref_close_name="used")["used"].iloc[0]
                expected = max((close for close in combo if close <= ce), default=None)
                assert (pd.isna(chosen) and expected is None) or chosen == at(expected), (length, ce, combo)  # nến gần nhất không muộn hơn Ce; không bao giờ nhìn nến đóng sau Ce
    assert all(count > 100 for count in seen.values())  # miền không rỗng: đủ ca của cả ba trạng thái


def model_state_with_cuts(arrived: list[tuple[int, int]], ce: int, length: int) -> str:
    """Như ``model_state`` nhưng nến trend có thể BỊ CẮT: ``arrived`` là (giờ mở, giờ đóng THẬT) với giờ đóng thật <= giờ mở + length. PRESENT khi có nến đóng THẬT đúng ce; DUE/NONE tính theo LƯỚI (giờ mở + length)."""
    if not arrived:
        return DUE
    if any(close == ce for _, close in arrived):
        return PRESENT
    newest = max(opened for opened, _ in arrived) + length
    return DUE if newest < ce and ce - newest == length else NONE


def test_reference_state_va_merge_voi_nen_trend_bi_cat_ngan_dung_gio_dong_that_cho_nen_dang_dung_va_luoi_cho_den_han() -> None:
    """Mọi tập nến trend (tới 3 nến, mở ở 0..5, mỗi nến có thể bị cắt ngắn tới 1 phút): trạng thái đúng mô hình; nến được chọn là nến có giờ đóng THẬT gần nhất không muộn hơn Ce, kèm giờ MỞ thật của nó."""
    seen = {PRESENT: 0, DUE: 0, NONE: 0}
    cut = number = 0
    for length in (2, 3):
        for combo_opens in [c for size in range(4) for c in itertools.combinations(range(6), size)]:
            for closes in itertools.product(*[range(o + 1, o + length + 1) for o in combo_opens]):
                if len(set(closes)) != len(closes):
                    continue  # hai nến cùng giờ đóng thật: không có nến "đóng gần nhất" duy nhất (Core không ghi vậy)
                pairs = list(zip(combo_opens, closes, strict=True))
                number += 1
                cut += sum(1 for opened, close in pairs if close < opened + length)
                reference = pd.DataFrame(
                    {
                        "bartime": pd.Series([at(o) for o, _ in pairs], dtype="datetime64[us]"), "close_time": pd.Series([at(c) for _, c in pairs], dtype="datetime64[us]"),
                        "value": 1.0,
                    }
                )
                for ce in range(1, 10):
                    state = reference_state(reference, at(ce), length * MINUTE)
                    assert state == model_state_with_cuts(pairs, ce, length), (length, ce, pairs)
                    seen[state] += 1
                    if number % 4:
                        continue  # ghép nến kiểm trên một phần tư số tập (chậm hơn nhiều so với hỏi trạng thái)
                    entry = pd.DataFrame({"bartime": pd.Series([at(ce - 1)], dtype="datetime64[us]"), "close_time": pd.Series([at(ce)], dtype="datetime64[us]")})
                    merged = merge_closed_reference(entry, reference, ["value"], ref_close_name="used", ref_open_name="used_open")
                    candidates = [(close, opened) for opened, close in pairs if close <= ce]
                    if candidates:
                        close, opened = max(candidates)
                        assert merged["used"].iloc[0] == at(close) and merged["used_open"].iloc[0] == at(opened), (length, ce, pairs)
                    else:
                        assert pd.isna(merged["used"].iloc[0]) and pd.isna(merged["used_open"].iloc[0]), (length, ce, pairs)
    assert all(count > 100 for count in seen.values()) and cut > 1000  # đủ ca của cả ba trạng thái và đủ nến bị cắt


# =============================================================================
# 2. evaluate / decide so với mô hình luật.
# =============================================================================


def model(
    n: int,
    signals: list[tuple[int, int]],
    shift: int,
    factors: list[tuple[int, dict[int, int]]],
    skipped: frozenset[int] = frozenset(),
    settled: frozenset[int] | None = None,
    decided: list[int] | None = None,
) -> tuple[list[tuple[int, int]], list[int], list[tuple[int, int]]]:
    """(các (vị trí nến phát, chiều), các vị trí NẾN đang chờ hết cửa sổ, các (vị trí tín hiệu thô, vị trí nến) bị bỏ) theo luật chủ hệ, tính bằng số nguyên. ``signals``: (vị trí nến tín hiệu thô, chiều) tăng dần;
    ``factors``: (độ dài khung phút, {giờ đóng: chiều} của nến trend đã về); ``skipped``: vị trí các tín hiệu thô đã bị bỏ; ``settled``: vị trí các nến đã hết cửa sổ chờ (None = mọi nến); nến chưa hết cửa sổ mà mọi yếu tố đã PRESENT vẫn được quyết. Nến k đóng lúc k + 1."""
    ready = frozenset(range(n)) if settled is None else settled
    last, fires, waiting, dropped = n - 1, [], [], []
    for index, (start, direction) in enumerate(signals):
        if start in skipped:
            continue  # bỏ hẳn: không phát, không dời, không chờ (nhưng nó vẫn nằm trong ``signals`` nên vẫn hủy được tín hiệu ngược chiều đứng trước nó)
        stop = next((later for later, other in signals[index + 1 :] if other != direction), n)
        for bar in range(start, min(start + shift, last, stop - 1) + 1):
            ce = bar + 1
            if bar not in ready and any(model_state(arrived, ce, length) != PRESENT for length, arrived in factors):
                if bar not in waiting:
                    waiting.append(bar)  # chưa hết cửa sổ chờ và còn yếu tố chưa PRESENT (DUE chưa về, hoặc NONE có thể còn nến về): chưa quyết
                break
            if decided is not None:
                decided.append(bar)  # nến này được quyết (hết cửa sổ chờ, hoặc mọi yếu tố đã PRESENT nên quyết sớm): engine phải ghi claim cho nó
            if any(model_state(arrived, ce, length) == DUE for length, arrived in factors):
                dropped.append((start, bar))  # điểm epoch của một yếu tố mà nến đóng đúng giờ đó chưa về: bỏ tín hiệu
                break
            values = [arrived[max(close for close in arrived if close <= ce)] if any(close <= ce for close in arrived) else None for _, arrived in factors]
            if all(value == direction for value in values):
                fires.append((bar, direction))
                break
    return sorted(fires), sorted(waiting), sorted(dropped)


def run(
    n: int,
    signals: list[tuple[int, int]],
    shift: int,
    factors: list[tuple[int, dict[int, int]]],
    skipped: frozenset[int] = frozenset(),
    settled: frozenset[int] | None = None,
    *,
    wrapper: bool = False,
    claims: list | None = None,
) -> tuple[list[tuple[int, int]], list[int] | None, list[tuple[int, int]] | None]:
    """Cùng đầu vào cho ``evaluate`` thật (hoặc ``decide`` nếu ``wrapper``, khi đó phần chờ và bỏ là None); trả (các (vị trí nến phát, chiều), các vị trí nến đang chờ, các (vị trí tín hiệu thô, vị trí nến) bị bỏ) đã sắp."""
    bars = pd.DataFrame(
        {
            "bartime": pd.Series([at(k) for k in range(n)], dtype="datetime64[us]"), "open": 100.0, "high": [101.0 + k % 3 for k in range(n)], "low": 99.0,
            "close": [100.0 + k % 2 for k in range(n)], "volume": 1.0,
        }
    )
    rows = pd.DataFrame(
        {
            "bartime": pd.Series([at(start) for start, _ in signals], dtype="datetime64[us]"), "close_time": pd.Series([at(start + 1) for start, _ in signals], dtype="datetime64[us]"),
            "signal": [float(direction) for _, direction in signals], "reason": "r",
        }
    )
    trends, refs = {}, []
    for number, (length, arrived) in enumerate(factors):
        name = f"f{number}"
        trends[name] = (
            pd.DataFrame(
                {
                    "bartime": pd.Series([at(close - length) for close in sorted(arrived)], dtype="datetime64[us]"), "close_time": pd.Series([at(close) for close in sorted(arrived)], dtype="datetime64[us]"),
                    "trend_bias": [float(arrived[close]) for close in sorted(arrived)],
                }
            )
            if arrived
            else None
        )
        refs.append(TrendRef(name, f"X{length}", length * MINUTE))
    registration = register("S", ["SYM"], "M1", MINUTE, refs)[0]
    kwargs = {"max_shift_bars": shift, "lookback_bars": n, "atr_period": 1, "stop_entry": False}

    def position(stamp: pd.Timestamp) -> int:
        return int((pd.Timestamp(stamp) - ORIGIN) / MINUTE)

    if wrapper:
        return sorted((position(row["bartime"]), int(row["signal"])) for row in decide(rows, bars, trends, registration, **kwargs)), None, None
    ready = frozenset(range(n)) if settled is None else settled
    result = evaluate(rows, bars, trends, registration, skipped=frozenset(at(start) for start in skipped), settled=frozenset(at(bar) for bar in ready), **kwargs)
    if claims is not None:
        claims.extend(result.claims)
    return (
        sorted((position(row["bartime"]), int(row["signal"])) for row in result.fires),
        sorted(position(stamp) for stamp in result.waiting),
        sorted((position(stamp), position(candle)) for stamp, candle in result.dropped),
    )


def states(n: int):
    """MỌI tập nến trend đã về của miền: mỗi giờ đóng 0..n là chưa về, về chiều -1 hoặc về chiều +1 (3^(n+1) tập, không giả định lưới đều: gồm cả tập thưa kiểu sang tuần mới, nghỉ phiên và tập rỗng)."""
    for combo in itertools.product((None, -1, 1), repeat=n + 1):
        yield {close: bias for close, bias in enumerate(combo) if bias is not None}


def test_evaluate_giong_mo_hinh_luat_tren_mien_thu_nho_nhieu_tin_hieu_moi_lan_goi() -> None:
    n, length = 3, 2
    patterns = [  # mỗi mẫu: các tín hiệu thô (vị trí, chiều); BUY xếp trước một SELL ở vị trí ``opp`` (hoặc không có SELL) nên mỗi lần gọi kiểm nhiều cặp (vị trí tín hiệu, vị trí tín hiệu ngược)
        [(start, 1) for start in range(3)],
        [(0, 1), (1, 1), (2, -1)],
        [(0, 1), (1, -1), (2, 1)],  # xen kẽ liên tiếp
    ]
    checked = fired = dropped = 0
    for pattern in patterns:
        for shift in (0, 2):
            for state in states(n):
                factors = [(length, state)]
                want = model(n, pattern, shift, factors)
                assert run(n, pattern, shift, factors) == want, (pattern, shift, state)
                if checked % 40 == 0:
                    assert run(n, pattern, shift, factors, wrapper=True)[0] == want[0]  # ``decide`` là ``evaluate`` khi mọi nến đã hết cửa sổ và không bỏ tín hiệu thô nào, chỉ trả phần phát
                checked += 1
                fired += len(want[0])
                dropped += len(want[2])
    assert checked == len(patterns) * 2 * 3**4 and fired > 100 and dropped > 50  # miền không rỗng: đủ tín hiệu được phát và đủ tín hiệu bị bỏ để phép so sánh có nghĩa


def test_evaluate_nen_chua_het_cua_so_thi_chi_cho_khi_con_yeu_to_chua_present_o_moi_tap_nen_da_het_cua_so() -> None:
    n, length = 3, 2
    pattern = [(0, 1), (1, 1), (2, -1)]
    every_settled = [frozenset(subset) for size in range(n + 1) for subset in itertools.combinations(range(n), size)]
    waited = early = 0
    for state in list(states(n))[::4]:
        for settled in every_settled:
            for shift in (1, 2):
                factors = [(length, state)]
                decided: list[int] = []
                want = model(n, pattern, shift, factors, settled=settled, decided=decided)
                assert run(n, pattern, shift, factors, settled=settled) == want, (shift, state, sorted(settled))
                waited += len(want[1])
                early += sum(1 for bar in decided if bar not in settled)  # nến chưa hết cửa sổ mà vẫn được quyết vì yếu tố đã PRESENT
    assert waited > 100 and early > 50  # đủ ca có nến đang chờ và đủ ca quyết sớm


def test_quyet_som_cho_cung_ket_qua_nhu_quyet_sau_khi_het_cua_so_va_khong_bao_gio_bo_tin_hieu() -> None:
    n, length = 3, 2
    patterns = [[(start, 1) for start in range(3)], [(0, 1), (1, 1), (2, -1)], [(0, 1), (1, -1), (2, 1)]]
    early_fires = 0
    for pattern in patterns:
        for shift in (0, 2):
            for state in states(n):
                factors = [(length, state)]
                early = run(n, pattern, shift, factors, settled=frozenset())  # chưa nến nào hết cửa sổ: chỉ nến mà mọi yếu tố đã PRESENT được quyết
                after = run(n, pattern, shift, factors)  # mọi nến đã hết cửa sổ
                assert set(early[0]) <= set(after[0]), (pattern, shift, state)  # tín hiệu phát sớm luôn là tín hiệu sẽ phát sau cửa sổ (PRESENT là kết luận cuối: nến đóng đúng Ce không thể bị nến nào khác thay)
                assert early[2] == [], (pattern, shift, state)  # bỏ tín hiệu cần DUE (nến chưa về), mà DUE không phải PRESENT: không bao giờ bỏ sớm
                early_fires += len(early[0])
    assert early_fires > 50  # đủ tín hiệu được phát sớm để phép so sánh có nghĩa


def test_evaluate_tin_hieu_tho_da_bi_bo_khong_phat_khong_doi_khong_cho_nhung_van_huy_tin_hieu_nguoc_chieu_dung_truoc_no() -> None:
    n, length = 5, 2
    patterns = [[(0, 1), (2, -1), (3, 1)], [(1, 1), (2, 1), (4, -1)]]
    every_state = list(states(n))
    for pattern in patterns:
        for skipped in (frozenset(subset) for size in (1, 2) for subset in itertools.combinations([start for start, _ in pattern], size)):
            for shift in (1, 3):
                for state in every_state[::71]:
                    factors = [(length, state)]
                    assert run(n, pattern, shift, factors, skipped) == model(n, pattern, shift, factors, skipped), (pattern, skipped, shift, state)


def test_evaluate_hai_yeu_to_khung_khac_nhau_mau_ngau_nhien_co_hat_giong_so_voi_mo_hinh_luat() -> None:
    n, rng = 7, random.Random(2311)
    for _ in range(160):
        count = rng.randrange(1, 5)
        starts = sorted(rng.sample(range(n - 1), count))
        pattern = [(start, rng.choice((-1, 1))) for start in starts]
        skipped = frozenset(start for start, _ in pattern if rng.random() < 0.2)
        settled = frozenset(bar for bar in range(n) if rng.random() < 0.8)
        factors = [(length, {close: rng.choice((-1, 1)) for close in range(n + 1) if rng.random() < 0.5}) for length in (2, 4)]
        shift = rng.randrange(0, 4)
        assert run(n, pattern, shift, factors, skipped, settled) == model(n, pattern, shift, factors, skipped, settled), (pattern, skipped, shift, sorted(settled), factors)


# =============================================================================
# 3. ``claims`` (kết luận của engine về từng yếu tố ở mỗi nến đã quyết, dùng để đối chiếu với Core) so với cùng mô hình luật.
# =============================================================================


def check_claims(n: int, pattern, shift: int, factors, skipped: frozenset[int] = frozenset(), settled: frozenset[int] | None = None) -> int:
    """Chạy ``evaluate`` thật và mô hình trên cùng đầu vào; ``claims`` phải có đúng MỘT claim cho mỗi (nến đã quyết, yếu tố) với trạng thái, giờ đóng, nến trend đã dùng đúng mô hình. Trả số claim đã kiểm."""
    got: list = []
    run(n, pattern, shift, factors, skipped, settled, claims=got)
    decided: list[int] = []
    model(n, pattern, shift, factors, skipped, settled, decided=decided)
    wanted = sorted({at(bar) for bar in decided})
    assert sorted({claim.bartime for claim in got}) == wanted and len(got) == len(wanted) * len(factors), (pattern, shift, factors, skipped, settled)  # mỗi nến đã quyết một claim cho từng yếu tố, nến chưa quyết thì không
    for claim in got:
        ce = int((claim.bartime - ORIGIN) / MINUTE) + 1
        length, arrived = factors[int(claim.trend.removeprefix("f"))]
        assert claim.close_time == at(ce) and claim.state == model_state(arrived, ce, length), (claim, factors)
        usable = [close for close in arrived if close <= ce]
        if usable:
            assert claim.used_close == at(max(usable)) and claim.used_open == at(max(usable) - length), (claim, factors)  # đúng nến đóng gần nhất không muộn hơn Ce
            later = [close for close in arrived if close > max(usable)]
            assert claim.next_open == (at(min(later) - length) if later else None), (claim, factors)  # nến kế tiếp đã về: nến sớm nhất đóng sau nến đã dùng
        else:
            assert claim.used_close is None and claim.used_open is None and claim.next_open is None, (claim, factors)
    return len(got)


def test_claims_dung_mo_hinh_luat_o_moi_nen_da_quyet_va_moi_trang_thai_nen_trend() -> None:
    n, length = 3, 2
    patterns = [[(start, 1) for start in range(3)], [(0, 1), (1, 1), (2, -1)], [(0, 1), (1, -1), (2, 1)]]
    total = 0
    for pattern in patterns:
        for shift in (0, 2):
            for state in states(n):
                total += check_claims(n, pattern, shift, [(length, state)])
    every_settled = [frozenset(subset) for size in range(n + 1) for subset in itertools.combinations(range(n), size)]
    for state in list(states(n))[::4]:
        for settled in every_settled:
            total += check_claims(n, [(0, 1), (1, 1), (2, -1)], 2, [(length, state)], settled=settled)
    assert total > 1500  # miền không rỗng: đủ claim ở cả ba trạng thái và cả lúc nến chưa hết cửa sổ


def test_claims_hai_yeu_to_khung_khac_nhau_va_tin_hieu_tho_bi_bo_mau_ngau_nhien_co_hat_giong_so_voi_mo_hinh_luat() -> None:
    n, rng, total = 7, random.Random(2611), 0
    for _ in range(160):
        pattern = [(start, rng.choice((-1, 1))) for start in sorted(rng.sample(range(n - 1), rng.randrange(1, 5)))]
        skipped = frozenset(start for start, _ in pattern if rng.random() < 0.2)
        settled = frozenset(bar for bar in range(n) if rng.random() < 0.8)
        factors = [(length, {close: rng.choice((-1, 1)) for close in range(n + 1) if rng.random() < 0.5}) for length in (2, 4)]
        total += check_claims(n, pattern, rng.randrange(0, 4), factors, skipped, settled)
    assert total > 200
