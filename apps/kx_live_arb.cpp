// kx_live_arb: watch ONE mutually-exclusive event live and re-check its
// YES and NO baskets every time any of its order books changes.
//
//   ./kx_live_arb --demo --key-id ID --key ~/.kalshi/demo.pem EVENT_TICKER
//   options: --max-messages N (default 2000)   --json (one JSON line per change)
//
// Flow:  REST: event + fees  ->  WS: subscribe all markets  ->  LiveBooks
//        -> (all books in sync?) -> evaluate()  -> print only when the answer changes
#include <cstring>
#include <iostream>
#include <map>

#include <nlohmann/json.hpp>

#include "kx/basket.hpp"
#include "kx/kalshi_client.hpp"
#include "kx/kalshi_ws.hpp"
#include "kx/live_books.hpp"

using namespace kx;

namespace {

BasketSpec make_spec(const Event& e, const LiveBooks& lb, Side side) {
  BasketSpec s;
  s.kind = side == Side::Yes ? "yes_basket" : "no_basket";
  s.group = e.event_ticker;
  for (const auto& m : e.markets) s.legs.push_back({m.ticker, side, &lb.book(m.ticker)});
  s.min_payout_units = side == Side::Yes ? 1 : int(e.markets.size()) - 1;
  if (side == Side::Yes) s.assumptions.push_back("EXHAUSTIVE: one listed outcome must win");
  return s;
}

// A short fingerprint: we only print when this changes.
std::string fingerprint(const Opportunity& o) {
  return std::string(to_string(o.verdict)) + "|" + o.top_of_book_cost.str() + "|" + o.net_edge.str() + "|" +
         o.qty.str();
}

}  // namespace

int main(int argc, char** argv) {
  bool demo = false, as_json = false;
  std::string key_id, key_path, event_ticker;
  long max_messages = 2000;
  for (int i = 1; i < argc; ++i) {
    if (!std::strcmp(argv[i], "--demo")) demo = true;
    else if (!std::strcmp(argv[i], "--json")) as_json = true;
    else if (!std::strcmp(argv[i], "--key-id") && i + 1 < argc) key_id = argv[++i];
    else if (!std::strcmp(argv[i], "--key") && i + 1 < argc) key_path = argv[++i];
    else if (!std::strcmp(argv[i], "--max-messages") && i + 1 < argc) max_messages = std::atol(argv[++i]);
    else event_ticker = argv[i];
  }
  if (key_id.empty() || key_path.empty() || event_ticker.empty()) {
    std::cerr << "usage: kx_live_arb [--demo] --key-id ID --key file.pem EVENT_TICKER\n";
    return 1;
  }

  try {
    // 1) REST, once: which markets, and which fee multiplier.
    KalshiClient api(demo ? kDemoBaseUrl : kProdBaseUrl);
    Event ev = api.event(event_ticker);
    if (!ev.mutually_exclusive || ev.markets.size() < 2) {
      std::cerr << event_ticker << " is not a mutually exclusive event with 2+ markets\n";
      return 1;
    }
    const auto sf = api.series_fees(ev.series_ticker);
    FeeModel fees;
    fees.taker_mult_milli = sf.taker_mult_milli;

    std::vector<std::string> tickers;
    for (const auto& m : ev.markets) tickers.push_back(m.ticker);
    std::cerr << "watching " << ev.event_ticker << " (" << tickers.size() << " markets)\n";

    // 2) Live loop with reconnect-on-gap.
    Signer signer(key_id, key_path);
    LiveBooks books(tickers);
    std::map<std::string, std::string> last_print;  // kind -> fingerprint
    long seen = 0;
    int connections = 0;

    while (seen < max_messages && connections < 5) {
      ++connections;
      books.reset();
      KalshiWs ws(demo ? kDemoWsHost : kProdWsHost, signer);
      ws.connect();
      ws.subscribe_orderbooks(tickers);
      std::cerr << "connected (#" << connections << ")\n";

      while (seen < max_messages) {
        const auto r = books.on_message(ws.read());
        ++seen;
        if (r.event == FeedEvent::Gap || r.event == FeedEvent::Corrupt || r.event == FeedEvent::Error) {
          std::cerr << to_string(r.event) << ": " << r.detail << " -> reconnecting\n";
          break;
        }
        if (r.event != FeedEvent::Snapshot && r.event != FeedEvent::Delta) continue;
        if (!books.all_in_sync()) continue;  // still waiting for some snapshots

        for (Side side : {Side::Yes, Side::No}) {
          const auto opp = evaluate(make_spec(ev, books, side), fees);
          const auto fp = fingerprint(opp);
          if (last_print[opp.kind] == fp) continue;
          last_print[opp.kind] = fp;
          if (as_json) {
            nlohmann::json j = {{"ts_ms", now_ms()},          {"event", ev.event_ticker},
                                {"kind", opp.kind},           {"verdict", to_string(opp.verdict)},
                                {"top_cost", opp.top_of_book_cost.str()}, {"qty", opp.qty.str()},
                                {"net_edge", opp.net_edge.str()},         {"trigger", r.ticker}};
            std::cout << j.dump() << "\n" << std::flush;
          } else {
            std::cout << "[" << to_string(opp.verdict) << "] " << opp.kind << "  top-of-book "
                      << opp.top_of_book_cost.str() << "  size " << opp.qty.str() << "  net $"
                      << opp.net_edge.str() << "   (after change in " << r.ticker << ")\n";
          }
        }
      }
    }
  } catch (const std::exception& e) {
    std::cerr << "error: " << e.what() << "\n";
    return 1;
  }
}
