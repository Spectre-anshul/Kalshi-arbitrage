-- Lesson 4: market reference data + price history + arbitrage backtests.
-- Money is NUMERIC (exact decimal), never FLOAT. Same rule as the C++ side.

CREATE TABLE series (
    series_ticker     TEXT PRIMARY KEY,
    title             TEXT,
    category          TEXT,
    taker_mult_milli  INT NOT NULL DEFAULT 1000,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE events (
    event_ticker        TEXT PRIMARY KEY,
    series_ticker       TEXT REFERENCES series,
    title               TEXT,
    mutually_exclusive  BOOLEAN,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE markets (
    ticker            TEXT PRIMARY KEY,
    event_ticker      TEXT,             -- not a FK: we may see a market before its event
    series_ticker     TEXT,
    title             TEXT,
    status            TEXT,
    result            TEXT,             -- 'yes' | 'no' | 'scalar' | '' (unsettled)
    open_time         TIMESTAMPTZ,
    close_time        TIMESTAMPTZ,
    settlement_ts     TIMESTAMPTZ,
    rules_primary     TEXT,
    rules_secondary   TEXT,
    raw               JSONB NOT NULL,   -- the full API object: never lose a field
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX markets_series_idx ON markets (series_ticker);
CREATE INDEX markets_result_idx ON markets (result) WHERE result IN ('yes', 'no');

-- One row per market per period. Prices in dollars, 4 decimals.
CREATE TABLE candles (
    ticker          TEXT NOT NULL REFERENCES markets,
    period_min      INT NOT NULL,          -- 1, 60 or 1440
    end_ts          TIMESTAMPTZ NOT NULL,
    yes_bid_close   NUMERIC(10,4),
    yes_ask_close   NUMERIC(10,4),
    price_close     NUMERIC(10,4),         -- last trade; NULL if no trade in the period
    volume          NUMERIC(14,2),
    open_interest   NUMERIC(14,2),
    PRIMARY KEY (ticker, period_min, end_ts)
);

-- Arbitrage backtests (output of kx_replay) and live runs (kx_live_arb --json).
CREATE TABLE arb_runs (
    run_id      TEXT PRIMARY KEY,
    source      TEXT NOT NULL CHECK (source IN ('live', 'replay')),
    recording   TEXT,
    latency_ms  INT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE arb_signals (
    id            BIGSERIAL PRIMARY KEY,
    run_id        TEXT NOT NULL REFERENCES arb_runs ON DELETE CASCADE,
    ts            TIMESTAMPTZ NOT NULL,
    event_ticker  TEXT NOT NULL,
    kind          TEXT NOT NULL,
    verdict       TEXT NOT NULL,
    top_cost      NUMERIC(10,4),
    qty           NUMERIC(14,2),
    net_edge      NUMERIC(14,6),
    trigger       TEXT
);
CREATE INDEX arb_signals_run_ts ON arb_signals (run_id, ts);

CREATE TABLE arb_episodes (
    id             BIGSERIAL PRIMARY KEY,
    run_id         TEXT NOT NULL REFERENCES arb_runs ON DELETE CASCADE,
    event_ticker   TEXT NOT NULL,
    kind           TEXT NOT NULL,
    start_ts       TIMESTAMPTZ NOT NULL,
    end_ts         TIMESTAMPTZ NOT NULL,
    duration_ms    BIGINT NOT NULL,
    max_net_edge   NUMERIC(14,6) NOT NULL,
    qty_at_max     NUMERIC(14,2) NOT NULL,
    updates        INT NOT NULL
);
