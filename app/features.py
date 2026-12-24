"""
features.py — Feature engineering causal dan stasioner untuk model trading EUR/USD v3.
Satu sumber kebenaran antara training, backtesting, dan API inferensi.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BASE_FEATURE_COLS = [
    "ret_1",
    "ret_2",
    "ret_3",
    "ret_5",
    "ret_10",
    "body_ratio",
    "upper_wick_ratio",
    "lower_wick_ratio",
    "range_pct",
    "close_vs_ma5",
    "close_vs_ma20",
    "ma5_vs_ma20",
    "ma20_vs_ma50",
    "rsi_14_norm",
    "macd_hist_pct",
    "bb_zscore_20",
    "atr_14_pct",
    "vol_ratio_5_20",
    "dow_sin",
    "dow_cos",
]

H4_EXTRA_COLS = ["hour_sin", "hour_cos"]


def get_feature_cols(timeframe: str = "H4") -> list[str]:
    tf = str(timeframe).upper()
    if tf == "H4":
        return BASE_FEATURE_COLS + H4_EXTRA_COLS
    return list(BASE_FEATURE_COLS)


FEATURE_LABELS = {
    "ret_1": "Return 1 Bar Sebelumnya",
    "ret_2": "Return 2 Bar",
    "ret_3": "Return 3 Bar",
    "ret_5": "Return 5 Bar",
    "ret_10": "Return 10 Bar",
    "body_ratio": "Rasio Body Candle",
    "upper_wick_ratio": "Rasio Sumbu Atas",
    "lower_wick_ratio": "Rasio Sumbu Bawah",
    "range_pct": "Rentang Candle (%)",
    "close_vs_ma5": "Jarak Harga ke MA5",
    "close_vs_ma20": "Jarak Harga ke MA20",
    "ma5_vs_ma20": "Slope Tren MA5 vs MA20",
    "ma20_vs_ma50": "Tren Jangka Menengah MA20 vs MA50",
    "rsi_14_norm": "RSI 14 (Ternormalisasi)",
    "macd_hist_pct": "MACD Histogram (%)",
    "bb_zscore_20": "Bollinger Band Z-Score (20)",
    "atr_14_pct": "Volatilitas ATR 14 (%)",
    "vol_ratio_5_20": "Rasio Volatilitas 5/20",
    "dow_sin": "Siklus Hari (Sin)",
    "dow_cos": "Siklus Hari (Cos)",
    "hour_sin": "Siklus Sesi Jam UTC (Sin)",
    "hour_cos": "Siklus Sesi Jam UTC (Cos)",
}


def build_features(df: pd.DataFrame, timeframe: str = "H4") -> pd.DataFrame:
    """
    Menghitung seluruh fitur teknikal secara strictly causal (hanya menggunakan data <= t).
    Tidak menggunakan harga mentah Open/High/Low/Close di dalam X agar bebas bias level harga.
    """
    if df is None or df.empty:
        return pd.DataFrame()

    out = df.copy()
    ts_col = "Timestamp" if "Timestamp" in out.columns else "Date"
    out["Timestamp"] = pd.to_datetime(out[ts_col], utc=True)
    out = out.sort_values("Timestamp").reset_index(drop=True)

    o = out["Open"].astype(float)
    h = out["High"].astype(float)
    l = out["Low"].astype(float)
    c = out["Close"].astype(float)

    hl_range = (h - l).clip(lower=1e-6)
    out["ret_1"] = c.pct_change(1)
    out["ret_2"] = c.pct_change(2)
    out["ret_3"] = c.pct_change(3)
    out["ret_5"] = c.pct_change(5)
    out["ret_10"] = c.pct_change(10)

    out["body_ratio"] = (c - o) / hl_range
    out["upper_wick_ratio"] = (h - np.maximum(o, c)) / hl_range
    out["lower_wick_ratio"] = (np.minimum(o, c) - l) / hl_range
    out["range_pct"] = hl_range / c

    ma5 = c.rolling(5).mean()
    ma20 = c.rolling(20).mean()
    ma50 = c.rolling(50).mean()
    out["close_vs_ma5"] = (c - ma5) / ma5
    out["close_vs_ma20"] = (c - ma20) / ma20
    out["ma5_vs_ma20"] = (ma5 - ma20) / ma20
    out["ma20_vs_ma50"] = (ma20 - ma50) / ma50

    delta = c.diff()
    gain = delta.clip(lower=0.0).rolling(14).mean()
    loss = (-delta.clip(upper=0.0)).rolling(14).mean()
    rs = gain / loss.replace(0.0, np.nan)
    rsi_14 = 100.0 - (100.0 / (1.0 + rs))
    rsi_14 = rsi_14.fillna(50.0)
    out["rsi_14"] = rsi_14
    out["rsi_14_norm"] = (rsi_14 - 50.0) / 50.0

    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    signal = macd.ewm(span=9, adjust=False).mean()
    out["macd_hist_pct"] = (macd - signal) / c

    std5 = c.rolling(5).std()
    std20 = c.rolling(20).std()
    out["bb_zscore_20"] = (c - ma20) / std20.replace(0.0, np.nan)

    prev_close = c.shift(1)
    tr = pd.concat([
        h - l,
        (h - prev_close).abs(),
        (l - prev_close).abs(),
    ], axis=1).max(axis=1)
    atr_14 = tr.rolling(14).mean()
    out["atr_14"] = atr_14
    out["atr_14_pct"] = atr_14 / c
    out["vol_ratio_5_20"] = std5 / std20.replace(0.0, np.nan)

    dow = out["Timestamp"].dt.dayofweek.astype(float)
    out["dow_sin"] = np.sin(2.0 * np.pi * dow / 7.0)
    out["dow_cos"] = np.cos(2.0 * np.pi * dow / 7.0)

    hour = out["Timestamp"].dt.hour.astype(float)
    out["hour_sin"] = np.sin(2.0 * np.pi * hour / 24.0)
    out["hour_cos"] = np.cos(2.0 * np.pi * hour / 24.0)

    # Simpan MA mentah untuk tampilan UI/konteks
    out["ma5"] = ma5
    out["ma20"] = ma20
    out["ma50"] = ma50
    return out


def build_single_row_features(
    history_df: pd.DataFrame,
    timestamp_str: str,
    open_p: float,
    high_p: float,
    low_p: float,
    close_p: float,
    timeframe: str = "H4",
) -> tuple[pd.DataFrame, dict]:
    """
    Menghitung 1 baris fitur v3 dari histori yang strictly sebelum timestamp_str + candle input.
    """
    target_ts = pd.to_datetime(timestamp_str, utc=True)
    if history_df is not None and not history_df.empty:
        hist = history_df.copy()
        hist["Timestamp"] = pd.to_datetime(hist["Timestamp"], utc=True)
        prior = hist[hist["Timestamp"] < target_ts][["Timestamp", "Open", "High", "Low", "Close"]].tail(80)
    else:
        prior = pd.DataFrame(columns=["Timestamp", "Open", "High", "Low", "Close"])

    new_row = pd.DataFrame([{
        "Timestamp": target_ts,
        "Open": float(open_p),
        "High": float(high_p),
        "Low": float(low_p),
        "Close": float(close_p),
    }])
    combined = pd.concat([prior, new_row], ignore_index=True)
    featured = build_features(combined, timeframe=timeframe)
    cols = get_feature_cols(timeframe)
    last = featured.iloc[-1]
    X_row = featured.iloc[[-1]][cols]

    indicators = {
        "atr_14": round(float(last["atr_14"]), 6) if pd.notna(last["atr_14"]) else round(float(high_p - low_p), 6),
        "atr_pips": round((float(last["atr_14"]) if pd.notna(last["atr_14"]) else float(high_p - low_p)) * 10000.0, 2),
        "rsi_14": round(float(last["rsi_14"]), 2) if pd.notna(last["rsi_14"]) else 50.0,
        "ma20": round(float(last["ma20"]), 6) if pd.notna(last["ma20"]) else round(float(close_p), 6),
        "ma50": round(float(last["ma50"]), 6) if pd.notna(last["ma50"]) else round(float(close_p), 6),
        "history_bars_used": int(len(prior)),
        "missing_features": int(X_row.isna().sum().sum()),
    }
    return X_row, indicators
