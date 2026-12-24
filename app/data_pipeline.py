"""
data_pipeline.py — Pipeline data EUR/USD bersih (yfinance 1h -> H4/D1) dan audit kebocoran data.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_H1_PATH = DATA_DIR / "eurusd_h1_cache.csv"
DATA_H4_PATH = DATA_DIR / "eurusd_h4.csv"
DATA_D1_PATH = DATA_DIR / "eurusd_d1.csv"

Timeframe = Literal["H4", "D1"]


def _clean_ohlc_df(df: pd.DataFrame) -> pd.DataFrame:
    """Menstandarkan kolom Timestamp (UTC) dan menyaring baris OHLC tidak valid."""
    if df is None or df.empty:
        return pd.DataFrame(columns=["Timestamp", "Open", "High", "Low", "Close"])

    out = df.copy()
    if "Timestamp" not in out.columns:
        out = out.reset_index()
        ts_col = "Datetime" if "Datetime" in out.columns else ("Date" if "Date" in out.columns else out.columns[0])
        out = out.rename(columns={ts_col: "Timestamp"})

    out["Timestamp"] = pd.to_datetime(out["Timestamp"], utc=True, errors="coerce")
    for col in ("Open", "High", "Low", "Close"):
        out[col] = pd.to_numeric(out[col], errors="coerce")

    out = out[["Timestamp", "Open", "High", "Low", "Close"]].dropna()
    valid = (
        (out["Open"] > 0)
        & (out["High"] > 0)
        & (out["Low"] > 0)
        & (out["Close"] > 0)
        & (out["High"] >= out[["Open", "Close"]].max(axis=1))
        & (out["Low"] <= out[["Open", "Close"]].min(axis=1))
        & (out["High"] > out["Low"])
    )
    out = out[valid].sort_values("Timestamp")
    out = out[~out["Timestamp"].duplicated(keep="last")].reset_index(drop=True)
    return out


def load_h1_cache(path: Path = CACHE_H1_PATH) -> pd.DataFrame:
    """Memuat cache data 1-jam dari disk."""
    if not path.exists():
        return pd.DataFrame(columns=["Timestamp", "Open", "High", "Low", "Close"])
    raw = pd.read_csv(path)
    return _clean_ohlc_df(raw)


def save_h1_cache(df: pd.DataFrame, path: Path = CACHE_H1_PATH) -> Path:
    """Menyimpan cache data 1-jam ke CSV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = _clean_ohlc_df(df)
    clean.to_csv(path, index=False)
    return path


def fetch_yfinance_1h(period: str = "700d", retries: int = 3) -> pd.DataFrame:
    """Mengunduh data EURUSD=X interval 1h dengan mekanisme retry."""
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            hist = yf.Ticker("EURUSD=X").history(period=period, interval="1h")
            if hist is not None and not hist.empty:
                cleaned = _clean_ohlc_df(hist)
                if not cleaned.empty:
                    return cleaned
        except Exception as exc:
            last_err = exc
        if attempt < retries - 1:
            time.sleep(1.5 * (attempt + 1))
    if last_err is not None:
        raise RuntimeError(f"Gagal mengunduh yfinance 1h ({period}): {last_err}") from last_err
    raise RuntimeError(f"Data yfinance 1h ({period}) kosong.")


