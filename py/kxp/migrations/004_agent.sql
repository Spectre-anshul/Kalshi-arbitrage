-- Lesson 7: every copilot run is recorded step by step (observability + audit).
CREATE TABLE agent_runs (
    run_id        TEXT PRIMARY KEY,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ,
    question      TEXT NOT NULL,
    llm_model     TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'running',   -- running | done | failed | step_limit
    report        JSONB,                             -- the validated ResearchReport
    validation    JSONB,                             -- what the independent checker found
    input_tokens  INT NOT NULL DEFAULT 0,
    output_tokens INT NOT NULL DEFAULT 0,
    error         TEXT
);

CREATE TABLE agent_steps (
    id          BIGSERIAL PRIMARY KEY,
    run_id      TEXT NOT NULL REFERENCES agent_runs ON DELETE CASCADE,
    step        INT NOT NULL,
    kind        TEXT NOT NULL,          -- 'llm' | 'tool'
    name        TEXT,
    args        JSONB,
    output      JSONB,
    latency_ms  INT NOT NULL,
    input_tokens  INT,
    output_tokens INT
);
CREATE INDEX agent_steps_run ON agent_steps (run_id, step);
