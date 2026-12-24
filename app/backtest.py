"""
backtest.py — Walk-Forward Out-of-Sample Backtester dengan biaya transaksi realistis (spread, komisi, slippage).
"""
from __future__ import annotations

import math
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from app.data_pipeline import ROOT, load_timeframe_df
from app.features import build_features, get_feature_cols
from app.news_filter import is_timestamp_blackout
from app.risk import PIP_SIZE, PIP_VALUE_PER_STD_LOT, evaluate_signal_3zone

MODELS_DIR = ROOT / "models"


def run_walkforward_backtest(
    timeframe: str = "H4",
    balance: float = 1000.0,
    risk_pct: float = 1.0,
    spread_pips: float = 1.2,
    commission_per_lot: float = 0.0,
    slippage_pips: float = 0.2,
    threshold: float = 0.53,
    sl_atr_mult: float = 1.2,
    tp_atr_mult: float = 2.0,
    use_news_filter: bool = True,
) -> dict:
    """
    Menjalankan simulasi murni pada 20% segmen uji out-of-sample untuk timeframe H4 atau D1.
    Aturan konservatif: jika pada 1 candle SL & TP tersentuh bersamaan, SL dianggap kena lebih dulu.
    """
    tf = str(timeframe).upper()
    if tf not in {"H4", "D1"}:
        raise ValueError(f"Timeframe tidak didukung: {tf}")

    bundle_path = MODELS_DIR / f"model_v3_{tf.lower()}.joblib"
    if not bundle_path.exists():
        raise FileNotFoundError(f"Model v3 untuk {tf} belum tersedia di {bundle_path}")

    bundle = joblib.load(bundle_path)
    df_raw, _ = load_timeframe_df(tf, refresh=False)
    feat_df = build_features(df_raw, timeframe=tf)
    feat_df["target_next_ret"] = (feat_df["Close"].shift(-1) - feat_df["Close"]) / feat_df["Close"]
    feat_df["target_up"] = (feat_df["Close"].shift(-1) > feat_df["Close"]).astype(float)

    feature_cols = bundle.get("feature_cols", get_feature_cols(tf))
    clean = feat_df.dropna(subset=feature_cols + ["target_next_ret", "target_up", "atr_14"]).copy().reset_index(drop=True)

    split_idx = int(len(clean) * 0.80)
    test_df = clean.iloc[split_idx:].copy().reset_index(drop=True)
    if len(test_df) < 10:
        raise ValueError("Data uji out-of-sample terlalu sedikit untuk simulasi backtest.")

    clf = bundle["calibrated_clf"]
    p_ups = clf.predict_proba(test_df[feature_cols])[:, 1]

    equity_gross = float(balance)
    equity_net = float(balance)
    peak_gross = equity_gross
    peak_net = equity_net
    max_dd_gross = 0.0
    max_dd_net = 0.0

    max_hold = 12 if tf == "H4" else 5
    equity_curve = [{
        "timestamp": test_df["Timestamp"].iloc[0].strftime("%Y-%m-%d %H:%M"),
        "equity_gross": round(equity_gross, 2),
        "equity_net": round(equity_net, 2),
        "drawdown_net_pct": 0.0,
    }]

    trades: list[dict] = []
    skipped_neutral = 0
    skipped_blackout = 0
    skipped_lot = 0
    i = 0
    n_bars = len(test_df)

    while i < n_bars - 1:
        p_up = float(p_ups[i])
        ts_val = test_df["Timestamp"].iloc[i].to_pydatetime()
        blackout = False
        blackout_reason = None
        if use_news_filter:
            blackout, blackout_reason = is_timestamp_blackout(ts_val)

        sig = evaluate_signal_3zone(
            p_up=p_up,
            threshold=threshold,
            is_blackout=blackout,
            blackout_reason=blackout_reason,
        )
        decision = sig["decision"]

        if decision == "NO-TRADE":
            if blackout:
                skipped_blackout += 1
            else:
                skipped_neutral += 1
            i += 1
            continue

        entry_idx = i + 1
        entry_price = float(test_df["Open"].iloc[entry_idx])
        atr = max(float(test_df["atr_14"].iloc[i]), 5.0 * PIP_SIZE)
        sl_dist = max(atr * float(sl_atr_mult), 5.0 * PIP_SIZE)
        tp_dist = max(atr * float(tp_atr_mult), sl_dist * 1.05)
        sl_pips = sl_dist / PIP_SIZE

        risk_usd = max(0.0, equity_net * (float(risk_pct) / 100.0))
        raw_lot = risk_usd / (sl_pips * PIP_VALUE_PER_STD_LOT) if sl_pips > 0 else 0.0
        lot_size = math.floor(raw_lot * 100.0 + 1e-9) / 100.0
        if lot_size < 0.01:
            skipped_lot += 1
            i += 1
            continue

        if decision == "BUY":
            sl_price = entry_price - sl_dist
            tp_price = entry_price + tp_dist
        else:
            sl_price = entry_price + sl_dist
            tp_price = entry_price - tp_dist

        exit_price = float(test_df["Close"].iloc[entry_idx])
        exit_idx = entry_idx
        exit_reason = "TIME_EXIT"
        limit_idx = min(n_bars - 1, entry_idx + max_hold - 1)

        for j in range(entry_idx, limit_idx + 1):
            bar_high = float(test_df["High"].iloc[j])
            bar_low = float(test_df["Low"].iloc[j])
            if decision == "BUY":
                hit_sl = bar_low <= sl_price
                hit_tp = bar_high >= tp_price
            else:
                hit_sl = bar_high >= sl_price
                hit_tp = bar_low <= tp_price

            # Konservatif: SL selalu dievaluasi sebelum TP jika keduanya tersentuh di candle yang sama
            if hit_sl:
                exit_price = sl_price
                exit_idx = j
                exit_reason = "SL"
                break
            if hit_tp:
                exit_price = tp_price
                exit_idx = j
                exit_reason = "TP"
                break
            exit_price = float(test_df["Close"].iloc[j])
            exit_idx = j

        if decision == "BUY":
            pips_gross = (exit_price - entry_price) / PIP_SIZE
        else:
            pips_gross = (entry_price - exit_price) / PIP_SIZE

        gross_usd = pips_gross * PIP_VALUE_PER_STD_LOT * lot_size
        cost_pips = max(0.0, float(spread_pips)) + max(0.0, float(slippage_pips))
        cost_usd = (cost_pips * PIP_VALUE_PER_STD_LOT + max(0.0, float(commission_per_lot))) * lot_size
        net_usd = gross_usd - cost_usd

        risk_actual_usd = lot_size * sl_pips * PIP_VALUE_PER_STD_LOT
        r_mult_net = net_usd / risk_actual_usd if risk_actual_usd > 0 else 0.0

        equity_gross += gross_usd
        equity_net += net_usd
        peak_gross = max(peak_gross, equity_gross)
        peak_net = max(peak_net, equity_net)
        dd_gross = ((peak_gross - equity_gross) / peak_gross * 100.0) if peak_gross > 0 else 0.0
        dd_net = ((peak_net - equity_net) / peak_net * 100.0) if peak_net > 0 else 0.0
        max_dd_gross = max(max_dd_gross, dd_gross)
        max_dd_net = max(max_dd_net, dd_net)

        trades.append({
            "entry_time": test_df["Timestamp"].iloc[entry_idx].strftime("%Y-%m-%d %H:%M"),
            "exit_time": test_df["Timestamp"].iloc[exit_idx].strftime("%Y-%m-%d %H:%M"),
            "side": decision,
            "p_up": round(p_up, 4),
            "lot": round(lot_size, 2),
            "entry": round(entry_price, 5),
            "sl": round(sl_price, 5),
            "tp": round(tp_price, 5),
            "exit": round(exit_price, 5),
            "exit_reason": exit_reason,
            "pips_gross": round(pips_gross, 1),
            "gross_usd": round(gross_usd, 2),
            "cost_usd": round(cost_usd, 2),
            "net_usd": round(net_usd, 2),
            "r_multiple": round(r_mult_net, 2),
            "equity_net": round(equity_net, 2),
        })

        equity_curve.append({
            "timestamp": test_df["Timestamp"].iloc[exit_idx].strftime("%Y-%m-%d %H:%M"),
            "equity_gross": round(equity_gross, 2),
            "equity_net": round(equity_net, 2),
            "drawdown_net_pct": round(dd_net, 2),
        })

        i = exit_idx + 1

    total_trades = len(trades)
    if total_trades > 0:
        gross_wins = sum(t["gross_usd"] for t in trades if t["gross_usd"] > 0)
        gross_losses = abs(sum(t["gross_usd"] for t in trades if t["gross_usd"] < 0))
        net_wins = sum(t["net_usd"] for t in trades if t["net_usd"] > 0)
        net_losses = abs(sum(t["net_usd"] for t in trades if t["net_usd"] < 0))

        win_rate_gross = sum(1 for t in trades if t["gross_usd"] > 0) / total_trades * 100.0
        win_rate_net = sum(1 for t in trades if t["net_usd"] > 0) / total_trades * 100.0
        pf_gross = (gross_wins / gross_losses) if gross_losses > 0 else (99.0 if gross_wins > 0 else 0.0)
        pf_net = (net_wins / net_losses) if net_losses > 0 else (99.0 if net_wins > 0 else 0.0)
        expectancy_r = float(np.mean([t["r_multiple"] for t in trades]))
        ret_series = np.array([t["net_usd"] / float(balance) for t in trades], dtype=float)
        sharpe = float(np.mean(ret_series) / np.std(ret_series) * math.sqrt(min(252, total_trades))) if np.std(ret_series) > 1e-12 else 0.0
    else:
        win_rate_gross = 0.0
        win_rate_net = 0.0
        pf_gross = 0.0
        pf_net = 0.0
        expectancy_r = 0.0
        sharpe = 0.0

    init_bal = float(balance)
    total_cost = sum(t["cost_usd"] for t in trades)

    return {
        "timeframe": tf,
        "test_period": f"{test_df['Timestamp'].iloc[0].strftime('%Y-%m-%d')} s.d. {test_df['Timestamp'].iloc[-1].strftime('%Y-%m-%d')}",
        "bars_evaluated": int(n_bars),
        "params": {
            "initial_balance": round(init_bal, 2),
            "risk_pct": round(float(risk_pct), 2),
            "spread_pips": round(float(spread_pips), 2),
            "commission_per_lot": round(float(commission_per_lot), 2),
            "slippage_pips": round(float(slippage_pips), 2),
            "threshold": round(float(threshold), 3),
            "sl_atr_mult": round(float(sl_atr_mult), 2),
            "tp_atr_mult": round(float(tp_atr_mult), 2),
            "use_news_filter": bool(use_news_filter),
        },
        "summary": {
            "total_trades": total_trades,
            "skipped_neutral": skipped_neutral,
            "skipped_blackout": skipped_blackout,
            "skipped_min_lot": skipped_lot,
            "total_broker_cost_usd": round(total_cost, 2),
        },
        "gross_metrics": {
            "final_equity": round(equity_gross, 2),
            "net_profit": round(equity_gross - init_bal, 2),
            "return_pct": round((equity_gross - init_bal) / init_bal * 100.0, 2),
            "win_rate_pct": round(win_rate_gross, 2),
            "profit_factor": round(pf_gross, 2),
            "max_drawdown_pct": round(max_dd_gross, 2),
        },
        "net_metrics": {
            "final_equity": round(equity_net, 2),
            "net_profit": round(equity_net - init_bal, 2),
            "return_pct": round((equity_net - init_bal) / init_bal * 100.0, 2),
            "win_rate_pct": round(win_rate_net, 2),
            "profit_factor": round(pf_net, 2),
            "max_drawdown_pct": round(max_dd_net, 2),
            "expectancy_r": round(expectancy_r, 3),
            "sharpe_estimate": round(sharpe, 2),
        },
        "equity_curve": equity_curve,
        "trades": list(reversed(trades[-50:])),
    }
