"""
train_v3.py — Pelatihan, seleksi Walk-Forward CV, kalibrasi probabilitas, dan audit data EUR/USD v3 (H4 & D1).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    f1_score,
    log_loss,
    mean_absolute_error,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC
from sklearn.model_selection import TimeSeriesSplit

from app.data_pipeline import (
    ROOT,
    audit_data_quality,
    aggregate_ohlc,
    refresh_h1_cache,
    save_timeframe_datasets,
)
from app.features import build_features, get_feature_cols

MODELS_DIR = ROOT / "models"


def _make_clf_pipeline(estimator) -> Pipeline:
    return Pipeline([
        ("impute", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
        ("model", estimator),
    ])


def _make_reg_pipeline(alpha: float = 20.0) -> Pipeline:
    return Pipeline([
        ("impute", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
        ("model", Ridge(alpha=alpha)),
    ])


def _candidate_estimators() -> dict[str, object]:
    return {
        "LogisticRegression(C=0.2)": LogisticRegression(C=0.2, max_iter=1000, solver="liblinear", random_state=42),
        "LogisticRegression(C=1.0)": LogisticRegression(C=1.0, max_iter=1000, solver="liblinear", random_state=42),
        "SVC(linear, C=0.1)": SVC(kernel="linear", C=0.1, probability=True, random_state=42),
        "RandomForest(depth=4)": RandomForestClassifier(
            n_estimators=200, max_depth=4, min_samples_leaf=15, random_state=42
        ),
        "HistGradientBoosting(depth=3)": HistGradientBoostingClassifier(
            max_depth=3, learning_rate=0.05, min_samples_leaf=20, max_iter=120, random_state=42
        ),
    }


def _evaluate_thresholds(y_true: np.ndarray, p_up: np.ndarray) -> list[dict]:
    rows = []
    n = len(y_true)
    for thr in [0.50, 0.52, 0.53, 0.55, 0.58, 0.60]:
        buy_mask = p_up >= thr
        sell_mask = p_up <= (1.0 - thr)
        trade_mask = buy_mask | sell_mask
        trades = int(trade_mask.sum())
        if trades > 0:
            preds = np.where(buy_mask[trade_mask], 1, 0)
            win_rate = round(float((preds == y_true[trade_mask]).mean()), 4)
        else:
            win_rate = None
        rows.append({
            "threshold": thr,
            "trades": trades,
            "coverage_pct": round(trades / n * 100.0, 2) if n else 0.0,
            "win_rate": win_rate,
        })
    return rows


def _calibration_buckets(y_true: np.ndarray, p_up: np.ndarray) -> list[dict]:
    bins = [(0.0, 0.45, "< 0.45"), (0.45, 0.50, "0.45 - 0.50"), (0.50, 0.55, "0.50 - 0.55"), (0.55, 1.01, ">= 0.55")]
    out = []
    for lo, hi, label in bins:
        mask = (p_up >= lo) & (p_up < hi)
        cnt = int(mask.sum())
        out.append({
            "bucket": label,
            "count": cnt,
            "avg_pred_p_up": round(float(p_up[mask].mean()), 4) if cnt else None,
            "actual_up_rate": round(float(y_true[mask].mean()), 4) if cnt else None,
        })
    return out


def train_for_timeframe(df_tf: pd.DataFrame, timeframe: str) -> dict:
    """Melatih model v3 bebas kebocoran untuk satu timeframe (H4 atau D1)."""
    tf = timeframe.upper()
    feat_df = build_features(df_tf, timeframe=tf)
    feat_df["target_next_close"] = feat_df["Close"].shift(-1)
    feat_df["target_next_ret"] = (feat_df["Close"].shift(-1) - feat_df["Close"]) / feat_df["Close"]
    feat_df["target_up"] = (feat_df["Close"].shift(-1) > feat_df["Close"]).astype(float)

    feature_cols = get_feature_cols(tf)
    clean = feat_df.dropna(subset=feature_cols + ["target_next_ret", "target_up", "atr_14"]).copy().reset_index(drop=True)

    n = len(clean)
    split_idx = int(n * 0.80)
    train_df = clean.iloc[:split_idx].copy().reset_index(drop=True)
    test_df = clean.iloc[split_idx:].copy().reset_index(drop=True)

    X_train = train_df[feature_cols]
    y_train_clf = train_df["target_up"].astype(int).values
    y_train_reg = train_df["target_next_ret"].values

    X_test = test_df[feature_cols]
    y_test_clf = test_df["target_up"].astype(int).values
    y_test_reg = test_df["target_next_ret"].values

    tscv = TimeSeriesSplit(n_splits=5)
    candidates = _candidate_estimators()
    candidate_results = []

    for name, est in candidates.items():
        fold_acc, fold_auc, fold_ll = [], [], []
        for tr_i, val_i in tscv.split(X_train):
            pipe = _make_clf_pipeline(est)
            pipe.fit(X_train.iloc[tr_i], y_train_clf[tr_i])
            proba = pipe.predict_proba(X_train.iloc[val_i])[:, 1]
            pred = (proba >= 0.5).astype(int)
            fold_acc.append(accuracy_score(y_train_clf[val_i], pred))
            try:
                fold_auc.append(roc_auc_score(y_train_clf[val_i], proba))
            except ValueError:
                fold_auc.append(0.5)
            fold_ll.append(log_loss(y_train_clf[val_i], proba, labels=[0, 1]))

        candidate_results.append({
            "name": name,
            "cv_accuracy": round(float(np.mean(fold_acc)), 4),
            "cv_roc_auc": round(float(np.mean(fold_auc)), 4),
            "cv_log_loss": round(float(np.mean(fold_ll)), 4),
        })

    # Pilih kandidat berdasarkan ROC-AUC CV tertinggi (daya pisah sinyal), log-loss sebagai tie-breaker
    candidate_results.sort(key=lambda r: (-r["cv_roc_auc"], r["cv_log_loss"]))
    winner_name = candidate_results[0]["name"]
    winner_est = _candidate_estimators()[winner_name]

    # Kalibrasi kronologis murni: 80% awal data latih untuk fit base model, 20% akhir data latih untuk Platt scaling
    calib_split = int(len(X_train) * 0.80)
    base_pipe = _make_clf_pipeline(winner_est)
    base_pipe.fit(X_train.iloc[:calib_split], y_train_clf[:calib_split])

    calibrated_clf = CalibratedClassifierCV(base_pipe, method="sigmoid", cv="prefit")
    calibrated_clf.fit(X_train.iloc[calib_split:], y_train_clf[calib_split:])

    # Juga latih pembanding regresi return stasioner (Ridge)
    reg_alpha = 20.0
    reg_pipe = _make_reg_pipeline(alpha=reg_alpha)
    reg_pipe.fit(X_train, y_train_reg)

    # Evaluasi pada 20% Out-of-Sample Test Set
    test_proba = calibrated_clf.predict_proba(X_test)[:, 1]
    test_pred_clf = (test_proba >= 0.5).astype(int)
    majority_class = int(np.bincount(y_train_clf).argmax())
    majority_baseline = float((y_test_clf == majority_class).mean())

    try:
        test_auc = float(roc_auc_score(y_test_clf, test_proba))
    except ValueError:
        test_auc = 0.5

    test_pred_ret = reg_pipe.predict(X_test)
    pred_close = test_df["Close"].values * (1.0 + test_pred_ret)
    actual_close = test_df["target_next_close"].values
    close_today = test_df["Close"].values

    mae_ret = float(mean_absolute_error(y_test_reg, test_pred_ret))
    mae_ret_zero = float(mean_absolute_error(y_test_reg, np.zeros_like(y_test_reg)))
    mae_close = float(mean_absolute_error(actual_close, pred_close))
    mae_close_rw = float(mean_absolute_error(actual_close, close_today))

    # Simpan bundle joblib
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    bundle_path = MODELS_DIR / f"model_v3_{tf.lower()}.joblib"
    bundle = {
        "timeframe": tf,
        "feature_cols": feature_cols,
        "winner_name": winner_name,
        "base_pipeline": base_pipe,
        "calibrated_clf": calibrated_clf,
        "regressor": reg_pipe,
        "price_min": round(float(clean["Low"].min()), 6),
        "price_max": round(float(clean["High"].max()), 6),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    joblib.dump(bundle, bundle_path)

    return {
        "timeframe": tf,
        "total_clean_rows": int(n),
        "train_rows": int(len(train_df)),
        "test_rows": int(len(test_df)),
        "train_range": f"{train_df['Timestamp'].iloc[0].strftime('%Y-%m-%d')} s.d. {train_df['Timestamp'].iloc[-1].strftime('%Y-%m-%d')}",
        "test_range": f"{test_df['Timestamp'].iloc[0].strftime('%Y-%m-%d')} s.d. {test_df['Timestamp'].iloc[-1].strftime('%Y-%m-%d')}",
        "price_bounds": {"min": round(float(clean["Low"].min()), 5), "max": round(float(clean["High"].max()), 5)},
        "winner_model": winner_name,
        "candidates": candidate_results,
        "test_metrics": {
            "accuracy": round(float(accuracy_score(y_test_clf, test_pred_clf)), 4),
            "majority_baseline": round(majority_baseline, 4),
            "f1_macro": round(float(f1_score(y_test_clf, test_pred_clf, average="macro", zero_division=0)), 4),
            "roc_auc": round(test_auc, 4),
            "log_loss": round(float(log_loss(y_test_clf, test_proba, labels=[0, 1])), 4),
            "brier_score": round(float(brier_score_loss(y_test_clf, test_proba)), 4),
            "return_mae": round(mae_ret, 6),
            "return_zero_baseline_mae": round(mae_ret_zero, 6),
            "implied_close_mae": round(mae_close, 5),
            "random_walk_close_mae": round(mae_close_rw, 5),
        },
        "threshold_analysis": _evaluate_thresholds(y_test_clf, test_proba),
        "calibration_buckets": _calibration_buckets(y_test_clf, test_proba),
        "bundle_file": bundle_path.name,
    }


def main():
    h1_df, refreshed, note = refresh_h1_cache(force_full=False)
    print(f"1H Cache: {len(h1_df)} baris | refreshed={refreshed} | {note}")
    paths = save_timeframe_datasets(h1_df)
    print("Dataset tersimpan:", {k: str(v) for k, v in paths.items()})

    h4_df = aggregate_ohlc(h1_df, "H4")
    d1_df = aggregate_ohlc(h1_df, "D1")

    legacy_path = ROOT / "data/eurusd_model.csv"
    legacy_audit = audit_data_quality(pd.read_csv(legacy_path), "Yahoo 1d Lama (v1/v2)") if legacy_path.exists() else {}
    h4_audit = audit_data_quality(h4_df, "Agregasi 1h -> H4 (v3)")
    d1_audit = audit_data_quality(d1_df, "Agregasi 1h -> D1 (v3)")

    print("\n=== AUDIT KEJUJURAN DATA ===")
    for item in (legacy_audit, h4_audit, d1_audit):
        if item:
            print(f"- {item['name']}: rows={item['rows']} | Close==Open={item['close_eq_open_pct']}% | trivial={item['trivial_rule_acc']} | mid_corr={item['mid_next_corr']} | leakage={item['leakage_detected']}")

    res_h4 = train_for_timeframe(h4_df, "H4")
    res_d1 = train_for_timeframe(d1_df, "D1")

    metrics_payload = {
        "version": "v3",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_source": "Yahoo Finance EURUSD=X (1h aggregated strictly to H4 & D1 UTC)",
        "leakage_audit": {
            "legacy_daily": legacy_audit,
            "v3_h4": h4_audit,
            "v3_d1": d1_audit,
        },
        "timeframes": {
            "H4": res_h4,
            "D1": res_d1,
        },
    }

    metrics_path = MODELS_DIR / "metrics_v3.json"
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(metrics_payload, f, indent=2, ensure_ascii=False)

    print("\n=== RINGKASAN HASIL MODEL v3 (OUT-OF-SAMPLE JUJUR) ===")
    for tf, info in metrics_payload["timeframes"].items():
        tm = info["test_metrics"]
        print(
            f"[{tf}] Winner={info['winner_model']} | Acc={tm['accuracy']} (Base={tm['majority_baseline']}) | "
            f"AUC={tm['roc_auc']} | LogLoss={tm['log_loss']} | Implied MAE={tm['implied_close_mae']} (RW={tm['random_walk_close_mae']})"
        )


if __name__ == "__main__":
    main()
