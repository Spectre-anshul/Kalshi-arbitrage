// kx_live_arb: watch one or more mutually-exclusive events live.
//
//   ./kx_live_arb --demo --key-id ID --key ~/.kalshi/demo.pem EVENT [EVENT ...]
//   --max-messages N   stop after N messages (default 2000)
//   --json             signals as JSON lines (for scripts / the database loader)
//   --record FILE      also save every raw message, so kx_replay can re-run it later
//
// Recording format (one JSON object per line):
//   {"type":"meta","events":[{"event_ticker":..,"tickers":[..],"taker_mult_milli":1000}]}
//   {"type":"connect","recv_ms":...}
//   {"type":"msg","recv_ms":...,"raw":"<exact text Kalshi sent>"}
#include <cstring>
#include <fstream>
#include <iostream>

#include <nlohmann/json.hpp>

#include "kx/arb_json.hpp"
#include "kx/arb_watcher.hpp"
#include "kx/kalshi_client.hpp"
#include "kx/kalshi_ws.hpp"

using namespace kx;
using json = nlohmann::json;

int main(int argc, char** argv) {
  bool demo = false, as_json = false;
  std::string key_id, key_path, record_path;
  std::vector<std::string> event_tickers;
  long max_messages = 2000;
  for (int i = 1; i < argc; ++i) {
    if (!std::strcmp(argv[i], "--demo")) demo = true;
    else if (!std::strcmp(argv[i], "--json")) as_json = true;
    else if (!std::strcmp(argv[i], "--key-id") && i + 1 < argc) key_id = argv[++i];
    else if (!std::strcmp(argv[i], "--key") && i + 1 < argc) key_path = argv[++i];
    else if (!std::strcmp(argv[i], "--record") && i + 1 < argc) record_path = argv[++i];
    else if (!std::strcmp(argv[i], "--max-messages") && i + 1 < argc) max_messages = std::atol(argv[++i]);
    else event_tickers.push_back(argv[i]);
  }
  if (key_id.empty() || key_path.empty() || event_tickers.empty()) {
    std::cerr << "usage: kx_live_arb [--demo] --key-id ID --key file.pem [--record f.jsonl] EVENT [EVENT...]\n";
    return 1;
  }

  try {
    // 1) REST, once per event: markets + fee multiplier.
    KalshiClient api(demo ? kDemoBaseUrl : kProdBaseUrl);
    std::vector<WatchedEvent> watched;
    json meta_events = json::array();
    for (const auto& et : event_tickers) {
      Event ev = api.event(et);
      if (!ev.mutually_exclusive || ev.markets.size() < 2) {
        std::cerr << "skipping " << et << ": not mutually exclusive with 2+ markets\n";
        continue;
      }
      WatchedEvent w{ev.event_ticker, {}, api.series_fees(ev.series_ticker).taker_mult_milli};
      for (const auto& m : ev.markets) w.tickers.push_back(m.ticker);
      meta_events.push_back({{"event_ticker", w.event_ticker}, {"tickers", w.tickers},
                             {"taker_mult_milli", w.taker_mult_milli}});
      watched.push_back(std::move(w));
    }
    if (watched.empty()) return 1;

    std::ofstream rec;
    if (!record_path.empty()) {
      rec.open(record_path, std::ios::app);
      rec << json{{"type", "meta"}, {"events", meta_events}}.dump() << "\n";
    }

    ArbWatcher watcher(watched);
    const auto tickers = watcher.all_tickers();
    LiveBooks books(tickers);
    Signer signer(key_id, key_path);
    std::cerr << "watching " << watched.size() << " events, " << tickers.size() << " markets\n";

    auto emit = [&](const std::vector<Signal>& sigs) {
      for (const auto& s : sigs) {
        if (as_json) std::cout << to_json(s).dump() << "\n" << std::flush;
        else
          std::cout << "[" << to_string(s.verdict) << "] " << s.event_ticker << " " << s.kind << "  top " << s.top_cost.str()
                    << "  size " << s.qty.str() << "  net $" << s.net_edge.str() << "  (" << s.trigger << ")\n";
      }
      for (const auto& e : watcher.take_finished())
        std::cerr << "episode ended: " << to_json(e).dump() << "\n";
    };

    long seen = 0;
    for (int connections = 1; seen < max_messages && connections <= 5; ++connections) {
      books.reset();
      KalshiWs ws(demo ? kDemoWsHost : kProdWsHost, signer);
      ws.connect();
      ws.subscribe_orderbooks(tickers);
      if (rec.is_open()) rec << json{{"type", "connect"}, {"recv_ms", now_ms()}}.dump() << "\n";
      std::cerr << "connected (#" << connections << ")\n";

      while (seen < max_messages) {
        const std::string raw = ws.read();
        const int64_t t = now_ms();
        ++seen;
        if (rec.is_open()) rec << json{{"type", "msg"}, {"recv_ms", t}, {"raw", raw}}.dump() << "\n";
        const auto r = books.on_message(raw);
        if (r.event == FeedEvent::Gap || r.event == FeedEvent::Corrupt || r.event == FeedEvent::Error) {
          std::cerr << to_string(r.event) << ": " << r.detail << " -> reconnecting\n";
          watcher.on_disconnect(t);
          emit({});
          break;
        }
        if (r.event == FeedEvent::Snapshot || r.event == FeedEvent::Delta) emit(watcher.on_book_change(books, r.ticker, t));
      }
    }
    watcher.finish(now_ms());
    emit({});
  } catch (const std::exception& e) {
    std::cerr << "error: " << e.what() << "\n";
    return 1;
  }
}
