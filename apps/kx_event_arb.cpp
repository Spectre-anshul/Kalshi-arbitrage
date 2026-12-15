// kx_event_arb: evaluate ONE event's YES and NO baskets right now, print JSON.
// This is the deterministic engine as a command-line TOOL: the Python copilot
// (Lesson 7) calls it, so every number in an AI report comes from this code.
//
//   ./kx_event_arb EVENT_TICKER [--demo]
#include <chrono>
#include <cstring>
#include <iostream>
#include <thread>

#include <nlohmann/json.hpp>

#include "kx/basket.hpp"
#include "kx/kalshi_client.hpp"

using namespace kx;
using json = nlohmann::json;

static json to_json(const Opportunity& o) {
  json legs = json::array();
  for (const auto& l : o.legs)
    legs.push_back({{"ticker", l.ticker}, {"side", to_string(l.side)}, {"qty", l.qty.str()},
                    {"best_px", l.best_px ? l.best_px->str() : ""}, {"worst_px", l.worst_px ? l.worst_px->str() : ""},
                    {"cost", l.cost.str()}, {"fee", l.fee.str()}});
  return {{"kind", o.kind},           {"verdict", to_string(o.verdict)}, {"qty", o.qty.str()},
          {"payout", o.payout.str()}, {"cost", o.cost.str()},           {"fees", o.fees.str()},
          {"gross_edge", o.gross_edge.str()}, {"net_edge", o.net_edge.str()},
          {"top_of_book_cost", o.top_of_book_cost.str()}, {"legs", legs},
          {"reasons", o.reasons},     {"assumptions", o.assumptions}};
}

int main(int argc, char** argv) {
  std::string event_ticker;
  bool demo = false;
  for (int i = 1; i < argc; ++i) {
    if (!std::strcmp(argv[i], "--demo")) demo = true;
    else event_ticker = argv[i];
  }
  if (event_ticker.empty()) {
    std::cout << json{{"error", "usage: kx_event_arb EVENT_TICKER [--demo]"}}.dump() << "\n";
    return 1;
  }
  try {
    KalshiClient api(demo ? kDemoBaseUrl : kProdBaseUrl);
    Event ev = api.event(event_ticker);
    json out = {{"event", ev.event_ticker}, {"title", ev.title}, {"mutually_exclusive", ev.mutually_exclusive},
                {"markets", ev.markets.size()}, {"baskets", json::array()}};
    if (!ev.mutually_exclusive || ev.markets.size() < 2) {
      out["note"] = "not a mutually exclusive event with 2+ markets: basket arbitrage does not apply";
      std::cout << out.dump() << "\n";
      return 0;
    }
    const auto sf = api.series_fees(ev.series_ticker);
    FeeModel fees;
    fees.taker_mult_milli = sf.taker_mult_milli;
    std::vector<OrderBook> books;
    books.reserve(ev.markets.size());
    for (const auto& m : ev.markets) {
      books.push_back(api.orderbook(m.ticker));
      std::this_thread::sleep_for(std::chrono::milliseconds(80));
    }
    for (Side side : {Side::Yes, Side::No}) {
      BasketSpec spec;
      spec.kind = side == Side::Yes ? "yes_basket" : "no_basket";
      spec.group = ev.event_ticker;
      for (size_t i = 0; i < ev.markets.size(); ++i) spec.legs.push_back({ev.markets[i].ticker, side, &books[i]});
      spec.min_payout_units = side == Side::Yes ? 1 : int(ev.markets.size()) - 1;
      if (side == Side::Yes)
        spec.assumptions.push_back("EXHAUSTIVE: one listed outcome must win. If none does, every YES pays $0. Check the rules.");
      out["baskets"].push_back(to_json(evaluate(spec, fees)));
    }
    std::cout << out.dump() << "\n";
  } catch (const std::exception& e) {
    std::cout << json{{"error", e.what()}}.dump() << "\n";
    return 1;
  }
}
