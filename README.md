# kalshi_lab: a Kalshi mispricing, arbitrage and AI research platform

Built lesson by lesson. Each `LESSON-NN.md` has: what we build, what you learn, trade-offs, setup, build/run, questions.

| Lesson | Topic | Main code |
|---|---|---|
| [1](LESSON-01.md) | REST client, fixed-point prices, order book | C++ `kx_core`, `kx_scan` |
| [2](LESSON-02.md) | Fees, depth, basket arbitrage engine | C++ `basket.cpp`, `kx_arb` |
| [3](LESSON-03.md) | Signed WebSocket, live books, live arb watcher | C++ `LiveBooks`, `KalshiWs`, `kx_live_arb` |
| [4](LESSON-04.md) | Postgres, recording, replay backtester, history collector | `kx_replay`, `py/kxp/collect.py` |
| [5](LESSON-05.md) | Fair-probability models vs. the market | `py/kxp/ml/` |
| [6](LESSON-06.md) | RAG: pgvector, hybrid search, provenance | `py/kxp/rag/` |
| [7](LESSON-07.md) | AI research copilot: tools, structured reports, validation, evals | `py/kxp/agent/`, `kx_event_arb` |
| [8](LESSON-08.md) | Paper broker, risk engine, kill switch, gated live orders | `py/kxp/exec/` |
| [9](LESSON-09.md) | Research dashboard | `py/kxp/web/` |

## Quick start
```
sudo apt install -y build-essential cmake libcurl4-openssl-dev nlohmann-json3-dev libgtest-dev \
                    libboost-dev libssl-dev postgresql postgresql-16-pgvector python3-venv
cmake -S . -B build && cmake --build build -j && ./build/kx_tests
# database setup: LESSON-04.md and LESSON-06.md (or docker compose up -d db)
cd py && python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
python -m pytest -q && python -m kxp.web
```

## Architecture
```
Kalshi REST + WebSocket
   │
   ├─ C++ (hot path): order books, live feed, basket arbitrage, recorder, replay
   │     kx_scan · kx_arb · kx_live_arb · kx_replay · kx_event_arb
   │
   └─ Python (everything slower): Postgres, history, ML, RAG, copilot, paper/live execution, dashboard
         kxp.collect · kxp.ml · kxp.rag · kxp.agent · kxp.exec · kxp.web
```
Safety: the AI copilot is read-only. Orders go through the risk engine, and live orders also need human approval, `KX_LIVE_TRADING=1`, and both kill switches off.
