# Lesson 1: Kalshi data foundation in C++

## What we're building
The bottom layer that everything else trusts:

| File | Job |
|---|---|
| `include/kx/fixed_point.hpp` | `Price`, `Qty`, `Money` as exact integers. No `double` touches money. |
| `include/kx/market.hpp` | Normalized `Market` struct. A missing quote is `std::nullopt`, never `0`. |
| `include/kx/order_book.hpp` | One market's book: bids per side, **derived** asks, walk-the-book cost, deltas. |
| `include/kx/kalshi_client.hpp` | libcurl REST client with cursor pagination and retry/backoff. |
| `apps/kx_scan.cpp` | CLI: pulls open markets, ranks by 24h volume, inspects one book. |
| `tests/` | 15 GoogleTest cases on fixture JSON, run under ASan + UBSan. No network needed. |

## What you'll learn
1. **Kalshi changed its data format since your old engine.** Prices are now dollar strings with up to **4 decimals** (`"0.4550"`), sub-cent ticks exist (down to $0.0001, per market `price_ranges`), and contract counts are fractional (`"35.50"`, fields end in `_fp`). Your old 99-slot cent array can't represent these books anymore.
2. **Fixed-point money.** `Price` = 1/10,000 dollar, `Qty` = 1/100 contract, so `Price x Qty` = 1/1,000,000 dollar, exact. The parser *refuses* a 5th decimal instead of rounding silently.
3. **Kalshi books only have bids.** Best YES ask = $1 − best NO bid. Read `OrderBook::best_ask`.
4. **A surprising consequence** (see test `YesAskPlusNoAskIsNeverBelowOneDollar`): inside one market, YES ask + NO ask = 2 − (YES bid + NO bid) ≥ $1 whenever the book is uncrossed. So "buy YES and NO for under $1" **cannot happen in a single market**. Real arbitrage lives *across* markets: multi-outcome events and implication pairs. That reshapes Lesson 2.
5. **"No quote" vs "zero"**: the markets endpoint reports a missing bid as `0.0000` and a missing ask as `1.0000`. We convert both to `nullopt`.
6. **Walk the book**: displayed best price is not what you pay. `cost_to_buy(Side::Yes, 50)` sums across levels and tells you if depth ran out.

## Trade-offs we picked (and what we didn't)

| Decision | Picked | Not picked | Why |
|---|---|---|---|
| Price storage | `int64` fixed-point, 4 dp | `double`; or `int` cents | `double` can't hold 0.1 exactly; cents can't hold sub-cent ticks. Cost: you must think about scale when multiplying. |
| Book storage | sorted `std::vector<Level>`, best at `back()` | 10,001-slot array (your old 99-slot idea scaled up); `std::map` | Books are shallow (tens of levels), so a contiguous vector is cache-friendly and inserts near the top shift almost nothing. A 10k array is O(1) update but ~160 KB per side of every book and finding the best bid becomes a scan. `std::map` is a heap allocation per level. We'll benchmark in Lesson 3 when deltas stream in. |
| HTTP | raw libcurl | cpr, Boost.Beast | libcurl is on every system and you'll see exactly what happens. Beast becomes worth it for the WebSocket in Lesson 3. |
| JSON | nlohmann/json | simdjson | Easy to read and debug. simdjson is faster, but REST parsing isn't our bottleneck. Revisit for the WebSocket hot path. |
| Language standard | C++20 | C++17 | `operator<=>` and `std::erase_if` keep the types short. GCC 11+, Clang 14+ and MSVC 2022 all support it. |
| Network vs logic | two libraries: `kx_core` (pure) and `kx_rest` | one blob | Tests run in under a second with no internet, and the same core will be fed by WebSocket later. |

## Setup (one time)

**Ubuntu / WSL (recommended on Windows):**
```bash
sudo apt update
sudo apt install -y build-essential cmake libcurl4-openssl-dev nlohmann-json3-dev libgtest-dev
```
**macOS:**
```bash
xcode-select --install
brew install cmake nlohmann-json googletest   # curl ships with macOS
```
If nlohmann-json or GoogleTest aren't installed, CMake downloads them automatically.

No Kalshi account is needed for this lesson: every endpoint used is public market data.
(You'll need an API key in Lesson 3 for the authenticated WebSocket. Create it at kalshi.com > Account > API Keys; it gives you a key ID and an RSA private key `.pem`. Make one on the demo site too: https://demo.kalshi.co)

## Build and run
```bash
cd kalshi_lab
cmake -S . -B build -DCMAKE_BUILD_TYPE=Debug -DKX_SANITIZE=ON
cmake --build build -j
ctest --test-dir build --output-on-failure      # 15 tests, offline

./build/kx_scan                       # live production market data
./build/kx_scan --demo                # demo environment
./build/kx_scan SOME-TICKER 50        # walk that book to buy 50 YES
```

## Try this (5 minutes, it's how the ideas stick)
1. Run `kx_scan` and count how many "open" markets have no quotes at all. That number is why we need liquidity filters.
2. Pick a ticker with a wide spread and run `kx_scan TICKER 100`. Compare the worst price with the best ask.
3. Add a test: `cost_to_buy(Side::No, ...)` on the fixture book, and work out the expected cost by hand first.
