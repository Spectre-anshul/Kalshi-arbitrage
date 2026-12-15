-- Lesson 8: orders, fills, a kill switch and a risk log. Positions are NOT a
-- table: they are computed from fills, so they can never disagree with them.

CREATE TABLE orders (
    order_id         BIGSERIAL PRIMARY KEY,
    client_order_id  TEXT NOT NULL UNIQUE,          -- idempotency: a retry can't double-send
    mode             TEXT NOT NULL CHECK (mode IN ('paper', 'live')),
    ticker           TEXT NOT NULL,
    side             TEXT NOT NULL CHECK (side IN ('yes', 'no')),
    action           TEXT NOT NULL CHECK (action IN ('buy', 'sell')),
    qty              NUMERIC(14,2) NOT NULL CHECK (qty > 0),
    limit_price      NUMERIC(6,4) NOT NULL CHECK (limit_price > 0 AND limit_price < 1),
    tif              TEXT NOT NULL DEFAULT 'immediate_or_cancel',
    status           TEXT NOT NULL,   -- pending_approval | rejected | filled | partially_filled | cancelled | sent | error
    filled_qty       NUMERIC(14,2) NOT NULL DEFAULT 0,
    reason           TEXT,
    source           TEXT NOT NULL DEFAULT 'manual',  -- manual | basket | model
    basket_id        TEXT,
    exchange_order_id TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    approved_by      TEXT,
    approved_at      TIMESTAMPTZ
);

CREATE TABLE fills (
    fill_id    BIGSERIAL PRIMARY KEY,
    order_id   BIGINT NOT NULL REFERENCES orders,
    mode       TEXT NOT NULL,
    ticker     TEXT NOT NULL,
    side       TEXT NOT NULL,
    action     TEXT NOT NULL,
    qty        NUMERIC(14,2) NOT NULL,
    price      NUMERIC(6,4) NOT NULL,     -- price of the side traded (NO price for NO)
    fee        NUMERIC(10,4) NOT NULL,
    ts         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX fills_mode_ticker ON fills (mode, ticker);

CREATE TABLE settlements (
    mode      TEXT NOT NULL,
    ticker    TEXT NOT NULL,
    result    TEXT NOT NULL CHECK (result IN ('yes', 'no')),
    payout    NUMERIC(14,4) NOT NULL,
    ts        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (mode, ticker)
);

CREATE TABLE kill_switch (
    id       INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),   -- exactly one row
    engaged  BOOLEAN NOT NULL DEFAULT false,
    reason   TEXT,
    at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO kill_switch (id) VALUES (1);

CREATE TABLE risk_events (
    id      BIGSERIAL PRIMARY KEY,
    ts      TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind    TEXT NOT NULL,      -- 'rejected' | 'kill_switch' | 'reconcile_mismatch' | 'legging'
    detail  JSONB NOT NULL
);
