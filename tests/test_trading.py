from datetime import datetime, timezone
import numpy as np
import pandas as pd
import pytest

from app.backtest import run_walkforward_backtest
from app.data_pipeline import audit_data_quality, load_timeframe_df
from app.features import build_features, get_feature_cols
from app.risk import calculate_trade_plan, evaluate_signal_3zone


def test_anti_leakage_guard_detects_snapshot_leak_and_passes_clean_h4():
    dates = pd.date_range("2025-01-01", periods=120, freq="B", tz="UTC")
    rng = np.random.default_rng(7)
    base = 1.08 + np.cumsum(rng.normal(0, 0.002, size=len(dates)))
    high = base + np.abs(rng.normal(0.003, 0.001, size=len(dates)))
    low = base - np.abs(rng.normal(0.003, 0.001, size=len(dates)))
    # Buat close == open dan gerakkan bar berikutnya menuju midpoint(High, Low) -> pola bocor
    leaky_close = np.empty_like(base)
    leaky_close[0] = base[0]
    for i in range(1, len(base)):
        leaky_close[i] = (high[i - 1] + low[i - 1]) / 2.0 + rng.normal(0, 0.0002)
        high[i] = max(high[i], leaky_close[i] + 0.001)
        low[i] = min(low[i], leaky_close[i] - 0.001)

    leaky_df = pd.DataFrame({
        "Timestamp": dates,
        "Open": leaky_close,
        "High": high,
        "Low": low,
        "Close": leaky_close,
    })
    audit_bad = audit_data_quality(leaky_df, "synthetic_leaky")
    assert audit_bad["leakage_detected"] is True
    assert audit_bad["close_eq_open_pct"] == 100.0

    h4_df, _ = load_timeframe_df("H4")
    audit_h4 = audit_data_quality(h4_df, "H4")
    assert audit_h4["leakage_detected"] is False
    assert audit_h4["close_eq_open_pct"] < 15.0


def test_zero_lookahead_causal_features():
    h4_df, _ = load_timeframe_df("H4")
    sample = h4_df.tail(120).copy().reset_index(drop=True)
    feat_orig = build_features(sample, "H4")

    mutated = sample.copy()
    mutated.loc[len(mutated) - 1, ["Open", "High", "Low", "Close"]] = [1.35, 1.38, 1.34, 1.37]
    feat_mut = build_features(mutated, "H4")

    cols = get_feature_cols("H4")
    target_idx = len(sample) - 2
    pd.testing.assert_series_equal(feat_orig.loc[target_idx, cols], feat_mut.loc[target_idx, cols])


def test_3zone_signal_and_blackout_override():
    assert evaluate_signal_3zone(0.58, threshold=0.55)["decision"] == "BUY"
    assert evaluate_signal_3zone(0.41, threshold=0.55)["decision"] == "SELL"
    assert evaluate_signal_3zone(0.51, threshold=0.55)["decision"] == "NO-TRADE"
    assert evaluate_signal_3zone(0.85, threshold=0.55, is_blackout=True)["decision"] == "NO-TRADE"


def test_risk_and_lot_precision_and_warnings():
    plan = calculate_trade_plan(
        entry_price=1.0800,
        atr_14=0.0020,
        decision="BUY",
        balance=1000.0,
        risk_pct=1.0,
        sl_atr_mult=1.25,  # 25 pips SL
        tp_atr_mult=2.5,   # 50 pips TP
        spread_pips=1.2,
        commission_per_lot=0.0,
        slippage_pips=0.2,
    )
    assert plan["sl_pips"] == 25.0
    assert plan["tp_pips"] == 50.0
    assert plan["rr_ratio"] == 2.0
    assert plan["lot_size"] == 0.04  # $10 / (25 * $10) = 0.04 lot
    assert plan["actual_risk_usd"] == 10.0
    assert plan["warnings"] == []

    risky = calculate_trade_plan(entry_price=1.08, atr_14=0.002, balance=100.0, risk_pct=3.0)
    assert any("2,0%" in w for w in risky["warnings"])


def test_backtest_cost_integrity():
    bt_zero = run_walkforward_backtest(timeframe="H4", spread_pips=0.0, slippage_pips=0.0, commission_per_lot=0.0, threshold=0.53)
    bt_cost = run_walkforward_backtest(timeframe="H4", spread_pips=1.5, slippage_pips=0.3, commission_per_lot=5.0, threshold=0.53)
    assert bt_cost["summary"]["total_trades"] > 0
    assert bt_cost["net_metrics"]["final_equity"] < bt_zero["net_metrics"]["final_equity"]
    assert bt_cost["net_metrics"]["net_profit"] <= bt_cost["gross_metrics"]["net_profit"]
