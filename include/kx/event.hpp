#pragma once
// A Kalshi event = a group of markets about one real-world question.
// e.g. event "Fed decision in Dec" -> markets "Cut 50", "Cut 25", "Hold", "Hike".
#include <string>
#include <vector>

#include <nlohmann/json_fwd.hpp>

#include "kx/market.hpp"

namespace kx {

struct Event {
  std::string event_ticker;
  std::string series_ticker;
  std::string title;
  // true => at most ONE market in this event can resolve YES.
  // It does NOT promise that one of them WILL (that's "exhaustive").
  bool mutually_exclusive = false;
  std::string collateral_return_type;  // "MECNET", "DIRECNET", ""
  std::vector<Market> markets;
};

Event parse_event(const nlohmann::json& j);  // one event object
std::vector<Event> parse_events_page(const nlohmann::json& j, std::string* next_cursor);

// Per-series fee multiplier from GET /series/{ticker}. Defaults to 1.0.
struct SeriesFees {
  std::string fee_type = "quadratic";
  int taker_mult_milli = 1000;
};
SeriesFees parse_series_fees(const nlohmann::json& series_response);

}  // namespace kx
