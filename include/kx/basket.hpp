#pragma once
// The arbitrage engine.
//
// Every arbitrage we look for is a BASKET: buy the same quantity q of several
// legs (market + side) so that, whatever happens, at least `min_payout_units`
// of those legs settle at $1. Then:
//
//   guaranteed payout = min_payout_units x q x $1
//   cost              = what we pay walking each leg's asks, + fees
//   net edge          = payout - cost            (must be > 0)
//
// Three kinds of basket, one engine:
//   YES basket : buy YES on every outcome of an exclusive + EXHAUSTIVE event.
//                Exactly one wins -> payout 1 per unit.
//   NO  basket : buy NO on all n outcomes of a mutually-exclusive event.
//                At most one is YES -> at least n-1 NOs pay -> payout n-1.
//   Implication: if A implies B (e.g. "above 4.50" implies "above 4.25"),
//                buy YES on B and NO on A. In every world at least one pays.
#include <string>
#include <vector>

#include "kx/fees.hpp"
#include "kx/order_book.hpp"

namespace kx {

struct Leg {
  std::string ticker;
  Side side;
  const OrderBook* book;  // not owned
};

struct BasketSpec {
  std::string kind;        // "yes_basket", "no_basket", "implication"
  std::string group;       // event ticker or pair label
  std::vector<Leg> legs;
  int min_payout_units = 1;
  std::vector<std::string> assumptions;  // things the math relies on but can't check
};

struct LegFill {
  std::string ticker;
  Side side;
  Qty qty;
  Money cost;
  Money fee;
  std::optional<Price> best_px, worst_px;
};

enum class Verdict { Valid, NeedsReview, Rejected };
const char* to_string(Verdict v);

struct Opportunity {
  std::string kind, group;
  Verdict verdict = Verdict::Rejected;
  Qty qty;                  // basket units at the best size
  Money payout;             // guaranteed
  Money cost;               // sum of leg costs (no fees)
  Money fees;
  Money gross_edge;         // payout - cost
  Money net_edge;           // payout - cost - fees
  Price top_of_book_cost;   // sum of best asks for 1 unit
  std::vector<LegFill> legs;
  std::vector<std::string> reasons;      // why rejected / what to check
  std::vector<std::string> assumptions;
};

struct EngineLimits {
  Qty max_qty = Qty::whole(1000);  // never size a basket above this
  Money min_net_edge = Money::from_raw(10'000);  // $0.01: ignore dust
};

// Fill `qty` on one leg by walking its asks; fee computed per level.
LegFill fill_leg(const Leg& leg, Qty qty, const FeeModel& fees);

// Find the most profitable basket size and report it.
Opportunity evaluate(const BasketSpec& spec, const FeeModel& fees, const EngineLimits& lim = {});

}  // namespace kx
