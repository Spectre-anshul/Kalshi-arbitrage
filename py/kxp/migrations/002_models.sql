-- Lesson 5: trained models and their predictions.
CREATE TABLE model_runs (
    model_id     TEXT PRIMARY KEY,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    algo         TEXT NOT NULL,            -- 'logreg' | 'xgboost'
    calibration  TEXT NOT NULL,            -- 'none' | 'isotonic' | 'sigmoid'
    features     JSONB NOT NULL,           -- exact feature list, in order
    params       JSONB NOT NULL,
    train_until  TIMESTAMPTZ NOT NULL,     -- markets closing after this were never seen in training
    metrics      JSONB NOT NULL,           -- test-set metrics vs the market baseline
    path         TEXT NOT NULL             -- where the model file lives
);

CREATE TABLE predictions (
    id           BIGSERIAL PRIMARY KEY,
    model_id     TEXT NOT NULL REFERENCES model_runs ON DELETE CASCADE,
    ticker       TEXT NOT NULL,
    asof         TIMESTAMPTZ NOT NULL,
    model_prob   NUMERIC(6,4) NOT NULL,
    market_mid   NUMERIC(6,4),
    yes_ask      NUMERIC(6,4),
    yes_bid      NUMERIC(6,4),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX predictions_ticker_asof ON predictions (ticker, asof DESC);
