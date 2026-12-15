# Lesson 9: The research dashboard

## What we build
`py/kxp/web/`: one Flask app over everything from Lessons 1 to 8.

| Page | Shows | Comes from |
|---|---|---|
| Overview | Counts, "ask the copilot" box, top opportunities | all tables |
| Opportunities | Arbitrage and statistical candidates in **one ranked list, labelled differently**. Biggest backtest episodes, and whether they were catchable | `arb_signals`, `predictions`, `arb_episodes` |
| Markets | Search markets with the latest model vs. market probability | `markets`, `predictions` |
| AI reports | Every copilot run, its validated report, what the validator corrected, and the full step-by-step trace | `agent_runs`, `agent_steps` |
| Backtests | Arb runs (catchable edge at your latency) and models (skill vs. market, calibration table, P&L ± SE) | `arb_runs`, `model_runs` |
| Positions | Paper or live positions, P&L, recent orders and rejections | `fills`, `orders` (via the ledger) |
| Risk | Kill switch, limits, risk event log | `kill_switch`, `risk_events` |

Plus a JSON API (`/api/opportunities`, `/api/positions/paper`) and `/healthz`.

## What you learn
1. **A dashboard is a thin layer.** Every page is one or two SQL queries over tables that earlier lessons fill. No business logic lives in the web app. If a number is wrong, it's wrong in the engine, and the tests there catch it.
2. **Don't mix kinds of claims.** "Arbitrage" (guaranteed if filled) and "statistical" (right on average) sit in one list but carry different labels and trust flags. A model with no skill vs. the market is shown as "model has no skill" instead of being hidden.
3. **Asymmetric controls.** The UI can *engage* the kill switch with one click, but can't turn it off, approve live orders, or trade. Stopping should be easy; risk-taking should be deliberate and happen in the terminal.
4. **CSRF.** Every form carries a secret token from your session, so another website can't make your browser press "Stop all trading" (or anything else) for you.
5. **Bind to 127.0.0.1.** The app only listens on your own machine. Exposing it would need login, HTTPS and more. That's out of scope on purpose.
6. **Server-rendered HTML.** Jinja templates and one CSS file. No JavaScript build step, nothing to break.

## Trade-offs
| Picked | Not picked | Why |
|---|---|---|
| Flask + Jinja | React SPA + API | The spec named Flask. One language, no build tooling, and every page is still easy to read. Add a JS front end later using the same JSON API if you want live updates. |
| Copilot runs inside the request | Background job queue | Simple. The page waits 10 to 60 s. A queue (RQ/Celery) is the upgrade once several people use it. |
| Tables first, no charts | A charting library | Every number is exact and copyable. The calibration table is the reliability chart in table form. Charts are a good next exercise. |
| Optional docker-compose | Required Docker | Your apt setup already works. Compose is there for a clean machine or for sharing the project. |

## Setup
```
cd ~/kalshi_lab/py && source .venv/bin/activate && pip install -r requirements.txt   # adds flask
```
**Docker (optional, new service):** install Docker Desktop for Windows with WSL integration enabled, then `docker compose up -d db` from `~/kalshi_lab`. If you already run Postgres from apt on port 5432, stop it first (`sudo service postgresql stop`), or change the compose port. I couldn't run Docker here, so treat the compose file as untested.

## Build and run
```
python -m pytest -q          # 33 tests, all lessons
python -m kxp.web            # open http://127.0.0.1:5000 in your Windows browser (WSL forwards localhost)
```
To see it full of data quickly: `python -m kxp.ml.synth && python -m kxp.ml.train`, load Lesson 4's fixture with `load_arb`, place a couple of paper trades, and ask the copilot one question.

## Questions
1. Why can the dashboard engage the kill switch but not release it?
2. The Opportunities page shows a statistical row with edge 0.09 and "model has no skill". Should you trade it? Why is it shown at all?

## Where to go next
• Live updating: a small JS poller on `/api/opportunities`, or server-sent events fed by `kx_live_arb --json`.
• Scale the live feed: async Beast with many subscriptions in one process (Lesson 3 trade-off).
• Logical arbitrage (spec B.3): implication pairs like "above 4.50% ⇒ above 4.25%". The C++ basket engine already supports them; you need a relationship finder.
• Better features per category (weather forecasts for KXHIGH*, CPI nowcasts for KXCPI) in `features.py`.
