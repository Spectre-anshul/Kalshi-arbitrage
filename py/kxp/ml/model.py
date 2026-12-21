"""The saved model's classes, plus the post-processing every prediction goes through.

These classes live in their own module ON PURPOSE. pickle/joblib record a class by
its module path. If they were defined in train.py, running `python -m kxp.ml.train`
would save them as `__main__.Calibrated`, and `python -m kxp.ml.predict` (a different
__main__) could not load the file.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression


def _logit(p):
    p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


class Platt:
    """Sigmoid calibration: p = sigmoid(a * logit(raw) + b). Only 2 numbers to learn,
    so it is safe on a few hundred validation rows (isotonic needs thousands)."""

    def fit(self, raw, y):
        self.lr = LogisticRegression(max_iter=1000).fit(_logit(raw).reshape(-1, 1), y)
        return self

    def predict(self, raw):
        return self.lr.predict_proba(_logit(np.asarray(raw)).reshape(-1, 1))[:, 1]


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


def normalize_exclusive(p, groups, exclusive) -> np.ndarray:
    """Make probabilities of mutually exclusive outcomes add up to 1.

    The model scores each bracket of an event on its own, so nothing forces
    P(40-41F) + P(42-43F) + ... = 1. On real KXHIGH data the raw sum was 0.68-0.85:
    every bracket looked overpriced, so every "edge" said "buy NO".

    p:         probability per row
    groups:    group key per row (rows that are outcomes of ONE event at ONE moment)
    exclusive: True where the row's event is mutually exclusive; other rows are untouched.
    Rows of an exclusive group are divided by the group's sum. Brackets the model could
    not score (no usable quote) are absent from the group: they were near 0 in practice.
    """
    p = np.asarray(p, float).copy()
    df = pd.DataFrame({"p": p, "g": list(groups), "x": np.asarray(exclusive, bool)})
    m = df["x"].to_numpy()
    if m.any():
        sums = df[m].groupby("g")["p"].transform("sum").to_numpy()
        p[m] = np.clip(df["p"].to_numpy()[m] / sums, 0.001, 0.999)
    return p
