"""Training & TimeSeriesSplit comparison with technical + lag features."""
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import yfinance as yf
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import accuracy_score, f1_score, mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import TimeSeriesSplit, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.svm import SVC

NUM_COLS = [
    "Open", "High", "Low", "Close", "High_Low_Range",
    "Close_Lag1", "Close_Lag2", "Return_Lag1",
    "MA5", "MA20", "Volatility_5", "RSI_14",
]
CAT_COLS = ["Day_of_Week"]


def add_features(df_raw: pd.DataFrame) -> pd.DataFrame:
    df = df_raw.copy()
    df["Date"] = pd.to_datetime(df["Date"]).dt.tz_localize(None)
    df = df[["Date", "Open", "High", "Low", "Close"]].sort_values("Date").reset_index(drop=True)
    mask = (
        (df["High"] >= df[["Open", "Close"]].max(axis=1))
        & (df["Low"] <= df[["Open", "Close"]].min(axis=1))
        & (df["High"] > df["Low"])
    )
    df = df[mask].copy().reset_index(drop=True)
    df["Day_of_Week"] = df["Date"].dt.day_name()
    df["High_Low_Range"] = df["High"] - df["Low"]
    df["Close_Lag1"] = df["Close"].shift(1)
    df["Close_Lag2"] = df["Close"].shift(2)
    df["Return_Lag1"] = (df["Close"] - df["Close"].shift(1)) / df["Close"].shift(1)
    df["MA5"] = df["Close"].rolling(5).mean()
    df["MA20"] = df["Close"].rolling(20).mean()
    df["Volatility_5"] = df["Close"].rolling(5).std()
    delta = df["Close"].diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    df["RSI_14"] = 100 - (100 / (1 + rs))
    return df


def build_pre():
    return ColumnTransformer([
        ("num", Pipeline([("imputer", SimpleImputer(strategy="median")), ("scaler", StandardScaler())]), NUM_COLS),
        ("cat", Pipeline([("imputer", SimpleImputer(strategy="most_frequent")), ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False))]), CAT_COLS),
    ])


