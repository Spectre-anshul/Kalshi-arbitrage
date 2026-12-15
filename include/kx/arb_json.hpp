#pragma once
// JSON lines for signals and episodes (read by Python in Lesson 4).
#include <nlohmann/json.hpp>

#include "kx/arb_watcher.hpp"

namespace kx {

inline nlohmann::json to_json(const Signal& s) {
  return {{"ts_ms", s.ts_ms},       {"event", s.event_ticker},  {"kind", s.kind},
          {"verdict", to_string(s.verdict)}, {"top_cost", s.top_cost.str()}, {"qty", s.qty.str()},
          {"net_edge", s.net_edge.str()},    {"trigger", s.trigger}};
}

inline nlohmann::json to_json(const Episode& e) {
  return {{"event", e.event_ticker},       {"kind", e.kind},
          {"start_ms", e.start_ms},        {"end_ms", e.end_ms},
          {"duration_ms", e.end_ms - e.start_ms}, {"max_net_edge", e.max_net_edge.str()},
          {"qty_at_max", e.qty_at_max.str()},     {"updates", e.updates}};
}

}  // namespace kx
