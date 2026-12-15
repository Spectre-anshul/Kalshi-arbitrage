#pragma once
// A Kalshi order book for one binary market.
//
// Key fact: Kalshi only publishes BIDS, for YES and for NO.
// There is no separate ask list, because buying YES at price p is the same
// trade as matching someone's NO bid at (1 - p): together you fund the $1 payout.
//   best YES ask = $1 - best NO bid   (size = that NO bid's size)
//   best NO  ask = $1 - best YES bid
//
// Storage: one sorted std::vector per side, ASCENDING by price, so the best
// bid is at back(). Most updates land near the top of the book, so inserts
// and erases shift very few elements. See README for the trade-off.
#include <optional>
#include <vector>

#include <nlohmann/json_fwd.hpp>

#include "kx/fixed_point.hpp"

namespace kx {

enum class Side { Yes, No };
constexpr Side opposite(Side s) { return s == Side::Yes ? Side::No : Side::Yes; }
const char* to_string(Side s);

struct Level {
  Price px;
  Qty qty;
};

struct FillEstimate {
  Qty filled{};              // how much we could actually buy
  Money cost{};              // total dollars paid (before fees)
  std::optional<Price> worst_px;  // deepest price level we touched
  int levels_used = 0;
  bool complete = false;     // true if filled == requested
};

class OrderBook {
 public:
  // Replace everything (REST response or WebSocket snapshot).
  void apply_snapshot(std::vector<Level> yes_bids, std::vector<Level> no_bids);

  // Add `delta` contracts at `px` on `side` (negative removes). A level that
  // reaches zero is erased. Used by the WebSocket feed in a later lesson.
  // Returns false if the update would make a level negative (= book is out of
  // sync and must be re-snapshotted).
  bool apply_delta(Side side, Price px, Qty delta);

  std::optional<Level> best_bid(Side s) const;
  std::optional<Level> best_ask(Side s) const;  // derived from the other side

  // Walk the asks to estimate the cost of buying `want` contracts of `s`.
  FillEstimate cost_to_buy(Side s, Qty want) const;

  // Total contracts resting on one side.
  Qty depth(Side s) const;
  const std::vector<Level>& bids(Side s) const { return s == Side::Yes ? yes_ : no_; }

 private:
  std::vector<Level>& bids_mut(Side s) { return s == Side::Yes ? yes_ : no_; }
  std::vector<Level> yes_, no_;  // ascending by price, best at back()
};

// Parse GET /markets/{ticker}/orderbook -> {"orderbook_fp": {"yes_dollars": [[px, qty], ...], ...}}
OrderBook parse_orderbook(const nlohmann::json& j);

}  // namespace kx