def main():
    root = Path(__file__).resolve().parent
    raw = yf.Ticker("EURUSD=X").history(start="2022-12-01", end="2026-12-15", interval="1d").reset_index()
    raw["Date"] = pd.to_datetime(raw["Date"]).dt.tz_localize(None)
    raw = raw[["Date", "Open", "High", "Low", "Close"]]
    raw.to_csv(root / "data" / "eurusd_model.csv", index=False)

    df = add_features(raw)
    df["target_harga"] = df["Close"].shift(-1)
    df["target_arah"] = (df["Close"].shift(-1) > df["Close"]).astype(int)
    df = df.dropna().copy().reset_index(drop=True)

    X = df[NUM_COLS + CAT_COLS]
    y_reg, y_clf = df["target_harga"], df["target_arah"]
    X_train, X_test, yr_train, yr_test, yc_train, yc_test = train_test_split(X, y_reg, y_clf, test_size=0.20, shuffle=False)
    tscv = TimeSeriesSplit(n_splits=5)

    print(f"Clean rows: {len(df)} | Train: {len(X_train)} | Test: {len(X_test)} ({df.iloc[len(X_train)]['Date'].date()} to {df.iloc[-1]['Date'].date()})")
    print(f"Low min: {df['Low'].min():.4f}, High max: {df['High'].max():.4f}")

    reg_candidates = [
        ("Ridge(0.1)", Ridge(alpha=0.1)),
        ("Ridge(1.0)", Ridge(alpha=1.0)),
        ("RandomForest", RandomForestRegressor(n_estimators=150, max_depth=8, random_state=42)),
        ("HistGradientBoosting", HistGradientBoostingRegressor(max_depth=4, learning_rate=0.05, random_state=42)),
    ]
    best_reg, best_reg_cv = None, float("inf")
    reg_results = []
    for name, mod in reg_candidates:
        maes = []
        for tr, va in tscv.split(X_train):
            p = Pipeline([("preprocess", build_pre()), ("model", mod)]).fit(X_train.iloc[tr], yr_train.iloc[tr])
            maes.append(mean_absolute_error(yr_train.iloc[va], p.predict(X_train.iloc[va])))
        cv_mae = float(np.mean(maes))
        full = Pipeline([("preprocess", build_pre()), ("model", mod)]).fit(X_train, yr_train)
        pred = full.predict(X_test)
        t_mae = float(mean_absolute_error(yr_test, pred))
        t_rmse = float(np.sqrt(mean_squared_error(yr_test, pred)))
        t_r2 = float(r2_score(yr_test, pred))
        reg_results.append((name, cv_mae, t_mae, t_rmse, t_r2))
        print(f"REG {name:20s} | CV MAE: {cv_mae:.5f} | Test MAE: {t_mae:.5f} | RMSE: {t_rmse:.5f} | R2: {t_r2:.4f}")
        if cv_mae < best_reg_cv:
            best_reg_cv = cv_mae
            best_reg = (name, full, t_mae, t_rmse, t_r2)

    base_mae = float(mean_absolute_error(yr_test, X_test["Close"]))
    print(f"REG Baseline (Close t)   | Test MAE: {base_mae:.5f}")

    clf_candidates = [
        ("SVM_linear(0.1)", SVC(kernel="linear", C=0.1, probability=True, random_state=42)),
        ("LogisticRegression", LogisticRegression(C=0.5, max_iter=1000, random_state=42)),
        ("RandomForest", RandomForestClassifier(n_estimators=150, max_depth=6, random_state=42)),
        ("HistGradientBoosting", HistGradientBoostingClassifier(max_depth=4, learning_rate=0.05, random_state=42)),
    ]
    best_clf, best_clf_cv = None, -1.0
    for name, mod in clf_candidates:
        accs = []
        for tr, va in tscv.split(X_train):
            p = Pipeline([("preprocess", build_pre()), ("model", mod)]).fit(X_train.iloc[tr], yc_train.iloc[tr])
            accs.append(accuracy_score(yc_train.iloc[va], p.predict(X_train.iloc[va])))
        cv_acc = float(np.mean(accs))
        full = Pipeline([("preprocess", build_pre()), ("model", mod)]).fit(X_train, yc_train)
        pred = full.predict(X_test)
        t_acc = float(accuracy_score(yc_test, pred))
        t_f1 = float(f1_score(yc_test, pred, average="macro"))
        print(f"CLF {name:20s} | CV Acc: {cv_acc:.4f} | Test Acc: {t_acc:.4f} | F1: {t_f1:.4f}")
        if cv_acc > best_clf_cv:
            best_clf_cv = cv_acc
            best_clf = (name, full, t_acc, t_f1)

    maj_acc = float(max(yc_test.mean(), 1 - yc_test.mean()))
    print(f"CLF Majority baseline    | Test Acc: {maj_acc:.4f}")

    joblib.dump(best_reg[1], root / "models" / "model_regresi.joblib")
    joblib.dump(best_clf[1], root / "models" / "model_klasifikasi.joblib")
    summary = {
        "best_reg": {"name": best_reg[0], "cv_mae": round(best_reg_cv, 5), "test_mae": round(best_reg[2], 5), "test_rmse": round(best_reg[3], 5), "test_r2": round(best_reg[4], 4), "baseline_mae": round(base_mae, 5)},
        "best_clf": {"name": best_clf[0], "cv_acc": round(best_clf_cv, 4), "test_acc": round(best_clf[2], 4), "test_f1": round(best_clf[3], 4), "baseline_acc": round(maj_acc, 4)},
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
        "total_clean_rows": int(len(df)),
    }
    (root / "models" / "metrics_v2.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("Saved best models:", best_reg[0], "&", best_clf[0])


if __name__ == "__main__":
    main()
