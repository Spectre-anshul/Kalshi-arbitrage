# Lesson 2: Cross-market arbitrage engine (fees + depth)

Lesson 1 notes are in `LESSON-01.md`.

## What we're building
An engine that answers: **"If I buy this basket of contracts right now, do I make money in every possible outcome, after fees, at a real size?"**

| File | Job |
|---|---|
| `include/kx/fees.hpp` | Kalshi's fee formula, exact, always rounded **up**. |
| `include/kx/event.hpp` | Events (groups of markets) and the `mutually_exclusive` flag. Series fee multipliers. |
| `include/kx/basket.hpp` | **The engine.** One function, `evaluate()`, handles all 3 arbitrage types. |
| `apps/kx_arb.cpp` | Scanner: cheap screen on all events, then deep check on the few that pass. |
| `tests/test_fees.cpp`, `test_basket.cpp`, `test_event.cpp` | 16 new tests (31 total). |

## The big idea: everything is a "basket"
Buy the same amount `q` of several legs. Work out the **minimum** number of legs that pay $1, whatever happens.

```
guaranteed payout = min_payout x q
net edge          = payout - (what you pay walking the asks) - fees
```

| Arbitrage | Legs | Why it always pays | min_payout |
|---|---|---|---|
| **YES basket** | YES on every outcome of an event | exactly one outcome wins | 1 |
| **NO basket** | NO on all n outcomes | at most one wins, so at least n-1 NOs pay | n-1 |
| **Implication** | YES on B, NO on A, where A implies B | if A happens, B also happens (YES B pays); if A doesn't happen, NO A pays | 1 |

Example of an implication: A = "Fed rate above 4.50%", B = "above 4.25%". A can't be true without B, so the price of A must be ≤ the price of B. If the market prices them the other way, buy YES B and NO A.

## What you'll learn
1. **Mutually exclusive ≠ exhaustive.** Kalshi's `mutually_exclusive: true` promises *at most one* outcome wins. It does **not** promise one *will*. If the event has no "Other" outcome and nothing listed happens, a YES basket pays **$0**. That's why:
   - NO baskets only need exclusivity, so the engine marks them **VALID**.
   - YES baskets also need exhaustiveness, which the API doesn't tell us, so they come out **NEEDS_REVIEW** until someone reads the rules. (Later, the AI copilot will do this by reading `rules_primary`. A great example of where an LLM actually helps.)
2. **Fees are quadratic in price:** `0.07 × C × P × (1−P)`. That's 1.75¢ per contract at 50¢ but only 0.63¢ at 10¢, so the same gross edge is worth much more in cheap or expensive contracts than in 50/50 ones. Each series can have a multiplier (fetched from `/series/{ticker}`).
3. **Rounding eats small trades.** Kalshi rounds fees **up**, and retail accounts round to the whole cent per order. Buying 1 contract at 33¢ costs a 1.5¢ fee, rounded up to 2¢. Test `FeesCanKillASmallEdge` shows a basket with 1¢ of gross edge per unit that loses money after fees.
4. **Optimal size comes from walking all books together.** The engine adds up "one more unit at each leg's current price". While that's below the payout, it keeps buying. Every time a leg runs out at its current price, that's a candidate size. It prices each candidate exactly with fees and keeps the best.
5. **Screen cheap, validate expensive.** `/events?with_nested_markets=true` gives top-of-book for hundreds of events in one call. Only the ones that look close get their full order books fetched (1 API call per market).

## Trade-offs

| Decision | Picked | Not picked | Why |
|---|---|---|---|
| Arbitrage types | one generic basket engine | separate code per type | One tested function instead of three. New types (ladders, cross-event) only need a new `BasketSpec`. |
| Fee rounding | per fill to $0.0001, then per order to $0.01 | exact replica of Kalshi's accumulator/rebate logic | We overestimate fees by at most ~1¢ per leg. For arbitrage, pessimistic is the safe side. |
| 128-bit math in fees | `__int128` | `double`; `long double` | Exact and fast on GCC/Clang. MSVC doesn't have it, which is fine for WSL. |
| Sizing | evaluate every level boundary | binary search; fixed size | Books have few levels, so trying all boundaries is cheap and always finds the best. |
| Fees assumed | taker | maker (resting orders) | Arb needs every leg filled now. Resting orders risk filling one leg and not the others ("legging risk"). |
| Scan data | REST snapshots | live WebSocket | Prices move between our calls, so a REST "arb" may already be gone. Lesson 3 fixes this with a live feed. |

## What the engine still does NOT do (on purpose, for now)
- **Auto-detect implication pairs.** The engine can *evaluate* them (see test `ImplicationPair`), but finding them needs strike parsing (`floor_strike`, `strike_type`). That's next.
- **Execution risk.** Between your first and last leg filling, prices can move. We'll model it in the paper-trading lesson.

## Setup (nothing new to install)
Same tools as Lesson 1. No API key yet.

## Get the new code into WSL
Download `kalshi_lab_lesson02.tar.gz` from the thread, then in your WSL terminal:
```
cd ~
mv kalshi_lab kalshi_lab_lesson01_backup
cp /mnt/c/Users/*/Downloads/kalshi_lab_lesson02.tar.gz .
tar xzf kalshi_lab_lesson02.tar.gz
cd kalshi_lab
```
(Line 2 keeps your Lesson 1 folder as a backup, so nothing is lost.)

## Build and run
```
cmake -S . -B build -DCMAKE_BUILD_TYPE=Debug -DKX_SANITIZE=ON
cmake --build build -j
ctest --test-dir build --output-on-failure
./build/kx_arb
./build/kx_arb --pages 20 --near 0.03
```
`--pages 20` scans more events. `--near 0.03` also deep-checks baskets within 3¢ of breaking even, so you can see *why* near-misses fail.

**Expect to find almost nothing that's VALID.** Kalshi is watched by many bots, and real arbitrage is rare and short-lived. The learning is in the near-misses: read their `x` reason lines and see whether depth or fees killed them.

## Try this
1. In `test_basket.cpp`, change the fee test's prices from 0.49/0.50 to 0.04/0.95 (still 99¢ total). Does it become profitable? Why? (Hint: P × (1−P).)
2. Run `./build/kx_arb --near 0.05` and pick one NEEDS_REVIEW result. Open the event on kalshi.com and decide yourself: is it exhaustive?
