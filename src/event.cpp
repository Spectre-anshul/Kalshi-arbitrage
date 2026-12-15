#include "kx/event.hpp"

#include <cmath>

#include <nlohmann/json.hpp>

namespace kx {
namespace {
std::string s(const nlohmann::json& j, const char* k) {
  auto it = j.find(k);
  return (it != j.end() && it->is_string()) ? it->get<std::string>() : std::string{};
}
}  // namespace

Event parse_event(const nlohmann::json& j) {
  Event e;
  e.event_ticker = s(j, "event_ticker");
  e.series_ticker = s(j, "series_ticker");
  e.title = s(j, "title");
  e.collateral_return_type = s(j, "collateral_return_type");
  if (auto it = j.find("mutually_exclusive"); it != j.end() && it->is_boolean()) e.mutually_exclusive = it->get<bool>();
  if (auto it = j.find("markets"); it != j.end() && it->is_array())
    for (const auto& mj : *it) e.markets.push_back(parse_market(mj));
  return e;
}

std::vector<Event> parse_events_page(const nlohmann::json& j, std::string* next_cursor) {
  std::vector<Event> out;
  if (auto it = j.find("events"); it != j.end() && it->is_array())
    for (const auto& ej : *it) out.push_back(parse_event(ej));
  if (next_cursor) *next_cursor = s(j, "cursor");
  return out;
}

SeriesFees parse_series_fees(const nlohmann::json& resp) {
  SeriesFees f;
  const nlohmann::json& j = resp.contains("series") ? resp.at("series") : resp;
  if (auto t = s(j, "fee_type"); !t.empty()) f.fee_type = t;
  if (auto it = j.find("fee_multiplier"); it != j.end() && it->is_number())
    f.taker_mult_milli = int(std::lround(it->get<double>() * 1000.0));
  return f;
}

}  // namespace kx
