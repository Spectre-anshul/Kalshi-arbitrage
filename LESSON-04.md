# Lesson 4: History, recording, replay and the backtester

## What we build
| Part | Language | Job |
|---|---|---|
| `kx_live_arb --record rec.jsonl` | C++ | Saves every raw WebSocket message with the time it arrived |
| `kx_replay rec.jsonl` | C++ | **Arbitrage backtester.** Re-runs a recording through the *same* `LiveBooks` + `ArbWatcher` code |
| `ArbWatcher` (`include/kx/arb_watcher.hpp`) | C++ | Shared brain of live and replay: signals + **episodes** |
| `py/kxp/migrations/001_market_data.sql` | SQL | PostgreSQL schema: series, events, markets, candles, arb runs |
| `py/kxp/collect.py` | Python | Downloads settled markets + candles for a series (training data for Lesson 5) |
| `py/kxp/load_arb.py` | Python | Loads replay/live output into Postgres and summarises it |

## What you learn
1. **Record raw, derive later.** We save Kalshi's exact text, not our parsed books. If we find a bug in `LiveBooks` next month, we fix it and replay old recordings. If we had saved only parsed books, the bug would be baked into our data forever.
2. **Same code live and in replay.** `ArbWatcher` never reads the clock: time is passed in. So a replay is deterministic, and a backtest tests the code you'll actually run.
3. **Episodes, not signals.** An arb "signal" is one moment. An **episode** is how long it stayed open. If episodes last 80 ms and your orders take 250 ms to arrive, the strategy is worth $0, however big the edge looks. `--latency-ms` answers that directly.
4. **Python for data, C++ for the hot path.** The order book and arb math run on every message, so they stay in C++. Collecting history, SQL, ML and AI happen once a minute or less, and Python's libraries win there.
5. **Migrations.** Schema changes are numbered `.sql` files that run once. You never edit one that already ran. You add a new one (Lessons 5 to 8 each add one).
6. **Upserts make jobs re-runnable.** `INSERT ... ON CONFLICT DO UPDATE` means a crashed or repeated collector run never duplicates rows.
7. **NUMERIC, never FLOAT, for money.** Postgres `NUMERIC(10,4)` is exact. Python reads it as `Decimal`.

## Trade-offs
| Picked | Not picked | Why |
|---|---|---|
| Raw messages in JSONL files | Every message straight into Postgres | Files are append-only, can't block the feed, and compress 10x with gzip. The DB holds derived, queryable data. |
| PostgreSQL | SQLite | The spec needs pgvector (Lesson 6) and concurrent writers (recorder + web app). SQLite would be simpler to start but we'd migrate later. |
| Candles from Kalshi (1 min / 1 hour / 1 day) | Recording every book ourselves for months | Candles exist for past markets *now*. Our recordings only start today. |
| apt-installed Postgres in WSL | Docker | One less tool to learn now. Docker comes in Lesson 9 for packaging. |
| psycopg 3 + raw SQL | An ORM (SQLAlchemy) | You see exactly what SQL runs. An ORM is worth it once there are dozens of tables. |
| Episode = "verdict not REJECTED" | Count only VALID | YES baskets are always NEEDS_REVIEW (exhaustiveness unknown). Filter by kind in SQL if you want only VALID. |

## Setup (new services)
**PostgreSQL** (database server):
```
sudo apt install -y postgresql
sudo service postgresql start          # WSL has no systemd by default: run this after each reboot
sudo -u postgres psql -c "CREATE ROLE kx LOGIN PASSWORD 'kx' CREATEDB;"
sudo -u postgres psql -c "CREATE DATABASE kalshi OWNER kx;"
sudo -u postgres psql -c "CREATE DATABASE kalshi_test OWNER kx;"
```
`kx`/`kx` is fine on your own machine, because Postgres only listens on localhost by default. Pick a real password before you expose it anywhere.

**Python virtual environment** (keeps this project's packages separate from the system's):
```
sudo apt install -y python3-venv
cd ~/kalshi_lab/py
python3 -m venv .venv
source .venv/bin/activate              # run this in every new terminal
pip install -r requirements.txt
```

## Build and test
```
cd ~/kalshi_lab
cmake --build build -j && ./build/kx_tests                 # 43 C++ tests
./build/kx_replay tests/fixtures/recording.jsonl --latency-ms 250
#  messages 12 | gaps 1 | signals 8 | episodes 2 | catchable at 250ms: 1 (sum of max net edge $2.840000)
cd py && python -m pytest -q                                # Python tests (need Postgres running)
python -m kxp.db                                            # create the tables in 'kalshi'
```

## Use it for real
```
# 1) training data for Lesson 5 (public data, no key). Pick series with many settled markets:
python -m kxp.collect --series KXHIGHNY KXHIGHCHI --period 60 --max-markets 300

# 2) record a live session, then backtest it
cd ~/kalshi_lab
./build/kx_live_arb --key-id ID --key ~/.kalshi/prod.pem --record data/rec1.jsonl --max-messages 50000 EVENT1 EVENT2
./build/kx_replay data/rec1.jsonl --signals data/sig1.jsonl --episodes data/ep1.jsonl --latency-ms 250
cd py && python -m kxp.load_arb --run-id rec1 --recording ../data/rec1.jsonl --latency-ms 250 \
    --signals ../data/sig1.jsonl --episodes ../data/ep1.jsonl
```
Then query it yourself:
```sql
-- psql postgresql://kx:kx@localhost/kalshi
SELECT kind, count(*), percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms) AS median_ms,
       max(max_net_edge) FROM arb_episodes GROUP BY kind;
```
Recording works on demo too (`--demo`, demo key). But demo order books are thin and not real, so use production market data (still read-only) for anything you want to learn from.

## Questions
1. Why does `kx_replay` treat a `connect` line as the end of every open episode?
2. An episode lasted 400 ms with $3 max edge, and your latency is 250 ms. Why might you *still* not capture $3?
