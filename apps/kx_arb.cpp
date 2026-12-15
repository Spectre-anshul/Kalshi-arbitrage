// kx_arb: scan open mutually-exclusive events for basket arbitrage.
//
// Two passes, because order books cost one API call each:
//   1) SCREEN  (free): use top-of-book prices already inside /events.
//   2) VALIDATE (1 call per market): fetch real books, walk depth, add fees.
//
//   ./kx_arb                 production, up to 5 pages of events
//   ./kx_arb --demo
//   ./kx_arb --pages 20      scan more events
//   ./kx_arb --near 0.03     also validate baskets within $0.03 of the line
#include <chrono>
#include <cstring>
#include <iostream>
#include <map>
#include <thread>

#include "kx/basket.hpp"
#include "kx/kalshi_client.hpp"

using namespace kx;

static void print(const Opportunity& o) {
  std::cout << "\n[" << to_string(o.verdict) << "] " << o.kind << "  " << o.group << "\n"
            << "  size " << o.qty.str() << " | payout $" << o.payout.str() << " | cost $" << o.cost.str()
            << " | fees $" << o.fees.str() << "\n"
            << "  gross edge $" << o.gross_edge.str() << " | NET EDGE $" << o.net_edge.str()
            << " | top-of-book basket " << o.top_of_book_cost.str() << "\n";
  for (const auto& l : o.legs)
    std::cout << "    " << to_string(l.side) << " " << l.ticker << "  qty " << l.qty.str() << "  px "
              << (l.best_px ? l.best_px->str() : "--") << ".." << (l.worst_px ? l.worst_px->str() : "--")
              << "  cost $" << l.cost.str() << "  fee $" << l.fee.str() << "\n";
  for (const auto& r : o.reasons) std::cout << "  x " << r << "\n";
  for (const auto& a : o.assumptions) std::cout << "  ! " << a << "\n";
}

int main(int argc, char** argv) {
  std::string base = kProdBaseUrl;
  int pages = 5;
  Price near = Price::from_raw(0);
  for (int i = 1; i < argc; ++i) {
    if (!std::strcmp(argv[i], "--demo")) base = kDemoBaseUrl;
    else if (!std::strcmp(argv[i], "--pages") && i + 1 < argc) pages = std::atoi(argv[++i]);
    else if (!std::strcmp(argv[i], "--near") && i + 1 < argc) near = parse_price(argv[++i]).value_or(near);
  }

  try {
    KalshiClient api(base);
    auto events = api.list_events({{"status", "open"}}, pages);

    int me = 0, screened = 0;
    std::vector<std::pair<const Event*, std::string>> todo;  // event, kind
    for (const auto& e : events) {
      if (!e.mutually_exclusive || e.markets.size() < 2) continue;
      ++me;
      bool all_active = true;
      Price yes_sum{}, no_sum{};
      bool yes_ok = true, no_ok = true;
      for (const auto& m : e.markets) {
        all_active &= (m.status == "active");
        if (m.yes_ask) yes_sum += *m.yes_ask; else yes_ok = false;
        if (m.no_ask) no_sum += *m.no_ask; else no_ok = false;
      }
      if (!all_active) continue;
      ++screened;
      const auto n = int64_t(e.markets.size());
      if (yes_ok && yes_sum < kOneDollar + near) todo.push_back({&e, "yes_basket"});
      if (no_ok && no_sum < Price::whole(n - 1) + near) todo.push_back({&e, "no_basket"});
    }
    std::cout << "events: " << events.size() << " | mutually exclusive: " << me
              << " | all markets active: " << screened << " | passed screen: " << todo.size() << "\n";

    std::map<std::string, SeriesFees> fee_cache;
    int valid = 0;
    for (const auto& [e, kind] : todo) {
      if (!fee_cache.count(e->series_ticker)) fee_cache[e->series_ticker] = api.series_fees(e->series_ticker);
      const auto& sf = fee_cache[e->series_ticker];
      FeeModel fees;
      fees.taker_mult_milli = sf.taker_mult_milli;

      std::vector<OrderBook> books;  // keep alive while legs point into it
      books.reserve(e->markets.size());
      for (const auto& m : e->markets) {
        books.push_back(api.orderbook(m.ticker));
        std::this_thread::sleep_for(std::chrono::milliseconds(80));  // stay under rate limits
      }

      BasketSpec spec;
      spec.kind = kind;
      spec.group = e->event_ticker + " (" + std::to_string(e->markets.size()) + " outcomes)";
      const Side side = kind == "yes_basket" ? Side::Yes : Side::No;
      for (size_t i = 0; i < e->markets.size(); ++i) spec.legs.push_back({e->markets[i].ticker, side, &books[i]});
      if (kind == "yes_basket") {
        spec.min_payout_units = 1;
        spec.assumptions.push_back("EXHAUSTIVE: one listed outcome must win. If none does, every YES pays $0. Check the rules.");
      } else {
        spec.min_payout_units = int(e->markets.size()) - 1;
      }
      if (sf.fee_type != "quadratic" && sf.fee_type != "quadratic_with_maker_fees")
        spec.assumptions.push_back("series fee_type is '" + sf.fee_type + "': fee formula may differ");

      auto opp = evaluate(spec, fees);
      valid += opp.verdict != Verdict::Rejected;
      print(opp);
    }
    std::cout << "\nvalidated: " << todo.size() << " | survived fees and depth: " << valid << "\n";
  } catch (const std::exception& e) {
    std::cerr << "error: " << e.what() << "\n";
    return 1;
  }
}
