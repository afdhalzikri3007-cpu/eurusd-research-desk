"""
academic.py — Pelestarian 100% Prototipe Akademik RPL3504 (JB16_Integrasi_Web).
Memuat model asli SVC(linear, C=0.1) & Ridge(alpha=0.1) serta pemetaan modul PDF.
"""
from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from app.data_pipeline import ROOT

JB16_DIR = ROOT / "models/academic_jb16"
JB16_CLF = joblib.load(JB16_DIR / "model_klasifikasi_jb16.joblib")
JB16_REG = joblib.load(JB16_DIR / "model_regresi_jb16.joblib")
JB16_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
JB16_FEATURE_COLS = [
    "Open", "High", "Low", "Close",
    "Daily_Change", "High_Low_Range", "Daily_Return", "Close_Position",
    "Day_of_Week",
]

RPL3504_MODULE_MAP = [
    {
        "jobsheet": "JS04 — Preprocessing Data",
        "penerapan": "Pembersihan missing value, imputasi median numerik, penskalaan StandardScaler, dan OneHotEncoder untuk Day_of_Week.",
    },
    {
        "jobsheet": "JS08 — Linear Regression",
        "penerapan": "Regresi prediksi harga Close t+1 menggunakan fitur OHLC dan fitur turunan harian.",
    },
    {
        "jobsheet": "JS11 — Evaluasi & Validasi",
        "penerapan": "Evaluasi MAE, RMSE, R², Accuracy, Precision, Recall, F1-Macro, ROC-AUC, serta pemisahan train/test.",
    },
    {
        "jobsheet": "JS12 — Regularisasi (Ridge)",
        "penerapan": "Model Ridge(alpha=0.1) untuk mencegah overfitting multikolinearitas antara Open, High, Low, dan Close.",
    },
    {
        "jobsheet": "JS16 — Integrasi Model ke Web",
        "penerapan": "Serialisasi .joblib (scikit-learn 1.5.2), validasi input, fungsi inference, dan antarmuka web FastAPI.",
    },
]


def load_jb16_metrics() -> dict:
    path = JB16_DIR / "jb16_model_metrics.json"
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def validate_jb16_input(data: dict) -> tuple[dict, dict]:
    errors, v = {}, {}
    try:
        day = date.fromisoformat(str(data.get("date", "")))
        v["day"] = JB16_DAYS[day.weekday()]
    except ValueError:
        errors["date"] = "Tanggal wajib diisi (format YYYY-MM-DD)."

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
            errors[key] = f"{label} harus bernilai positif (> 0)."
            continue
        v[key] = val

    if not any(k in errors for k in ("open", "high", "low", "close")):
        o, h, l, c = v["open"], v["high"], v["low"], v["close"]
        if h < l:
            errors["high"] = "Nilai High tidak boleh lebih kecil dari Low."
        elif h < max(o, c):
            errors["high"] = "Nilai High tidak boleh di bawah Open atau Close."
        elif l > min(o, c):
            errors["low"] = "Nilai Low tidak boleh di atas Open atau Close."

    return errors, v


def build_jb16_features(o: float, h: float, l: float, c: float, day_name: str) -> pd.DataFrame:
    """Rumus fitur turunan 100% identik dengan JB16_Integrasi_Web/inference.py."""
    hl_range = h - l
    daily_change = c - o
    daily_return = (c - o) / o
    close_pos = ((c - l) / hl_range) if hl_range > 0 else 0.5
    return pd.DataFrame([{
        "Open": float(o),
        "High": float(h),
        "Low": float(l),
        "Close": float(c),
        "Daily_Change": float(daily_change),
        "High_Low_Range": float(hl_range),
        "Daily_Return": float(daily_return),
        "Close_Position": float(close_pos),
        "Day_of_Week": str(day_name),
    }])[JB16_FEATURE_COLS]


def predict_jb16(data: dict) -> tuple[int, dict]:
    errors, v = validate_jb16_input(data)
    if errors:
        return 422, {"errors": errors}

    X = build_jb16_features(v["open"], v["high"], v["low"], v["close"], v["day"])
    pred_harga = float(JB16_REG.predict(X)[0])
    pred_arah = int(JB16_CLF.predict(X)[0])
    proba = JB16_CLF.predict_proba(X)[0]
    prob_turun = float(proba[0])
    prob_naik = float(proba[1])
    close_now = float(v["close"])
    diff = pred_harga - close_now

    row = X.iloc[0]
    return 200, {
        "mode": "academic_jb16_original",
        "direction": "Naik" if pred_arah == 1 else "Turun",
        "kode_arah": pred_arah,
        "prob_naik": round(prob_naik, 4),
        "prob_turun": round(prob_turun, 4),
        "next_close": round(pred_harga, 5),
        "difference": round(diff, 5),
        "conflict": (pred_arah == 1) != (pred_harga > close_now),
        "derived_features": {
            "Daily_Change": round(float(row["Daily_Change"]), 6),
            "High_Low_Range": round(float(row["High_Low_Range"]), 6),
            "Daily_Return": round(float(row["Daily_Return"]), 6),
            "Close_Position": round(float(row["Close_Position"]), 4),
            "Day_of_Week": str(row["Day_of_Week"]),
        },
        "academic_note": (
            "Hasil berasal langsung dari model original RPL3504 (JB16: SVC linear C=0.1 & Ridge alpha=0.1). "
            "Hanya untuk demonstrasi akademik; gunakan halaman Workstation Trading v3 untuk analisis bebas kebocoran."
        ),
    }


def get_jb16_samples(limit: int = 8) -> list[dict]:
    csv_path = ROOT / "data/eurusd_jb16.csv"
    if not csv_path.exists():
        return []
    df = pd.read_csv(csv_path)
    if df.empty:
        return []
    tail = df.tail(limit).iloc[::-1]
    samples = []
    for _, r in tail.iterrows():
        samples.append({
            "date": str(r["Date"])[:10],
            "open": round(float(r["Open"]), 6),
            "high": round(float(r["High"]), 6),
            "low": round(float(r["Low"]), 6),
            "close": round(float(r["Close"]), 6),
        })
    return samples
