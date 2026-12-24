"""
risk.py — Engine sinyal 3-zona (BUY / SELL / NO-TRADE), kalkulator posisi lot presisi,
dan perhitungan Stop Loss / Take Profit berbasis ATR untuk EUR/USD.
"""
from __future__ import annotations

import math

PIP_SIZE = 0.0001
PIP_VALUE_PER_STD_LOT = 10.0  # 100.000 * 0.0001 = $10 per pip untuk pair XXX/USD

BROKER_PRESETS = {
    "standard": {
        "name": "standard",
        "label": "Akun Standard (Default)",
        "spread_pips": 1.2,
        "commission_per_lot": 0.0,
        "slippage_pips": 0.2,
    },
    "ecn": {
        "name": "ecn",
        "label": "Akun Raw / ECN",
        "spread_pips": 0.2,
        "commission_per_lot": 7.0,
        "slippage_pips": 0.2,
    },
}

DEFAULT_RISK_SETTINGS = {
    "balance": 1000.0,
    "risk_pct": 1.0,
    "threshold": 0.53,
    "sl_atr_mult": 1.2,
    "tp_atr_mult": 2.0,
    "spread_pips": 1.2,
    "commission_per_lot": 0.0,
    "slippage_pips": 0.2,
}


def evaluate_signal_3zone(
    p_up: float,
    threshold: float = 0.53,
    is_blackout: bool = False,
    blackout_reason: str | None = None,
    out_of_range: bool = False,
) -> dict:
    """
    Mengubah probabilitas terkalibrasi p_up menjadi keputusan 3-zona:
    BUY, SELL, atau NO-TRADE.
    """
    thr = max(0.50, min(0.85, float(threshold)))
    p_up = max(0.0, min(1.0, float(p_up)))
    p_down = 1.0 - p_up
    confidence = max(p_up, p_down)
    reasons: list[str] = []

    if is_blackout:
        reasons.append(blackout_reason or "Jendela blackout berita ekonomi berdampak tinggi sedang aktif.")
        return {
            "decision": "NO-TRADE",
            "raw_bias": "BUY" if p_up >= 0.5 else "SELL",
            "p_up": round(p_up, 4),
            "p_down": round(p_down, 4),
            "confidence": round(confidence, 4),
            "threshold": round(thr, 4),
            "reasons": reasons,
        }

    if out_of_range:
        reasons.append("Harga input berada di luar rentang historis data latih; kehati-hatian ekstra diperlukan.")

    if p_up >= thr:
        decision = "BUY"
        reasons.append(f"Probabilitas naik ({p_up * 100:.1f}%) melampaui ambang batas ({thr * 100:.1f}%).")
    elif p_down >= thr:
        decision = "SELL"
        reasons.append(f"Probabilitas turun ({p_down * 100:.1f}%) melampaui ambang batas ({thr * 100:.1f}%).")
    else:
        decision = "NO-TRADE"
        reasons.append(
            f"Keyakinan model ({confidence * 100:.1f}%) berada di zona netral (< {thr * 100:.1f}%). Lebih aman menunggu."
        )

    return {
        "decision": decision,
        "raw_bias": "BUY" if p_up >= 0.5 else "SELL",
        "p_up": round(p_up, 4),
        "p_down": round(p_down, 4),
        "confidence": round(confidence, 4),
        "threshold": round(thr, 4),
        "reasons": reasons,
    }


def calculate_trade_plan(
    entry_price: float,
    atr_14: float,
    decision: str = "BUY",
    balance: float = 1000.0,
    risk_pct: float = 1.0,
    sl_atr_mult: float = 1.2,
    tp_atr_mult: float = 2.0,
    spread_pips: float = 1.2,
    commission_per_lot: float = 0.0,
    slippage_pips: float = 0.2,
    raw_bias: str | None = None,
) -> dict:
    """
    Menghitung rencana entry, SL, TP, R:R ratio, dan lot micro (0.01) berdasarkan modal & risiko.
    Pembulatan lot selalu ke bawah (floor) ke kelipatan 0.01 agar tidak melebihi risiko maksimum.
    """
    entry = float(entry_price)
    atr = max(float(atr_14), 5.0 * PIP_SIZE)
    bal = max(1.0, float(balance))
    rpct = max(0.1, float(risk_pct))
    sl_mult = max(0.3, float(sl_atr_mult))
    tp_mult = max(0.5, float(tp_atr_mult))

    sl_dist = max(atr * sl_mult, 5.0 * PIP_SIZE)
    tp_dist = max(atr * tp_mult, sl_dist * 1.05)

    sl_pips = sl_dist / PIP_SIZE
    tp_pips = tp_dist / PIP_SIZE
    rr_ratio = tp_pips / sl_pips if sl_pips > 0 else 0.0

    max_risk_usd = bal * (rpct / 100.0)
    raw_lot = max_risk_usd / (sl_pips * PIP_VALUE_PER_STD_LOT) if sl_pips > 0 else 0.0
    lot_size = math.floor(raw_lot * 100.0 + 1e-9) / 100.0
    actual_risk_usd = lot_size * sl_pips * PIP_VALUE_PER_STD_LOT
    potential_profit_usd = lot_size * tp_pips * PIP_VALUE_PER_STD_LOT

    total_cost_pips = max(0.0, float(spread_pips)) + max(0.0, float(slippage_pips))
    cost_usd = (total_cost_pips * PIP_VALUE_PER_STD_LOT + max(0.0, float(commission_per_lot))) * lot_size

    warnings: list[str] = []
    if rpct > 2.0:
        warnings.append(f"Peringatan keras: risiko per trade ({rpct:.2f}%) melebihi batas sehat 2,0%.")
    if rr_ratio < 1.5:
        warnings.append(f"Risk:Reward ({rr_ratio:.2f}) di bawah 1:1,5; kurang ideal untuk jangka panjang.")
    if lot_size < 0.01:
        warnings.append(
            f"Modal (${bal:,.0f}) atau SL ({sl_pips:.1f} pips) menghasilkan lot {raw_lot:.3f} < 0,01 micro lot."
        )

    direction_for_levels = decision if decision in {"BUY", "SELL"} else (raw_bias or "BUY")
    if direction_for_levels == "BUY":
        sl_price = entry - sl_dist
        tp_price = entry + tp_dist
    else:
        sl_price = entry + sl_dist
        tp_price = entry - tp_dist

    return {
        "decision": decision,
        "levels_side": direction_for_levels,
        "is_active_trade": decision in {"BUY", "SELL"} and lot_size >= 0.01,
        "entry": round(entry, 5),
        "stop_loss": round(sl_price, 5),
        "take_profit": round(tp_price, 5),
        "sl_pips": round(sl_pips, 1),
        "tp_pips": round(tp_pips, 1),
        "rr_ratio": round(rr_ratio, 2),
        "atr_pips": round(atr / PIP_SIZE, 1),
        "balance_usd": round(bal, 2),
        "risk_pct": round(rpct, 2),
        "max_risk_usd": round(max_risk_usd, 2),
        "actual_risk_usd": round(actual_risk_usd, 2),
        "potential_profit_usd": round(potential_profit_usd, 2),
        "lot_size": round(lot_size, 2),
        "raw_lot": round(raw_lot, 4),
        "estimated_cost_usd": round(cost_usd, 2),
        "net_tp_usd": round(potential_profit_usd - cost_usd, 2),
        "warnings": warnings,
    }
