"""Lesson 9: the research dashboard. One Flask app over everything we built.

    python -m kxp.web            # http://127.0.0.1:5000

Read-mostly by design. The only button that changes anything ENGAGES the kill
switch. Turning it off, approving live orders and trading stay in the CLI,
where you have to type them on purpose.
"""
from __future__ import annotations

import secrets
from decimal import Decimal

from flask import Flask, abort, g, jsonify, redirect, render_template, request, session, url_for

from .. import db
from ..exec import ledger, risk


def create_app(database_url: str | None = None, copilot_runner=None) -> Flask:
    app = Flask(__name__)
    app.secret_key = secrets.token_hex(16)  # new per start: sessions only protect forms (CSRF)

    def conn():
        if "conn" not in g:
            g.conn = db.connect(database_url)
        return g.conn

    @app.teardown_appcontext
    def _close(_exc):
        c = g.pop("conn", None)
        if c is not None:
            c.close()

    @app.before_request
    def csrf():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
            abort(400, "bad CSRF token")

    @app.context_processor
    def common():
        killed, why = risk.kill_state(conn())
        return {"killed": killed, "kill_reason": why, "csrf": session.get("csrf")}

    @app.template_filter("money")
    def money(v):
        return "" if v is None else f"${Decimal(v):,.2f}"

    @app.template_filter("pct")
    def pct(v):
        return "" if v is None else f"{float(v) * 100:.1f}%"

    # ---- pages ---------------------------------------------------------------
    @app.get("/")
    def home():
        c = conn()
        stats = c.execute("""SELECT (SELECT count(*) FROM markets) AS markets,
                                    (SELECT count(*) FROM candles) AS candles,
                                    (SELECT count(*) FROM documents WHERE is_current) AS documents,
                                    (SELECT count(*) FROM model_runs) AS models,
                                    (SELECT count(*) FROM agent_runs) AS reports,
                                    (SELECT count(*) FROM arb_episodes) AS episodes""").fetchone()
        return render_template("home.html", stats=stats, opps=_opportunities(c, 10))

    @app.get("/markets")
    def markets():
        q = request.args.get("q", "").strip()
        rows = conn().execute(
            """SELECT m.ticker, m.title, m.status, m.result, m.close_time, p.model_prob, p.market_mid
               FROM markets m
               LEFT JOIN LATERAL (SELECT model_prob, market_mid FROM predictions
                                  WHERE ticker = m.ticker ORDER BY asof DESC LIMIT 1) p ON true
               WHERE %(q)s = '' OR m.ticker ILIKE %(like)s OR m.title ILIKE %(like)s
               ORDER BY m.close_time DESC NULLS LAST LIMIT 200""", {"q": q, "like": f"%{q}%"}).fetchall()
        return render_template("markets.html", rows=rows, q=q)

    @app.get("/opportunities")
    def opportunities():
        return render_template("opportunities.html", opps=_opportunities(conn(), 100),
                               episodes=conn().execute(
                                   """SELECT e.*, r.latency_ms FROM arb_episodes e JOIN arb_runs r USING (run_id)
                                      ORDER BY max_net_edge DESC LIMIT 50""").fetchall())

    @app.get("/reports")
    def reports():
        return render_template("reports.html", runs=conn().execute(
            """SELECT run_id, started_at, question, status, report->>'analysis_status' AS analysis,
                      report->>'recommendation' AS rec, (validation->>'passed')::bool AS passed,
                      input_tokens + output_tokens AS tokens FROM agent_runs ORDER BY started_at DESC LIMIT 100""").fetchall())

    @app.get("/reports/<run_id>")
    def report(run_id):
        c = conn()
        run = c.execute("SELECT * FROM agent_runs WHERE run_id=%s", (run_id,)).fetchone() or abort(404)
        steps = c.execute("SELECT * FROM agent_steps WHERE run_id=%s ORDER BY step", (run_id,)).fetchall()
        return render_template("report.html", run=run, steps=steps)

    @app.post("/ask")
    def ask():
        question = request.form.get("question", "").strip()[:500]
        if not question:
            return redirect(url_for("reports"))
        if copilot_runner is not None:
            res = copilot_runner(conn(), question)
        else:
            from ..agent.copilot import default_context, run
            res = run(question, default_context(conn()))
        return redirect(url_for("report", run_id=res["run_id"]))

    @app.get("/backtests")
    def backtests():
        c = conn()
        arb = c.execute(
            """SELECT r.run_id, r.source, r.latency_ms, r.created_at, count(e.id) AS episodes,
                      count(e.id) FILTER (WHERE e.duration_ms > r.latency_ms) AS catchable,
                      coalesce(sum(e.max_net_edge) FILTER (WHERE e.duration_ms > r.latency_ms), 0) AS catchable_edge,
                      percentile_cont(0.5) WITHIN GROUP (ORDER BY e.duration_ms) AS median_ms
               FROM arb_runs r LEFT JOIN arb_episodes e USING (run_id)
               GROUP BY r.run_id ORDER BY r.created_at DESC""").fetchall()
        models = c.execute("SELECT * FROM model_runs ORDER BY created_at DESC LIMIT 20").fetchall()
        return render_template("backtests.html", arb=arb, models=models)

    @app.get("/positions")
    def positions():
        mode = request.args.get("mode", "paper")
        if mode not in ("paper", "live"):
            abort(400)
        c = conn()
        pf = ledger.load(c, mode)
        orders = c.execute("SELECT * FROM orders WHERE mode=%s ORDER BY created_at DESC LIMIT 50", (mode,)).fetchall()
        return render_template("positions.html", pf=pf, mode=mode, orders=orders)

    @app.get("/risk")
    def risk_page():
        c = conn()
        return render_template("risk.html", limits=risk.Limits.load(),
                               events=c.execute("SELECT * FROM risk_events ORDER BY ts DESC LIMIT 100").fetchall())

    @app.post("/risk/kill")
    def kill():
        risk.set_kill(conn(), True, "engaged from dashboard: " + request.form.get("reason", "")[:200])
        return redirect(url_for("risk_page"))

    # ---- JSON API (same data, for scripts) -----------------------------------
    @app.get("/api/opportunities")
    def api_opps():
        return jsonify([{k: (str(v) if isinstance(v, Decimal) else v) for k, v in r.items()}
                        for r in _opportunities(conn(), 100)])

    @app.get("/api/positions/<mode>")
    def api_positions(mode):
        pf = ledger.load(conn(), mode)
        return jsonify({t: {"signed": str(p.signed), "cost_at_risk": str(p.cost_at_risk), "realized": str(p.realized)}
                        for t, p in pf.positions.items()})

    @app.get("/healthz")
    def health():
        conn().execute("SELECT 1")
        return {"ok": True}

    return app


