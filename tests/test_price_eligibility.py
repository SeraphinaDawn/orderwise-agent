"""金额与可下单资格筛选测试。

覆盖 MUSE_TASK.md 阶段 B 的核心回归：未达起送条件曾被记为 0 元，
从而在最低价筛选中胜出。这里验证：
- 未达起送的报价 total_fee=None、checkout_ready=False，永不入选；
- 真实可结算的 0 元报价保留且可入选；
- 缺货 / 不可配送 / 金额未知不入选；
- 页面给出合计时以合计为准，包装费/配送费不被重复加到总额上。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from phone_agent.utils.price_extractor import (
    extract_price_from_message,
    is_checkout_ready_quote,
    select_best_quote,
)


def _quote(app, total, ready=True, reason=None):
    return {
        "app": app,
        "total_fee": total,
        "checkout_ready": ready,
        "ineligibility_reason": reason,
    }


# ---------- 提取层：未达起送不再记 0 元 ----------

def test_minimum_order_not_met_is_not_zero_yuan():
    info = extract_price_from_message(
        "商家：测试店，优惠后价格¥10，打包费¥1，配送费¥3，合计¥14，差5元起送"
    )
    assert info is not None
    assert info["total_fee"] is None
    assert info["checkout_ready"] is False
    assert info["ineligibility_reason"] == "minimum_order_not_met"
    # 单价等已识别信息仍保留，供凑单提示使用
    assert info["price"] == 10.0


def test_minimum_order_zero_never_wins_best_price():
    cheap_but_blocked = extract_price_from_message(
        "商家：甲店，优惠后价格¥8，打包费¥0，配送费¥0，合计¥8，差12元起送"
    )
    normal = _quote("乙店", 15.0)
    best = select_best_quote([dict(cheap_but_blocked, app="甲店"), normal])
    assert best is not None
    assert best["app"] == "乙店"
    assert best["total_fee"] == 15.0


# ---------- 有效零元保留 ----------

def test_genuine_zero_yuan_quote_is_eligible_and_wins():
    info = extract_price_from_message(
        "商家：免费店，优惠后价格¥0，打包费¥0，配送费¥0，合计¥0"
    )
    assert info is not None
    assert info["total_fee"] == 0.0
    assert info["checkout_ready"] is True
    best = select_best_quote([dict(info, app="免费店"), _quote("乙店", 9.9)])
    assert best["app"] == "免费店"
    assert best["total_fee"] == 0.0


# ---------- 缺货 / 不可配送 / 金额未知 ----------

def test_out_of_stock_is_ineligible():
    info = extract_price_from_message(
        "商家：缺货店，优惠后价格¥12，打包费¥1，配送费¥3，合计¥16，该商品已售罄缺货"
    )
    assert info["checkout_ready"] is False
    assert info["ineligibility_reason"] == "out_of_stock"
    assert info["total_fee"] is None
    assert select_best_quote([dict(info, app="缺货店")]) is None


def test_not_deliverable_is_ineligible():
    info = extract_price_from_message(
        "商家：远店，优惠后价格¥12，打包费¥1，配送费¥3，合计¥16，超出配送范围不可配送"
    )
    assert info["checkout_ready"] is False
    assert info["ineligibility_reason"] == "not_deliverable"
    assert select_best_quote([dict(info, app="远店"), _quote("近店", 20.0)])["app"] == "近店"


def test_unknown_total_is_ineligible():
    # 只有单价、没有结算总额 -> 金额未确认，不可入选
    info = extract_price_from_message("商家：丙店，商品单价¥18，打包费¥1，配送费¥3")
    assert info is not None
    assert info["total_fee"] is None
    assert info["checkout_ready"] is False
    assert info["ineligibility_reason"] == "total_unknown"
    assert is_checkout_ready_quote(info) is False


def test_legacy_quote_without_ready_flag_is_not_selected():
    legacy = {"app": "旧数据", "total_fee": 1.0}  # 没有 checkout_ready 标记
    assert is_checkout_ready_quote(legacy) is False
    assert select_best_quote([legacy]) is None


# ---------- 费用不重复计算 ----------

def test_page_total_is_authoritative_not_recomputed():
    # 页面合计 20 = 单价 15 + 包装 1 + 配送 4（页面已含优惠口径）。
    # 提取器只取页面总额，不得再把包装/配送重复加到总额上。
    info = extract_price_from_message(
        "商家：丁店，优惠后价格¥15，打包费¥1，配送费¥4，合计¥20"
    )
    assert info["price"] == 15.0
    assert info["pack_fee"] == 1.0
    assert info["delivery_fee"] == 4.0
    assert info["total_fee"] == 20.0
    assert info["total_fee"] == info["price"] + info["pack_fee"] + info["delivery_fee"]


def test_select_best_picks_lowest_among_eligible_only():
    quotes = [
        _quote("甲", 30.0),
        _quote("乙", None, ready=False, reason="minimum_order_not_met"),
        _quote("丙", 25.0),
        _quote("丁", 1.0, ready=False, reason="out_of_stock"),
    ]
    best = select_best_quote(quotes)
    assert best["app"] == "丙"
    assert best["total_fee"] == 25.0
