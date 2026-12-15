# Lesson 3: Live order books over WebSocket

Steps 1 to 4 were small standalone files in `~/kalshi_learn`. Step 5 moves them into the real project.

| File | Job | Came from |
|---|---|---|
| `include/kx/auth.hpp`, `src/auth.cpp` | `Signer`: loads the .pem, builds the 3 `KALSHI-ACCESS-*` headers | Step 2 |
| `include/kx/kalshi_ws.hpp`, `src/kalshi_ws.cpp` | `KalshiWs`: TCP + TLS + signed handshake, subscribe, read | Step 3 |
| `include/kx/live_books.hpp`, `src/live_books.cpp` | `LiveBooks`: many markets, snapshot + delta, gap detection | Steps 1 and 4 |
| `apps/kx_live_arb.cpp` | Watches one event live and re-runs `evaluate()` on every change | new |
| `tests/test_live_books.cpp`, `tests/test_auth.cpp` | 9 new tests (40 total) | new |

## New ideas in Step 5
1. **`seq` is per subscription, not per market.** Subscribe to 5 markets at once and they share one counter. If one message is lost, we can't tell which book it belonged to, so all 5 become untrusted. That's why `LiveBooks` breaks everything on a gap.
2. **Only evaluate when every book is in sync.** A basket that has 4 live legs and 1 missing leg would look like free money.
3. **Print only when the answer changes.** Each delta re-runs `evaluate()`, but we print only if the verdict, top-of-book cost, size or net edge changed. Otherwise a busy market floods the screen.
4. **Pure core, thin network layer.** `LiveBooks` takes text and has no sockets, so the tests feed it recorded messages. `KalshiWs` is the only file that talks to the network.
5. **Pimpl (`struct Impl`).** `kalshi_ws.hpp` hides every Boost type behind a pointer. Files that include it compile fast and don't need Boost headers.

## Trade-offs
| Picked | Not picked | Why |
|---|---|---|
| One subscription for all legs of an event | One subscription per market | Fewer messages to manage. The cost is that one gap resets every leg, which is fine for 2 to 10 legs. |
| Reconnect on a gap | `update_subscription` + `get_snapshot` | Reconnecting always works. The faster fix is a future upgrade once we've measured how often gaps happen. |
| Blocking `read()` on one thread | Async Beast with many connections | One event per process is easy to follow. Watching hundreds of events comes later, in Lesson 4's recorder. |
| Recompute the whole basket per delta | Incremental (only the changed leg) | `evaluate()` takes microseconds for small events. Optimising it now would just add bugs. |

## Setup
```
sudo apt install -y libboost-dev libssl-dev
```

## Build and test
```
cd ~/kalshi_lab
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
./build/kx_tests                 # 40 tests, no network needed
```

## Run it live (demo)
```
./build/kx_scan --demo | head -40          # find a mutually exclusive EVENT ticker
./build/kx_live_arb --demo --key-id YOUR_KEY_ID --key ~/.kalshi/demo.pem EVENT_TICKER
./build/kx_live_arb --demo --key-id ... --key ... EVENT_TICKER --json   # one JSON line per change (used by Lesson 4)
```
Example of what it prints:
```
[REJECTED] yes_basket  top-of-book 1.0400  size 0.00  net $0.000000   (after change in KX...-B)
[VALID] no_basket  top-of-book 2.9600  size 12.00  net $0.180000   (after change in KX...-C)
```
