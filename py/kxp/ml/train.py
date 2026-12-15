"""Train, calibrate and evaluate fair-probability models. Saves the winner.

    python -m kxp.ml.train --period 60                 # all series in the DB
    python -m kxp.ml.train --series KXHIGHNY --algo xgboost

Pipeline:  dataset -> time split (train | valid | test)
           fit on TRAIN -> calibrate on VALID -> judge ONCE on TEST
Never tune anything on TEST. It is your stand-in for the future.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib

import joblib
import numpy as np
import pandas as pd
import psycopg
from psycopg.types.json import Jsonb
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from .. import db
from . import dataset, metrics
from .features import FEATURES

MODEL_DIR = pathlib.Path(__file__).resolve().parents[2] / "models"


class Platt:
    """Sigmoid calibration: p = sigmoid(a * logit(raw) + b). Only 2 numbers to learn,
    so it is safe on a few hundred validation rows (isotonic needs thousands)."""

    def fit(self, raw, y):
        self.lr = LogisticRegression(max_iter=1000).fit(_logit(raw).reshape(-1, 1), y)
        return self

    def predict(self, raw):
        return self.lr.predict_proba(_logit(np.asarray(raw)).reshape(-1, 1))[:, 1]


def _logit(p):
    p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


class Calibrated:
    """A fitted model + a calibrator that maps its raw scores to honest probabilities."""

    def __init__(self, algo: str, model, calibrator, features: list[str]):
        self.algo, self.model, self.calibrator, self.features = algo, model, calibrator, features

    def raw(self, X: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(X[self.features].to_numpy(float))[:, 1]

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        p = self.raw(X)
        if self.calibrator is not None:
            p = self.calibrator.predict(p)
        return np.clip(p, 0.001, 0.999)


def make_model(algo: str, seed: int = 0):
    if algo == "logreg":
        # Scaling matters for linear models: features have very different units.
        return make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))
    if algo == "xgboost":
        # Shallow trees + small learning rate: we have hundreds-thousands of rows, not millions.
        return XGBClassifier(n_estimators=300, max_depth=3, learning_rate=0.05, subsample=0.8,
                             colsample_bytree=0.8, min_child_weight=5, reg_lambda=1.0,
                             eval_metric="logloss", random_state=seed)
    raise ValueError(algo)


MIN_MARKETS_TO_CALIBRATE = 500


def fit(df: pd.DataFrame, algo: str, calibration: str = "auto"):
    train, valid, test = dataset.time_split(df)
    if calibration == "auto":
        # A calibrator learned from a few hundred markets mostly learns NOISE
        # (e.g. "YES won 42% of the time this month"). Only calibrate with enough data.
        calibration = "sigmoid" if valid["ticker"].nunique() >= MIN_MARKETS_TO_CALIBRATE else "none"
    if min(len(train), len(valid), len(test)) == 0 or train["y"].nunique() < 2:
        raise ValueError(f"not enough data: train={len(train)} valid={len(valid)} test={len(test)}")
    model = make_model(algo)
    model.fit(train[FEATURES].to_numpy(float), train["y"].to_numpy())
    cm = Calibrated(algo, model, None, FEATURES)
    if calibration == "sigmoid":
        cm.calibrator = Platt().fit(cm.raw(valid), valid["y"].to_numpy())
    elif calibration == "isotonic":
        iso = IsotonicRegression(out_of_bounds="clip", y_min=0.001, y_max=0.999)
        iso.fit(cm.raw(valid), valid["y"].to_numpy())
        cm.calibrator = iso
    p = cm.predict(test)
    rep = metrics.report(p, test["y"], test["mid"], test["_bid"], test["_ask"])
    rep["sizes"] = {"train": len(train), "valid": len(valid), "test": len(test)}
    rep["calibration"] = calibration
    rep["calibration_table"] = metrics.calibration_table(p, test["y"])
    return cm, rep, train


def save(conn: psycopg.Connection, cm: Calibrated, rep: dict, train: pd.DataFrame, calibration: str) -> str:
    MODEL_DIR.mkdir(exist_ok=True)
    model_id = f"{cm.algo}-{dt.datetime.now(dt.timezone.utc):%Y%m%d-%H%M%S}"
    path = MODEL_DIR / f"{model_id}.joblib"
    joblib.dump(cm, path)
    conn.execute(
        """INSERT INTO model_runs (model_id, algo, calibration, features, params, train_until, metrics, path)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (model_id, cm.algo, calibration, Jsonb(cm.features), Jsonb({"repr": repr(cm.model)[:500]}),
         train["close_time"].max(), Jsonb(rep), str(path)))
    conn.commit()
    return model_id


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", type=int, default=60)
    ap.add_argument("--series", nargs="*")
    ap.add_argument("--algo", choices=["logreg", "xgboost", "both"], default="both")
    ap.add_argument("--calibration", choices=["auto", "none", "sigmoid", "isotonic"], default="auto")
    a = ap.parse_args()
    with db.connect() as conn:
        db.migrate(conn)
        df = dataset.build(conn, a.period)
        if a.series:
            df = df[df["series"].isin(a.series)]
        print(f"dataset: {len(df)} rows from {df['ticker'].nunique() if len(df) else 0} markets")
        best = None
        for algo in (["logreg", "xgboost"] if a.algo == "both" else [a.algo]):
            cm, rep, train = fit(df, algo, a.calibration)
            m, k = rep["model"], rep["market"]
            print(f"\n{algo:8s} test n={rep['n']}  brier {m['brier']:.4f} (market {k['brier']:.4f})  "
                  f"logloss {m['log_loss']:.4f} (market {k['log_loss']:.4f})  ECE {m['ece']:.3f}")
            print(f"         calibration: {rep['calibration']}")
            print(f"         skill vs market {rep['brier_skill_vs_market']:+.2%}   trading: {json.dumps(rep['trading'])}")
            if best is None or m["brier"] < best[1]["model"]["brier"]:
                best = (cm, rep, train)
        model_id = save(conn, best[0], best[1], best[2], best[1]["calibration"])
        print(f"\nsaved best model: {model_id}")
        if best[1]["brier_skill_vs_market"] <= 0:
            print("WARNING: the model does NOT beat the market price. Treat its 'edges' as noise.")


if __name__ == "__main__":
    main()
