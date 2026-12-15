# Lesson 8: Paper trading, risk limits and the kill switch

## What we build
| File | Job |
|---|---|
| `migrations/005_execution.sql` | `orders`, `fills`, `settlements`, `kill_switch`, `risk_events` |
| `py/kxp/exec/ledger.py` | Positions and P&L **rebuilt from fills**, with Kalshi-style YES/NO netting |
| `py/kxp/exec/risk.py` | The risk engine: per-order, per-market, portfolio and daily limits, plus two kill switches |
| `py/kxp/exec/broker.py` | Paper fills (immediate-or-cancel against a real order book), basket execution with legging control, gated live orders |
| `py/kxp/exec/live.py` | Signed Kalshi client: V2 order endpoint, positions |
| `py/kxp/exec/reconcile.py` | Our positions vs. the exchange's. A mismatch automatically engages the kill switch |
| `py/kxp/exec/cli.py` | `paper`, `basket`, `positions`, `settle`, `kill`, `live`, `approve`, `reconcile` |

## The safety chain (spec section 8)
```
idea (you / engine / model)
  └─► risk.check ── any limit broken? ─► REJECTED + risk_events row
        └─► paper: simulated fill            live: PENDING_APPROVAL
                                                └─► you run `approve`, type the ticker
                                                      └─► risk.check AGAIN + kill switch AGAIN
                                                            └─► KX_LIVE_TRADING=1 ? ─► Kalshi
reconcile (any time) ─► mismatch? ─► kill switch ON
```
The copilot from Lesson 7 is not in this chain at all. It can't create orders.

## What you learn
1. **Positions are derived, not stored.** We store fills (facts) and compute positions from them. A positions table can drift from the fills; a computation can't.
2. **Netting.** 1 YES + 1 NO of the same market is a guaranteed $1, so Kalshi pays it out at once. Our ledger does the same, so `signed` matches the exchange's `position_fp` (+ YES, − NO).
3. **The worst-case loss of a binary contract is what you paid.** That makes `cost_at_risk` an exact portfolio risk number. No volatility model is needed.
4. **IOC fills.** Immediate-or-cancel takes what crosses your limit right now and cancels the rest. That makes it simple to simulate honestly. Resting orders would need queue-position modelling, which is easy to get optimistic about.
5. **Legging risk** is the real danger of arbitrage. In the test, one leg fills 3 of 10, the other 10 of 10. The broker detects it, logs it, and sells the 7 extra back at a loss. A "guaranteed" profit only exists if every leg fills.
6. **Two kill switches.** A DB flag (CLI or automatic) *and* a file (`~/.kalshi/KILL`), because the switch must work even if the database is the thing that broke. `touch ~/.kalshi/KILL` stops everything instantly.
7. **Idempotency.** Every order has a unique `client_order_id`, and it's marked `sent` *before* the network call. If the program crashes mid-send, reconciliation catches the difference. A blind retry can't double-buy.
8. **Kalshi's V2 orders are YES-only.** `bid` = buy YES, `ask` = sell YES. "Buy NO at 0.62" is sent as "ask YES at 0.38". `live.to_v2` does that translation, and it's tested.

## Trade-offs
| Picked | Not picked | Why |
|---|---|---|
| IOC only | Resting (GTC) orders | Honest simulation, no stale orders to manage. Market-making is a separate project. |
| Fill against one book snapshot | Simulated latency / book replay | Lesson 4's `--latency-ms` covers timing for arb. The paper broker's job is correct accounting and risk. |
| Human approval for every live order | Automatic live trading | Spec: live is "separately gated" until validated. Automation is a config change later, not a redesign. |
| No naked selling | Allowing "sell YES" to open NO | Clearer intent: to be short YES you *buy NO*. Fewer ways to surprise yourself. |
| Limits in a JSON file | Hard-coded constants | Tighten limits without touching code. |
| Python for execution | C++ | Orders are rare (human-approved). Correctness and readability beat microseconds here. |

## Setup
```
cd ~/kalshi_lab/py && source .venv/bin/activate && pip install -r requirements.txt    # adds cryptography
mkdir -p ~/.kalshi && cat > ~/.kalshi/risk.json <<'JSON'
{"max_order_contracts": 50, "max_order_cost": 20, "max_position_contracts": 100,
 "max_total_at_risk": 200, "max_daily_spend": 100, "live_max_order_cost": 5}
JSON
```
For live (later, on purpose): put these in `~/.kalshi/env`: `KX_KEY_ID=...`, `KX_KEY_PATH=~/.kalshi/prod.pem`. Leave `KX_LIVE_TRADING` **unset** until you've paper-traded for a while.

## Build and run
```
python -m pytest -q                       # 28 tests
python -m kxp.exec.cli paper buy KXSOMETICKER yes 5 0.40
python -m kxp.exec.cli basket SOME-EVENT 5     # paper-executes the C++ engine's best basket, if any
python -m kxp.exec.cli positions
python -m kxp.exec.cli kill on "testing" && python -m kxp.exec.cli paper buy KXSOMETICKER yes 1 0.40   # rejected
python -m kxp.exec.cli kill off
```
Demo first for live: `KX_ENV=demo`, demo key, `KX_LIVE_TRADING=1`, then `live buy ...` → `approve ID` → `reconcile`. I couldn't reach Kalshi from here, so the live client is tested against a fake server that checks the V2 body. Do your first live order on demo.

## Questions
1. You hold 10 YES at 0.45 and buy 4 NO at 0.60. What's your position, and how much cash comes back immediately?
2. Why does `approve` re-run the risk check even though `submit` already did?
