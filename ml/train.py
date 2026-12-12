import json
import os
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from xgboost import XGBRegressor

# Paths (relative to repo root)
DATA_PATH = "data/retail_price.csv"
MODEL_DIR = "backend/models"
MODEL_PATH = os.path.join(MODEL_DIR, "elasticity_model.pkl")
METRICS_PATH = os.path.join(MODEL_DIR, "metrics.json")

FEATURES = [
    "price_to_avg_comp",
    "price_to_min_comp",
    "price_to_max_comp",
    "product_score",
    "holiday",
]


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    comp_cols = ["comp_1", "comp_2", "comp_3"]

    # Calculate market benchmarks
    df["avg_comp"] = df[comp_cols].mean(axis=1)
    df["min_comp"] = df[comp_cols].min(axis=1)
    df["max_comp"] = df[comp_cols].max(axis=1)

    # Scale-invariant relative price ratios
    df["price_to_avg_comp"] = df["unit_price"] / df["avg_comp"].replace(0, np.nan)
    df["price_to_min_comp"] = df["unit_price"] / df["min_comp"].replace(0, np.nan)
    df["price_to_max_comp"] = df["unit_price"] / df["max_comp"].replace(0, np.nan)

    # Clean any inf/nan rows
    df = df.replace([np.inf, -np.inf], np.nan).dropna(subset=FEATURES + ["qty"])
    return df


def train():
    print("Loading dataset...")
    df = pd.read_csv(DATA_PATH)

    # Sort chronologically to prevent time-series data leakage
    df["month_year_dt"] = pd.to_datetime(df["month_year"], format="%d-%m-%Y")
    df = df.sort_values("month_year_dt").reset_index(drop=True)

    df = engineer_features(df)

    # 80/20 chronological split
    split_idx = int(len(df) * 0.8)
    train_df = df.iloc[:split_idx]
    test_df = df.iloc[split_idx:]

    X_train, y_train = train_df[FEATURES], train_df["qty"]
    X_test, y_test = test_df[FEATURES], test_df["qty"]

    # Enforce downward-sloping demand: higher relative price -> lower or equal qty
    monotone_constraints = {
        "price_to_avg_comp": -1,
        "price_to_min_comp": -1,
        "price_to_max_comp": -1,
        "product_score": 1,
        "holiday": 0,
    }

    model = XGBRegressor(
        n_estimators=150,
        learning_rate=0.05,
        max_depth=4,
        subsample=0.8,
        colsample_bytree=0.8,
        monotone_constraints=monotone_constraints,
        random_state=42,
    )

    print("Training XGBRegressor with monotonicity constraints...")
    model.fit(X_train, y_train)

    # Evaluate on holdout test set
    preds = np.maximum(0, model.predict(X_test))
    metrics = {
        "rmse": round(float(np.sqrt(mean_squared_error(y_test, preds))), 3),
        "mae": round(float(mean_absolute_error(y_test, preds)), 3),
        "r2": round(float(r2_score(y_test, preds)), 3),
        "train_rows": len(X_train),
        "test_rows": len(X_test),
        "features": FEATURES,
    }

    os.makedirs(MODEL_DIR, exist_ok=True)
    joblib.dump(model, MODEL_PATH)
    with open(METRICS_PATH, "w") as f:
        json.dump(metrics, f, indent=2)

    print(f"Model saved to {MODEL_PATH}")
    print(f"Evaluation Metrics: {json.dumps(metrics, indent=2)}")


if __name__ == "__main__":
    train()