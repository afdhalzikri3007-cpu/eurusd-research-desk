"""
main.py — Backend FastAPI Dual-Layer untuk Platform EUR/USD:
1) Prototipe Original Akademik RPL3504 (JB16) di /akademik & /api/academic/*
2) Workstation Keputusan Trading Bebas Kebocoran (v3, H4 & D1) di /, /trading, /backtest, /berita
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from fastapi import Body, FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.academic import (
    RPL3504_MODULE_MAP,
    get_jb16_samples,
    load_jb16_metrics,
    predict_jb16,
)
from app.backtest import run_walkforward_backtest
from app.data_pipeline import ROOT, load_timeframe_df
from app.features import FEATURE_LABELS, build_features, build_single_row_features, get_feature_cols
from app.journal import (
    add_journal_entry,
    clear_journal_entries,
    delete_journal_entry,
    export_journal_csv,
    export_journal_pdf,
    list_journal_entries,
    update_journal_status,
)
from app.news_filter import analyze_news_sentiment, get_news_status, is_timestamp_blackout
from app.risk import (
    BROKER_PRESETS,
    DEFAULT_RISK_SETTINGS,
    PIP_SIZE,
    calculate_trade_plan,
    evaluate_signal_3zone,
)

STATIC_DIR = ROOT / "app/static"
MODELS_DIR = ROOT / "models"


def _load_dotenv_if_present() -> None:
    """Memuat variabel dari file .env lokal jika ada (tanpa menimpa env OS yang sudah aktif)."""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        key, val = k.strip(), v.strip().strip('"').strip("'")
        if key and val and key not in os.environ:
            os.environ[key] = val


_load_dotenv_if_present()

app = FastAPI(title="EUR/USD Decision-Support Workstation & RPL3504 Showcase", version="3.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

_V3_BUNDLES: dict[str, dict] = {}


def load_v3_bundle(timeframe: str = "H4") -> dict:
    tf = str(timeframe).upper()
    if tf not in {"H4", "D1"}:
        raise ValueError(f"Timeframe tidak didukung: {timeframe}")
    if tf not in _V3_BUNDLES:
        path = MODELS_DIR / f"model_v3_{tf.lower()}.joblib"
        if not path.exists():
            raise FileNotFoundError(f"Model v3 {tf} belum ditemukan. Jalankan train_v3.py terlebih dahulu.")
        _V3_BUNDLES[tf] = joblib.load(path)
    return _V3_BUNDLES[tf]


def load_v3_metrics() -> dict:
    path = MODELS_DIR / "metrics_v3.json"
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _validate_trading_input(data: dict) -> tuple[dict, dict]:
    errors, v = {}, {}
    tf = str(data.get("timeframe", "H4")).upper()
    if tf not in {"H4", "D1"}:
        errors["timeframe"] = "Timeframe harus 'H4' atau 'D1'."
    v["timeframe"] = tf

    raw_ts = str(data.get("timestamp") or data.get("date") or "").strip()
    if not raw_ts:
        errors["timestamp"] = "Tanggal/waktu candle wajib diisi."
    else:
        try:
            ts = pd.to_datetime(raw_ts, utc=True)
            if pd.isna(ts):
                raise ValueError("Invalid timestamp")
            if ts.weekday() == 5:
                errors["timestamp"] = "Hari Sabtu pasar forex libur; tidak valid untuk candle."
            v["timestamp"] = ts.isoformat()
            v["ts_dt"] = ts.to_pydatetime()
        except Exception:
            errors["timestamp"] = "Format tanggal/waktu tidak valid."

    prices = {}
    for key, label in (("open", "Open"), ("high", "High"), ("low", "Low"), ("close", "Close")):
        raw = str(data.get(key, "")).strip().replace(",", ".")
        if not raw:
            errors[key] = f"{label} wajib diisi."
            continue
        try:
            val = float(raw)
        except ValueError:
            errors[key] = f"{label} harus berupa angka."
            continue
        if not math.isfinite(val) or val <= 0:
            errors[key] = f"{label} harus lebih besar dari 0."
            continue
        prices[key] = val

    if len(prices) == 4:
        o, h, l, c = prices["open"], prices["high"], prices["low"], prices["close"]
        if h < l:
            errors["high"] = "High tidak boleh di bawah Low."
        elif h == l:
            errors["high"] = "High tidak boleh sama dengan Low."
        elif h < max(o, c):
            errors["high"] = "High tidak boleh di bawah Open atau Close."
        elif l > min(o, c):
            errors["low"] = "Low tidak boleh di atas Open atau Close."
        v.update(prices)

    def _float_opt(name: str, default: float, min_val: float, max_val: float) -> float:
        raw = data.get(name, default)
        try:
            val = float(str(raw).replace(",", "."))
            if not math.isfinite(val) or val < min_val or val > max_val:
                raise ValueError
            return val
        except Exception:
            errors[name] = f"{name} harus di antara {min_val} dan {max_val}."
            return default

    v["balance"] = _float_opt("balance", DEFAULT_RISK_SETTINGS["balance"], 10.0, 10_000_000.0)
    v["risk_pct"] = _float_opt("risk_pct", DEFAULT_RISK_SETTINGS["risk_pct"], 0.1, 20.0)
    v["threshold"] = _float_opt("threshold", DEFAULT_RISK_SETTINGS["threshold"], 0.50, 0.85)
    v["sl_atr_mult"] = _float_opt("sl_atr_mult", DEFAULT_RISK_SETTINGS["sl_atr_mult"], 0.3, 10.0)
    v["tp_atr_mult"] = _float_opt("tp_atr_mult", DEFAULT_RISK_SETTINGS["tp_atr_mult"], 0.5, 20.0)
    v["spread_pips"] = _float_opt("spread_pips", DEFAULT_RISK_SETTINGS["spread_pips"], 0.0, 20.0)
    v["commission_per_lot"] = _float_opt("commission_per_lot", DEFAULT_RISK_SETTINGS["commission_per_lot"], 0.0, 100.0)
    v["slippage_pips"] = _float_opt("slippage_pips", DEFAULT_RISK_SETTINGS["slippage_pips"], 0.0, 10.0)
    v["use_news_filter"] = bool(data.get("use_news_filter", True))
    return errors, v


def _extract_top_factors(bundle: dict, x_row: pd.DataFrame) -> list[dict]:
    """Mengambil kontribusi fitur teratas dari base_pipeline untuk transparansi keputusan."""
    base_pipe = bundle.get("base_pipeline")
    feature_cols = bundle.get("feature_cols", list(x_row.columns))
    if base_pipe is None:
        return []
    try:
        X_scaled = base_pipe[:-1].transform(x_row)[0]
        model = base_pipe.named_steps["model"]
        items = []
        if hasattr(model, "coef_"):
            coefs = model.coef_[0]
            for col, zval, coef in zip(feature_cols, X_scaled, coefs):
                contrib = float(zval * coef)
                items.append({
                    "feature": FEATURE_LABELS.get(col, col),
                    "contribution": round(contrib, 4),
                    "effect": "Mendorong Naik" if contrib >= 0 else "Mendorong Turun",
                })
        elif hasattr(model, "feature_importances_"):
            imps = model.feature_importances_
            for col, zval, imp in zip(feature_cols, X_scaled, imps):
                signed = float(imp * np.sign(zval if abs(zval) > 1e-6 else 1.0))
                items.append({
                    "feature": FEATURE_LABELS.get(col, col),
                    "contribution": round(signed, 4),
                    "effect": "Bobot Signifikan" if imp > 0.03 else "Bobot Ringan",
                })
        items.sort(key=lambda d: abs(d["contribution"]), reverse=True)
        return items[:5]
    except Exception:
        return []


def fetch_latest_bar(timeframe: str = "H4", refresh: bool = False) -> dict:
    """Mengambil candle terbaru (dan 24 bar terakhir) dari pipeline bersih 1h -> H4/D1."""
    tf = str(timeframe).upper()
    if tf not in {"H4", "D1"}:
        raise ValueError("Timeframe harus 'H4' atau 'D1'.")

    df, meta = load_timeframe_df(tf, refresh=refresh)
    if df.empty:
        raise ValueError(f"Data {tf} kosong.")

    feat_df = build_features(df, timeframe=tf)
    latest = feat_df.iloc[-1]
    recent_slice = feat_df.tail(24)
    recent_bars = [
        {
            "timestamp": r["Timestamp"].strftime("%Y-%m-%d %H:%M"),
            "open": round(float(r["Open"]), 5),
            "high": round(float(r["High"]), 5),
            "low": round(float(r["Low"]), 5),
            "close": round(float(r["Close"]), 5),
        }
        for _, r in recent_slice.iterrows()
    ]

    atr_val = float(latest["atr_14"]) if pd.notna(latest["atr_14"]) else float(latest["High"] - latest["Low"])
    rsi_val = float(latest["rsi_14"]) if pd.notna(latest["rsi_14"]) else 50.0
    return {
        "timeframe": tf,
        "timestamp": latest["Timestamp"].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "date": latest["Timestamp"].strftime("%Y-%m-%d"),
        "open": round(float(latest["Open"]), 5),
        "high": round(float(latest["High"]), 5),
        "low": round(float(latest["Low"]), 5),
        "close": round(float(latest["Close"]), 5),
        "bar_count_1h": int(latest["Bar_Count"]) if "Bar_Count" in latest else 1,
        "atr_pips": round(atr_val / PIP_SIZE, 1),
        "rsi_14": round(rsi_val, 1),
        "total_bars": int(len(feat_df)),
        "recent_bars": recent_bars,
        "refreshed": bool(meta.get("refreshed", False)),
        "note": meta.get("note", ""),
        "source": f"Yahoo Finance EURUSD=X (1h -> {tf} UTC)",
    }


# ============================ HALAMAN HTML (MULTI-PAGE) ============================

@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


@app.get("/")
def page_home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/trading")
def page_trading():
    return FileResponse(STATIC_DIR / "trading.html")


@app.get("/backtest")
def page_backtest():
    return FileResponse(STATIC_DIR / "backtest.html")


@app.get("/akademik")
def page_akademik():
    return FileResponse(STATIC_DIR / "akademik.html")


@app.get("/berita")
def page_berita():
    return FileResponse(STATIC_DIR / "berita.html")


# ============================ ENDPOINT TRADING WORKSTATION v3 ============================

@app.get("/api/health")
def api_health():
    metrics_v3 = load_v3_metrics()
    jb16_metrics = load_jb16_metrics()
    h4_ok = (MODELS_DIR / "model_v3_h4.joblib").exists()
    d1_ok = (MODELS_DIR / "model_v3_d1.joblib").exists()
    return {
        "status": "ok" if (h4_ok and d1_ok) else "degraded",
        "models_ready": {"v3_h4": h4_ok, "v3_d1": d1_ok, "academic_jb16": bool(jb16_metrics)},
        "default_risk": DEFAULT_RISK_SETTINGS,
        "broker_presets": BROKER_PRESETS,
        "metrics_summary": {
            tf: {
                "winner": info.get("winner_model"),
                "test_range": info.get("test_range"),
                "accuracy": info.get("test_metrics", {}).get("accuracy"),
                "majority_baseline": info.get("test_metrics", {}).get("majority_baseline"),
                "roc_auc": info.get("test_metrics", {}).get("roc_auc"),
                "price_bounds": info.get("price_bounds"),
            }
            for tf, info in metrics_v3.get("timeframes", {}).items()
        },
        "leakage_audit": metrics_v3.get("leakage_audit", {}),
    }


@app.get("/api/latest")
def api_latest(
    tf: str = Query("H4", pattern="^(H4|D1|h4|d1)$"),
    refresh: bool = Query(False),
):
    try:
        return fetch_latest_bar(timeframe=tf.upper(), refresh=refresh)
    except Exception as exc:
        return JSONResponse({"error": f"Gagal mengambil data {tf.upper()}: {exc}"}, status_code=503)


@app.post("/api/predict")
def api_predict(data: dict = Body(...)):
    errors, v = _validate_trading_input(data)
    if errors:
        return JSONResponse({"errors": errors}, status_code=422)

    tf = v["timeframe"]
    bundle = load_v3_bundle(tf)
    hist_df, _ = load_timeframe_df(tf, refresh=False)

    X_row, indicators = build_single_row_features(
        history_df=hist_df,
        timestamp_str=v["timestamp"],
        open_p=v["open"],
        high_p=v["high"],
        low_p=v["low"],
        close_p=v["close"],
        timeframe=tf,
    )

    p_up = float(bundle["calibrated_clf"].predict_proba(X_row)[:, 1][0])
    pred_ret = float(bundle["regressor"].predict(X_row)[0])
    pred_next_close = float(v["close"]) * (1.0 + pred_ret)

    price_min = float(bundle.get("price_min", 1.0))
    price_max = float(bundle.get("price_max", 1.3))
    out_of_range = bool(v["low"] < price_min or v["high"] > price_max)

    blackout = False
    blackout_reason = None
    if v["use_news_filter"]:
        blackout, blackout_reason = is_timestamp_blackout(v["ts_dt"])

    sig = evaluate_signal_3zone(
        p_up=p_up,
        threshold=v["threshold"],
        is_blackout=blackout,
        blackout_reason=blackout_reason,
        out_of_range=out_of_range,
    )

    plan = calculate_trade_plan(
        entry_price=v["close"],
        atr_14=indicators["atr_14"],
        decision=sig["decision"],
        balance=v["balance"],
        risk_pct=v["risk_pct"],
        sl_atr_mult=v["sl_atr_mult"],
        tp_atr_mult=v["tp_atr_mult"],
        spread_pips=v["spread_pips"],
        commission_per_lot=v["commission_per_lot"],
        slippage_pips=v["slippage_pips"],
        raw_bias=sig["raw_bias"],
    )

    return {
        "timeframe": tf,
        "timestamp": v["timestamp"],
        "winner_model": bundle.get("winner_name"),
        "signal": sig,
        "trade_plan": plan,
        "indicators": indicators,
        "pred_return_pct": round(pred_ret * 100.0, 4),
        "pred_next_close": round(pred_next_close, 5),
        "difference": round(pred_next_close - v["close"], 5),
        "out_of_range": out_of_range,
        "price_bounds": {"min": price_min, "max": price_max},
        "news_blackout": {"is_blackout": blackout, "reason": blackout_reason},
        "top_factors": _extract_top_factors(bundle, X_row),
    }


@app.post("/api/risk-calc")
def api_risk_calc(data: dict = Body(...)):
    errors = {}

    def _req(name: str, lo: float, hi: float, default: float | None = None) -> float:
        raw = data.get(name, default)
        if raw is None or str(raw).strip() == "":
            errors[name] = f"{name} wajib diisi."
            return 0.0
        try:
            val = float(str(raw).replace(",", "."))
            if not math.isfinite(val) or val < lo or val > hi:
                raise ValueError
            return val
        except Exception:
            errors[name] = f"{name} harus di antara {lo} dan {hi}."
            return 0.0

    entry = _req("entry", 0.5, 2.5)
    atr_pips = _req("atr_pips", 1.0, 500.0, 25.0)
    balance = _req("balance", 10.0, 10_000_000.0, DEFAULT_RISK_SETTINGS["balance"])
    risk_pct = _req("risk_pct", 0.1, 20.0, DEFAULT_RISK_SETTINGS["risk_pct"])
    sl_atr_mult = _req("sl_atr_mult", 0.3, 10.0, DEFAULT_RISK_SETTINGS["sl_atr_mult"])
    tp_atr_mult = _req("tp_atr_mult", 0.5, 20.0, DEFAULT_RISK_SETTINGS["tp_atr_mult"])
    spread_pips = _req("spread_pips", 0.0, 20.0, DEFAULT_RISK_SETTINGS["spread_pips"])
    commission_per_lot = _req("commission_per_lot", 0.0, 100.0, DEFAULT_RISK_SETTINGS["commission_per_lot"])
    slippage_pips = _req("slippage_pips", 0.0, 10.0, DEFAULT_RISK_SETTINGS["slippage_pips"])
    side = str(data.get("side", "BUY")).upper()
    if side not in {"BUY", "SELL"}:
        errors["side"] = "Arah posisi harus BUY atau SELL."

    if errors:
        return JSONResponse({"errors": errors}, status_code=422)

    return calculate_trade_plan(
        entry_price=entry,
        atr_14=atr_pips * PIP_SIZE,
        decision=side,
        balance=balance,
        risk_pct=risk_pct,
        sl_atr_mult=sl_atr_mult,
        tp_atr_mult=tp_atr_mult,
        spread_pips=spread_pips,
        commission_per_lot=commission_per_lot,
        slippage_pips=slippage_pips,
    )


@app.get("/api/backtest")
def api_backtest(
    tf: str = Query("H4", pattern="^(H4|D1|h4|d1)$"),
    balance: float = Query(1000.0, ge=50.0, le=10_000_000.0),
    risk_pct: float = Query(1.0, ge=0.1, le=20.0),
    spread_pips: float = Query(1.2, ge=0.0, le=20.0),
    commission_per_lot: float = Query(0.0, ge=0.0, le=100.0),
    slippage_pips: float = Query(0.2, ge=0.0, le=10.0),
    threshold: float = Query(0.53, ge=0.50, le=0.80),
    sl_atr_mult: float = Query(1.2, ge=0.3, le=10.0),
    tp_atr_mult: float = Query(2.0, ge=0.5, le=20.0),
    use_news_filter: bool = Query(True),
):
    try:
        return run_walkforward_backtest(
            timeframe=tf.upper(),
            balance=balance,
            risk_pct=risk_pct,
            spread_pips=spread_pips,
            commission_per_lot=commission_per_lot,
            slippage_pips=slippage_pips,
            threshold=threshold,
            sl_atr_mult=sl_atr_mult,
            tp_atr_mult=tp_atr_mult,
            use_news_filter=use_news_filter,
        )
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@app.get("/api/audit")
def api_audit():
    return load_v3_metrics()


@app.get("/api/news")
def api_news(
    reference_ts: str | None = Query(None),
    window_hours: float = Query(2.0, ge=0.5, le=24.0),
):
    try:
        return get_news_status(reference_ts=reference_ts, window_hours=window_hours)
    except Exception as exc:
        return JSONResponse({"error": f"Format tanggal tidak valid: {exc}"}, status_code=422)


@app.post("/api/news/analyze")
def api_news_analyze(data: dict = Body(...)):
    text = str(data.get("text", ""))
    provider = str(data.get("provider", "gemini")).lower()
    model = data.get("model")
    api_key = data.get("api_key")
    try:
        return analyze_news_sentiment(text=text, api_key=api_key, provider=provider, model=model)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)


# ============================ ENDPOINT ORIGINAL AKADEMIK (JB16) ============================

@app.get("/api/academic/info")
def api_academic_info():
    return {
        "metrics": load_jb16_metrics(),
        "module_mapping": RPL3504_MODULE_MAP,
        "samples": get_jb16_samples(8),
        "honest_audit_note": (
            "Dataset asli JB16 berasal dari feed 1d Yahoo Finance dengan 73,5% baris Close==Open "
            "dan korelasi midpoint +0,77–0,81. Akurasi 79,33% dipertahankan apa adanya sebagai bukti "
            "originalitas proyek RPL3504, sedangkan analisis trading nyata wajib menggunakan model v3 (1h -> H4/D1)."
        ),
    }


@app.post("/api/academic/predict")
def api_academic_predict(data: dict = Body(...)):
    status, payload = predict_jb16(data)
    return JSONResponse(payload, status_code=status)


# ============================ JURNAL PAPER TRADING (SQLITE + CSV + PDF) ============================

@app.get("/api/journal")
def api_journal_list():
    return list_journal_entries()


@app.post("/api/journal")
def api_journal_create(data: dict = Body(...)):
    try:
        item = add_journal_entry(data)
        return JSONResponse(item, status_code=201)
    except (ValueError, KeyError, TypeError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)


@app.patch("/api/journal/{entry_id}")
def api_journal_update(entry_id: int, data: dict = Body(...)):
    try:
        updated = update_journal_status(entry_id, str(data.get("status", "")))
        if not updated:
            return JSONResponse({"error": "Catatan jurnal tidak ditemukan."}, status_code=404)
        return updated
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)


@app.delete("/api/journal/{entry_id}")
def api_journal_delete(entry_id: int):
    if not delete_journal_entry(entry_id):
        return JSONResponse({"error": "Catatan jurnal tidak ditemukan."}, status_code=404)
    return {"deleted": True, "id": entry_id}


@app.delete("/api/journal")
def api_journal_clear():
    count = clear_journal_entries()
    return {"cleared": count}


@app.get("/api/journal/export/csv")
def api_journal_export_csv():
    csv_text = export_journal_csv()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="jurnal_paper_trading_eurusd.csv"'},
    )


@app.get("/api/journal/export/pdf")
def api_journal_export_pdf():
    pdf_bytes = export_journal_pdf()
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="laporan_jurnal_paper_trading_eurusd.pdf"'},
    )
