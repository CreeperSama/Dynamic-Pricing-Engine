from pathlib import Path
import joblib
import numpy as np
import pandas as pd

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "elasticity_model.pkl"
FEATURES = [
    "price_to_avg_comp",
    "price_to_min_comp",
    "price_to_max_comp",
    "product_score",
    "holiday",
]

TIER_1_STORES = ("amazon", "flipkart")
TIER_2_STORES = ("croma", "reliance", "tata", "jiomart", "vijay sales", "myntra", "nykaa")
GST_RATE_ON_FEES = 0.18
ELASTICITY_DECAY_K = 3.5

model = joblib.load(MODEL_PATH)


def _get_store_weight(source: str) -> float:
    s = (source or "").lower()
    if any(t in s for t in TIER_1_STORES):
        return 2.0
    if any(t in s for t in TIER_2_STORES):
        return 1.5
    return 1.0


def _calculate_indian_fees(
    prices: np.ndarray,
    referral_rate: float = 0.10,
    shipping_fee: float = 65.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Models Indian marketplace deductions (Amazon.in / Flipkart style):
    - Referral fee: 0% at or below ₹1,000; standard category % above ₹1,000
    - Closing fee: tiered per-order fee
    - Shipping/logistics fee: flat per-unit estimate
    - GST: 18% on total marketplace + shipping fees
    """
    referral_fees = np.where(prices <= 1000.0, 0.0, prices * referral_rate)
    closing_fees = np.where(prices <= 500.0, 25.0, np.where(prices <= 1000.0, 45.0, 65.0))
    shipping_fees = np.full_like(prices, shipping_fee, dtype=float)
    gst_fees = (referral_fees + closing_fees + shipping_fees) * GST_RATE_ON_FEES
    return referral_fees, closing_fees, shipping_fees, gst_fees


def _evaluate_prices(
    prices: np.ndarray,
    anchor_comp: float,
    min_comp: float,
    max_comp: float,
    unit_cost: float,
    product_score: float,
    holiday: int,
    referral_rate: float,
    shipping_fee: float,
) -> dict:
    """Single source of truth for demand, fees, revenue, profit, and net margin."""
    price_ratios = prices / anchor_comp
    batch_df = pd.DataFrame({
        "price_to_avg_comp": price_ratios,
        "price_to_min_comp": prices / min_comp,
        "price_to_max_comp": prices / max_comp,
        "product_score": product_score,
        "holiday": holiday,
    })[FEATURES]

    base_qtys = np.maximum(0.0, model.predict(batch_df))

    # Smooth continuous exponential decay anchored at the percentile-blended market anchor
    elasticity_factor = np.exp(-ELASTICITY_DECAY_K * (price_ratios - 1.0))
    predicted_qtys = np.maximum(0.0, base_qtys * elasticity_factor)

    ref, close, ship, gst = _calculate_indian_fees(
        prices, referral_rate=referral_rate, shipping_fee=shipping_fee
    )
    total_fees = ref + close + ship + gst

    unit_profits = prices - unit_cost - total_fees
    revenues = prices * predicted_qtys
    profits = unit_profits * predicted_qtys
    margin_pcts = np.where(prices > 0, (unit_profits / prices) * 100.0, 0.0)

    return {
        "prices": prices,
        "qtys": predicted_qtys,
        "revenues": revenues,
        "profits": profits,
        "unit_profits": unit_profits,
        "margin_pcts": margin_pcts,
        "ref": ref,
        "close": close,
        "ship": ship,
        "gst": gst,
        "total_fees": total_fees,
    }


def _apply_charm_pricing(price: float) -> float:
    """Snaps raw prices to realistic Indian retail endings (e.g., ₹699, ₹999, ₹9,799)."""
    if price < 500:
        snapped = round(price / 10.0) * 10.0 - 1.0
    elif price < 2000:
        snapped = round(price / 50.0) * 50.0 - 1.0
    else:
        snapped = round(price / 100.0) * 100.0 - 1.0
    return float(max(1.0, snapped))


def optimize_profit(
    comp_prices: list[float],
    unit_cost: float,
    product_score: float = 4.0,
    holiday: int = 0,
    min_margin_pct: float = 10.0,
    comp_sources: list[str] | None = None,
    referral_rate: float = 0.10,
    shipping_fee: float = 65.0,
) -> dict:
    prices_arr = np.sort(np.array(comp_prices, dtype=float))

    # 1. Market benchmarks: store-weighted average + percentile-weighted blend
    if comp_sources and len(comp_sources) == len(comp_prices):
        weights = np.array([_get_store_weight(s) for s in comp_sources], dtype=float)
        avg_comp = float(np.average(np.array(comp_prices, dtype=float), weights=weights))
    else:
        avg_comp = float(np.mean(prices_arr))

    min_comp = float(prices_arr[0])
    max_comp = float(prices_arr[-1])
    p25, p50, p75 = [float(x) for x in np.percentile(prices_arr, [25, 50, 75])]

    # Blend 45% lower range (P25), 35% market center (P50), 20% higher range (P75)
    market_anchor = (0.45 * p25) + (0.35 * p50) + (0.20 * p75)

    # 2. Candidate search grid (centered around the P25–P75 corridor, respecting cost floor)
    search_min = max(unit_cost * 1.05, min(p25 * 0.90, min_comp * 0.95))
    search_max = max(search_min * 1.30, min(max_comp * 1.10, p75 * 1.20))

    candidate_prices = np.linspace(search_min, search_max, 120)
    extra_points = [market_anchor]
    if search_min <= 999.0 <= search_max:
        extra_points.append(999.0)
    candidate_prices = np.sort(np.unique(np.append(candidate_prices, extra_points)))

    # 3. Evaluate all candidates with exact Indian fees + GST anchored at market_anchor
    eval_res = _evaluate_prices(
        candidate_prices,
        market_anchor,
        min_comp,
        max_comp,
        unit_cost,
        product_score,
        holiday,
        referral_rate,
        shipping_fee,
    )

    chart_data = [
        {
            "price": round(float(p), 2),
            "predicted_qty": round(float(q), 2),
            "revenue": round(float(r), 2),
            "profit": round(float(pr), 2),
            "fees_per_unit": round(float(f), 2),
            "net_margin_pct": round(float(m), 1),
        }
        for p, q, r, pr, f, m in zip(
            eval_res["prices"],
            eval_res["qtys"],
            eval_res["revenues"],
            eval_res["profits"],
            eval_res["total_fees"],
            eval_res["margin_pcts"],
        )
    ]

    # 4. Enforce true fee-inclusive minimum margin floor
    feasible = [pt for pt in chart_data if pt["net_margin_pct"] >= min_margin_pct]
    margin_achievable = len(feasible) > 0
    pool = feasible if margin_achievable else chart_data

    best_profit_raw = max(pool, key=lambda x: x["profit"])
    best_rev_raw = max(pool, key=lambda x: x["revenue"])

    # 5. Charm pricing + exact re-evaluation (prevents desync & ₹1,000 cliff traps)
    snapped_price = _apply_charm_pricing(best_profit_raw["price"])
    snapped_anchor = _apply_charm_pricing(market_anchor)
    final_candidates = [snapped_price, best_profit_raw["price"], snapped_anchor]
    if abs(snapped_price - 999.0) <= 100.0:
        final_candidates.append(999.0)

    final_eval = _evaluate_prices(
        np.array(final_candidates, dtype=float),
        market_anchor,
        min_comp,
        max_comp,
        unit_cost,
        product_score,
        holiday,
        referral_rate,
        shipping_fee,
    )

    valid_indices = [
        i for i in range(len(final_candidates))
        if (not margin_achievable) or (final_eval["margin_pcts"][i] >= min_margin_pct)
    ] or [1]
    raw_best_idx = max(valid_indices, key=lambda i: final_eval["profits"][i])
    max_profit = final_eval["profits"][raw_best_idx]

    # Prefer charm-priced candidates if within 2% of peak profit
    charm_indices = [i for i in valid_indices if i != 1]
    if charm_indices:
        best_charm_idx = max(charm_indices, key=lambda i: final_eval["profits"][i])
        if final_eval["profits"][best_charm_idx] >= max_profit * 0.98:
            best_idx = best_charm_idx
        else:
            best_idx = raw_best_idx
    else:
        best_idx = raw_best_idx

    optimal_price = round(float(final_eval["prices"][best_idx]), 2)
    expected_qty = round(float(final_eval["qtys"][best_idx]), 2)
    expected_revenue = round(float(final_eval["revenues"][best_idx]), 2)
    expected_profit = round(float(final_eval["profits"][best_idx]), 2)
    margin_pct = round(float(final_eval["margin_pcts"][best_idx]), 1)
    opt_total_fee = round(float(final_eval["total_fees"][best_idx]), 2)

    rev_max_price = _apply_charm_pricing(best_rev_raw["price"])

    diff_from_anchor = ((optimal_price - market_anchor) / market_anchor) * 100.0
    fee_note = (
        f" Captures the 0% referral-fee tier (≤ ₹1,000; ₹{opt_total_fee:,.0f}/unit total fees incl. 18% GST)."
        if optimal_price <= 1000.0
        else f" Factors in ₹{opt_total_fee:,.0f}/unit in marketplace, shipping & 18% GST fees."
    )

    if not margin_achievable:
        strategy = (
            f"Margin Warning: Your target {min_margin_pct:.0f}% margin isn't achievable at current market "
            f"prices (anchor ₹{market_anchor:,.2f}) given unit cost ₹{unit_cost:,.2f}.{fee_note}"
        )
    elif diff_from_anchor < -2:
        strategy = (
            f"Penetration Pricing: Undercuts the blended market anchor (₹{market_anchor:,.2f}) by "
            f"{abs(diff_from_anchor):.1f}% to maximize volume with a {margin_pct:.1f}% net margin.{fee_note}"
        )
    elif diff_from_anchor > 2:
        strategy = (
            f"Premium Positioning: Commands a {diff_from_anchor:.1f}% premium above the blended market anchor "
            f"(₹{market_anchor:,.2f}) backed by the {product_score}/5 seller score.{fee_note}"
        )
    else:
        strategy = (
            f"Balanced Positioning: Aligns closely with the blended market anchor (₹{market_anchor:,.2f}; "
            f"P25 ₹{p25:,.0f} – P75 ₹{p75:,.0f}) to protect a {margin_pct:.1f}% net margin without triggering a price war.{fee_note}"
        )

    return {
        "recommended_price": optimal_price,
        "expected_profit": expected_profit,
        "expected_revenue": expected_revenue,
        "expected_qty": expected_qty,
        "net_margin_pct": margin_pct,
        "margin_achievable": margin_achievable,
        "revenue_maximizing_price": rev_max_price,
        "fee_breakdown": {
            "referral_fee": round(float(final_eval["ref"][best_idx]), 2),
            "closing_fee": round(float(final_eval["close"][best_idx]), 2),
            "shipping_fee": round(float(final_eval["ship"][best_idx]), 2),
            "gst_on_fees": round(float(final_eval["gst"][best_idx]), 2),
            "total_fee_per_unit": opt_total_fee,
        },
        "market_benchmarks": {
            "min_price": round(min_comp, 2),
            "p25_price": round(p25, 2),
            "median_price": round(p50, 2),
            "p75_price": round(p75, 2),
            "market_anchor": round(market_anchor, 2),
            "avg_price": round(avg_comp, 2),
            "max_price": round(max_comp, 2),
        },
        "strategy_insight": strategy,
        "chart_data": chart_data,
    }