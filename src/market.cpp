#include "kx/market.hpp"

#include <nlohmann/json.hpp>

namespace kx {
namespace {

std::string str_or_empty(const nlohmann::json& j, const char* key) {
  auto it = j.find(key);
  return (it != j.end() && it->is_string()) ? it->get<std::string>() : std::string{};
}

std::optional<Price> price_field(const nlohmann::json& j, const char* key) {
  auto it = j.find(key);
  if (it == j.end() || !it->is_string()) return std::nullopt;
  return parse_price(it->get_ref<const std::string&>());
}

std::optional<Qty> qty_field(const nlohmann::json& j, const char* key) {
  auto it = j.find(key);
  if (it == j.end() || !it->is_string()) return std::nullopt;
  return parse_qty(it->get_ref<const std::string&>());
}

// Kalshi reports "no bid" as 0.0000 and "no ask" as 1.0000.
// Neither is a real, tradable quote, so we turn them into nullopt.
std::optional<Price> real_bid(std::optional<Price> p) {
  if (p && p->raw <= 0) return std::nullopt;
  return p;
}
std::optional<Price> real_ask(std::optional<Price> p) {
  if (p && *p >= kOneDollar) return std::nullopt;
  return p;
}

}  // namespace

Market parse_market(const nlohmann::json& j) {
  Market m;
  m.ticker = str_or_empty(j, "ticker");
  m.event_ticker = str_or_empty(j, "event_ticker");
  m.title = str_or_empty(j, "title");
  m.market_type = str_or_empty(j, "market_type");
  m.status = str_or_empty(j, "status");
  m.close_time = str_or_empty(j, "close_time");
  m.rules_primary = str_or_empty(j, "rules_primary");
  m.rules_secondary = str_or_empty(j, "rules_secondary");

  m.yes_bid = real_bid(price_field(j, "yes_bid_dollars"));
  m.no_bid = real_bid(price_field(j, "no_bid_dollars"));
  m.yes_ask = real_ask(price_field(j, "yes_ask_dollars"));
  m.no_ask = real_ask(price_field(j, "no_ask_dollars"));
  m.last_price = real_bid(price_field(j, "last_price_dollars"));
  m.yes_bid_size = qty_field(j, "yes_bid_size_fp");
  m.yes_ask_size = qty_field(j, "yes_ask_size_fp");

  m.volume = qty_field(j, "volume_fp").value_or(Qty{});
  m.volume_24h = qty_field(j, "volume_24h_fp").value_or(Qty{});
  m.open_interest = qty_field(j, "open_interest_fp").value_or(Qty{});
  return m;
}

std::vector<Market> parse_markets_page(const nlohmann::json& j, std::string* next_cursor) {
  std::vector<Market> out;
  if (auto it = j.find("markets"); it != j.end() && it->is_array()) {
    out.reserve(it->size());
    for (const auto& mj : *it) out.push_back(parse_market(mj));
  }
  if (next_cursor) *next_cursor = str_or_empty(j, "cursor");
  return out;
}

}  // namespace kx