def _opportunities(c, limit: int):
    """One ranked list from both engines. Arbitrage and statistical rows stay LABELLED
    differently: they are not the same kind of claim."""
    return c.execute(
        """WITH latest_model AS (
               SELECT model_id, (metrics->>'brier_skill_vs_market')::float8 AS skill
               FROM model_runs ORDER BY created_at DESC LIMIT 1),
           priced AS (
               -- executable edge AFTER the taker fee, like the arb rows' net_edge:
               -- fee per contract = ceil(mult x 0.07 x P x (1-P)) to the cent, P = the price you pay
               SELECT p.*, coalesce(s.taker_mult_milli, 1000) / 1000.0 AS mult
               FROM predictions p LEFT JOIN series s ON s.series_ticker = split_part(p.ticker, '-', 1)),
           stat AS (
               SELECT DISTINCT ON (p.ticker) 'statistical' AS type, p.ticker AS name, p.asof AS ts,
                      p.model_prob, p.market_mid,
                      greatest(p.model_prob - p.yes_ask
                                 - ceil(p.mult * 0.07 * p.yes_ask * (1 - p.yes_ask) * 100) / 100,
                               (1 - p.model_prob) - (1 - p.yes_bid)
                                 - ceil(p.mult * 0.07 * (1 - p.yes_bid) * p.yes_bid * 100) / 100) AS edge,
                      lm.skill > 0 AS trustworthy
               FROM priced p JOIN latest_model lm USING (model_id)
               ORDER BY p.ticker, p.asof DESC),
           arb AS (
               SELECT DISTINCT ON (event_ticker, kind) 'arbitrage' AS type, event_ticker || ' ' || kind AS name,
                      ts, NULL::numeric AS model_prob, NULL::numeric AS market_mid, net_edge AS edge,
                      verdict = 'VALID' AS trustworthy
               FROM arb_signals WHERE verdict <> 'REJECTED' ORDER BY event_ticker, kind, ts DESC)
           SELECT * FROM (SELECT * FROM stat WHERE edge > 0 UNION ALL SELECT * FROM arb) x
           ORDER BY trustworthy DESC, edge DESC LIMIT %s""", (limit,)).fetchall()
