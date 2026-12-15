#pragma once
// Our internal, normalized view of a Kalshi market.
// Rule: a missing quote is std::nullopt, never 0. "No bid" and "bid of $0"
// mean different things to an arbitrage engine.
#include <optional>
#include <string>
#include <vector>

#include <nlohmann/json_fwd.hpp>

#include "kx/fixed_point.hpp"

namespace kx {

struct Market {
  std::string ticker;
  std::string event_ticker;
  std::string title;
  std::string market_type;  // "binary" or "scalar"
  std::string status;       // "active", "closed", "settled", ...
  std::string close_time;   // ISO-8601, kept as text for now

  std::optional<Price> yes_bid, yes_ask, no_bid, no_ask, last_price;
  std::optional<Qty> yes_bid_size, yes_ask_size;
  Qty volume{}, volume_24h{}, open_interest{};

  std::string rules_primary, rules_secondary;

  // Spread on the YES side, if both quotes exist.
  std::optional<Price> yes_spread() const {
    if (!yes_bid || !yes_ask) return std::nullopt;
    return *yes_ask - *yes_bid;
  }
};

Market parse_market(const nlohmann::json& j);
std::vector<Market> parse_markets_page(const nlohmann::json& j, std::string* next_cursor);

}  // namespace kx