def fetch_mt5_1h(symbol: str | None = None, bars: int = 3000) -> pd.DataFrame:
    """
    Mengambil candle 1h langsung dari terminal MetaTrader 5 (opsional).
    Membutuhkan paket `MetaTrader5` dan aplikasi MT5 Desktop yang sedang login.
    """
    try:
        import MetaTrader5 as mt5  # type: ignore
    except ImportError as exc:
        raise RuntimeError("Paket Python MetaTrader5 belum terpasang.") from exc

    target_symbol = symbol or os.getenv("MT5_SYMBOL", "EURUSD")
    if not mt5.initialize():
        raise RuntimeError(f"Terminal MT5 tidak aktif: {mt5.last_error()}")
    try:
        rates = mt5.copy_rates_from_pos(target_symbol, mt5.TIMEFRAME_H1, 0, bars)
        if rates is None or len(rates) == 0:
            raise RuntimeError(f"Data MT5 untuk {target_symbol} kosong.")
        df = pd.DataFrame(rates)
        df["Timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)
        df = df.rename(columns={"open": "Open", "high": "High", "low": "Low", "close": "Close"})
        return _clean_ohlc_df(df[["Timestamp", "Open", "High", "Low", "Close"]])
    finally:
        mt5.shutdown()


def refresh_h1_cache(force_full: bool = False, cache_path: Path = CACHE_H1_PATH) -> tuple[pd.DataFrame, bool, str]:
    """
    Memperbarui cache 1h secara inkremental (MT5 jika tersedia/diminta, atau yfinance 1h).
    Mengembalikan (df_h1, refreshed_online, status_message).
    """
    feed_pref = os.getenv("EURUSD_FEED_SOURCE", "auto").strip().lower()
    existing = load_h1_cache(cache_path)

    if feed_pref in {"auto", "mt5"}:
        try:
            mt5_df = fetch_mt5_1h()
            if not mt5_df.empty:
                frames = [df for df in (existing, mt5_df) if not df.empty]
                merged = _clean_ohlc_df(pd.concat(frames, ignore_index=True))
                save_h1_cache(merged, cache_path)
                return merged, True, f"Feed 1h diperbarui dari MetaTrader 5 ({os.getenv('MT5_SYMBOL', 'EURUSD')})."
        except Exception as exc:
            if feed_pref == "mt5" and not existing.empty:
                return existing, False, f"MT5 tidak aktif ({exc}); memakai cache lokal."

    if existing.empty or force_full:
        try:
            fresh = fetch_yfinance_1h(period="700d", retries=3)
            frames = [df for df in (existing, fresh) if not df.empty]
            merged = _clean_ohlc_df(pd.concat(frames, ignore_index=True)) if frames else fresh
            save_h1_cache(merged, cache_path)
            return merged, True, "Cache 1h diinisialisasi ulang dari yfinance (700d)."
        except Exception as exc:
            if not existing.empty:
                return existing, False, f"Offline/timeout, memakai cache lokal ({exc})."
            raise

    last_ts = existing["Timestamp"].max()
    days_gap = max(1, int((datetime.now(timezone.utc) - last_ts.to_pydatetime()).days) + 3)
    period = "14d" if days_gap <= 14 else ("60d" if days_gap <= 60 else "700d")
    try:
        recent = fetch_yfinance_1h(period=period, retries=2)
        frames = [df for df in (existing, recent) if not df.empty]
        merged = _clean_ohlc_df(pd.concat(frames, ignore_index=True)) if frames else existing
        save_h1_cache(merged, cache_path)
        return merged, True, f"Cache 1h diperbarui dari yfinance ({period})."
    except Exception as exc:
        return existing, False, f"Gagal refresh online ({exc}); memakai cache lokal."


def aggregate_ohlc(h1_df: pd.DataFrame, timeframe: str = "H4") -> pd.DataFrame:
    """
    Mere-agregasi candle 1h (UTC) menjadi H4 (4-jam) atau D1 (harian).
    Menghilangkan hari libur/akhir pekan mati dan baris OHLC invalid.
    """
    tf = str(timeframe).upper()
    if tf not in {"H4", "D1"}:
        raise ValueError(f"Timeframe tidak didukung: {timeframe}. Gunakan 'H4' atau 'D1'.")

    clean_h1 = _clean_ohlc_df(h1_df)
    if clean_h1.empty:
        return pd.DataFrame(columns=["Timestamp", "Open", "High", "Low", "Close", "Bar_Count"])

    indexed = clean_h1.set_index("Timestamp")
    rule = "4h" if tf == "H4" else "1D"
    agg = indexed.resample(rule).agg({
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": ("last"),
    }).dropna()
    counts = indexed["Close"].resample(rule).count().reindex(agg.index).fillna(0).astype(int)
    agg["Bar_Count"] = counts

    if tf == "H4":
        mask_session = (agg.index.dayofweek < 5) | ((agg.index.dayofweek == 6) & (agg.index.hour >= 20))
    else:
        mask_session = agg.index.dayofweek < 5

    agg = agg[mask_session].copy()
    valid = (
        (agg["High"] > agg["Low"])
        & (agg["High"] >= agg[["Open", "Close"]].max(axis=1))
        & (agg["Low"] <= agg[["Open", "Close"]].min(axis=1))
    )
    agg = agg[valid].reset_index()
    return agg


def save_timeframe_datasets(h1_df: pd.DataFrame) -> dict[str, Path]:
    """Menyimpan dataset H4 dan D1 hasil agregasi 1h ke folder data/."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    h4 = aggregate_ohlc(h1_df, "H4")
    d1 = aggregate_ohlc(h1_df, "D1")
    h4.to_csv(DATA_H4_PATH, index=False)
    d1.to_csv(DATA_D1_PATH, index=False)
    return {"H4": DATA_H4_PATH, "D1": DATA_D1_PATH}


def load_timeframe_df(timeframe: str = "H4", refresh: bool = False) -> tuple[pd.DataFrame, dict]:
    """Memuat dataframe H4/D1 (refresh dari cache 1h jika diminta atau belum tersedia)."""
    tf = str(timeframe).upper()
    if tf not in {"H4", "D1"}:
        raise ValueError(f"Timeframe tidak didukung: {timeframe}")

    target_path = DATA_H4_PATH if tf == "H4" else DATA_D1_PATH
    note = "Memuat dataset lokal tervalidasi."
    refreshed = False

    if refresh or not target_path.exists():
        h1_df, refreshed, note = refresh_h1_cache(force_full=False)
        df = aggregate_ohlc(h1_df, tf)
        if not df.empty:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            df.to_csv(target_path, index=False)
        return df, {"refreshed": refreshed, "note": note}

    raw = pd.read_csv(target_path)
    raw["Timestamp"] = pd.to_datetime(raw["Timestamp"], utc=True)
    if "Bar_Count" not in raw.columns:
        raw["Bar_Count"] = 1
    return raw.sort_values("Timestamp").reset_index(drop=True), {"refreshed": refreshed, "note": note}


def audit_data_quality(df: pd.DataFrame, name: str = "dataset") -> dict:
    """
    Mengukur kejujuran dan potensi kebocoran informasi (data leakage) pada OHLC.
    Mendeteksi pola Close == Open dan korelasi midpoint(t) terhadap return t+1.
    """
    if df is None or len(df) < 10:
        return {
            "name": name,
            "rows": 0 if df is None else int(len(df)),
            "leakage_detected": True,
            "verdict": "Data terlalu sedikit untuk diaudit.",
        }

    work = df.copy().reset_index(drop=True)
    for col in ("Open", "High", "Low", "Close"):
        work[col] = pd.to_numeric(work[col], errors="coerce")
    work = work.dropna(subset=["Open", "High", "Low", "Close"]).reset_index(drop=True)

    n = len(work)
    eq_count = int((work["Close"] == work["Open"]).sum())
    small_body_count = int(((work["Close"] - work["Open"]).abs() < 1e-4).sum())
    bad_ohlc = int((
        (work["High"] < work[["Open", "Close"]].max(axis=1))
        | (work["Low"] > work[["Open", "Close"]].min(axis=1))
        | (work["High"] <= work["Low"])
    ).sum())

    work["next_ret"] = work["Close"].shift(-1) - work["Close"]
    work["next_up"] = (work["next_ret"] > 0).astype(int)
    work["next_ret_gap1"] = work["Close"].shift(-2) - work["Close"].shift(-1)
    hl_range = (work["High"] - work["Low"]).replace(0, np.nan)
    work["pos"] = (work["Close"] - work["Low"]) / hl_range
    work["mid_diff"] = ((work["High"] + work["Low"]) / 2.0) - work["Close"]

    sub = work.dropna(subset=["next_ret", "pos"]).copy()
    trivial_acc = float(((sub["pos"] < 0.5).astype(int) == sub["next_up"]).mean()) if len(sub) else 0.5
    mid_next_corr = float(sub["mid_diff"].corr(sub["next_ret"])) if (len(sub) > 2 and sub["mid_diff"].std() > 1e-12 and sub["next_ret"].std() > 1e-12) else 0.0
    sub_gap = work.dropna(subset=["next_ret_gap1", "mid_diff"])
    mid_gap1_corr = float(sub_gap["mid_diff"].corr(sub_gap["next_ret_gap1"])) if (len(sub_gap) > 2 and sub_gap["mid_diff"].std() > 1e-12 and sub_gap["next_ret_gap1"].std() > 1e-12) else 0.0
    body_series = sub["Close"] - sub["Open"]
    autocorr_body = float(body_series.corr(sub["next_ret"])) if (len(sub) > 2 and body_series.std() > 1e-12 and sub["next_ret"].std() > 1e-12) else 0.0

    for val_name, val in [("mid_next_corr", mid_next_corr), ("mid_gap1_corr", mid_gap1_corr), ("autocorr_body", autocorr_body)]:
        if np.isnan(val):
            if val_name == "mid_next_corr":
                mid_next_corr = 0.0
            elif val_name == "mid_gap1_corr":
                mid_gap1_corr = 0.0
            else:
                autocorr_body = 0.0

    eq_pct = round(eq_count / n * 100.0, 2)
    small_pct = round(small_body_count / n * 100.0, 2)
    leakage = bool(eq_pct > 25.0 or abs(mid_next_corr) > 0.25 or trivial_acc > 0.62)

    ts_col = "Timestamp" if "Timestamp" in work.columns else ("Date" if "Date" in work.columns else None)
    start_str = str(work[ts_col].iloc[0])[:10] if ts_col else "-"
    end_str = str(work[ts_col].iloc[-1])[:10] if ts_col else "-"

    verdict = (
        "KEBOCORAN TERDETEKSI: Feed menunjukkan Close mendekati Open dan aturan midpoint terlalu tinggi."
        if leakage
        else "BERSIH: Tidak ditemukan kebocoran snapshot Close==Open atau korelasi midpoint semu."
    )

    return {
        "name": name,
        "rows": int(n),
        "start_date": start_str,
        "end_date": end_str,
        "close_eq_open_count": eq_count,
        "close_eq_open_pct": eq_pct,
        "small_body_count": small_body_count,
        "small_body_pct": small_pct,
        "inconsistent_ohlc_count": bad_ohlc,
        "trivial_rule_acc": round(trivial_acc, 4),
        "mid_next_corr": round(mid_next_corr, 4),
        "mid_gap1_corr": round(mid_gap1_corr, 4),
        "autocorr_body_next": round(autocorr_body, 4),
        "leakage_detected": leakage,
        "verdict": verdict,
    }
