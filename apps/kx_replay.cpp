// kx_replay: the arbitrage BACKTESTER. Re-runs a recording made with
// `kx_live_arb --record` through the exact same LiveBooks + ArbWatcher code.
//
//   ./kx_replay data/rec.jsonl --signals sig.jsonl --episodes ep.jsonl [--latency-ms 250]
//
// --latency-ms L: "if my orders reach Kalshi L ms after I see a signal, which
// episodes would still be open?" An episode counts as CATCHABLE if it lasted
// longer than L. This is the single most honest number for arbitrage.
#include <cstring>
#include <fstream>
#include <iostream>

#include <nlohmann/json.hpp>

#include "kx/arb_json.hpp"
#include "kx/arb_watcher.hpp"

using namespace kx;
using json = nlohmann::json;

int main(int argc, char** argv) {
  std::string in_path, sig_path, ep_path;
  int64_t latency_ms = 250;
  for (int i = 1; i < argc; ++i) {
    if (!std::strcmp(argv[i], "--signals") && i + 1 < argc) sig_path = argv[++i];
    else if (!std::strcmp(argv[i], "--episodes") && i + 1 < argc) ep_path = argv[++i];
    else if (!std::strcmp(argv[i], "--latency-ms") && i + 1 < argc) latency_ms = std::atoll(argv[++i]);
    else in_path = argv[i];
  }
  std::ifstream in(in_path);
  if (!in) {
    std::cerr << "usage: kx_replay recording.jsonl [--signals f] [--episodes f] [--latency-ms N]\n";
    return 1;
  }
  std::ofstream sig_out, ep_out;
  if (!sig_path.empty()) sig_out.open(sig_path);
  if (!ep_path.empty()) ep_out.open(ep_path);

  std::unique_ptr<ArbWatcher> watcher;
  std::unique_ptr<LiveBooks> books;
  long lines = 0, msgs = 0, gaps = 0, n_signals = 0, n_episodes = 0, catchable = 0;
  int64_t last_t = 0;
  Money catchable_edge{};

  auto drain = [&] {
    for (const auto& e : watcher->take_finished()) {
      ++n_episodes;
      if (e.end_ms - e.start_ms > latency_ms) {
        ++catchable;
        catchable_edge += e.max_net_edge;
      }
      if (ep_out) ep_out << to_json(e).dump() << "\n";
    }
  };

  std::string line;
  while (std::getline(in, line)) {
    ++lines;
    if (line.empty()) continue;
    json j = json::parse(line, nullptr, false);
    if (j.is_discarded()) { std::cerr << "line " << lines << ": not JSON, skipped\n"; continue; }
    const std::string type = j.value("type", "");

    if (type == "meta") {  // a new recording session starts
      if (watcher) { watcher->finish(last_t); drain(); }
      std::vector<WatchedEvent> evs;
      for (const auto& e : j["events"])
        evs.push_back({e["event_ticker"], e["tickers"].get<std::vector<std::string>>(), e.value("taker_mult_milli", 1000)});
      watcher = std::make_unique<ArbWatcher>(evs);
      books = std::make_unique<LiveBooks>(watcher->all_tickers());
    } else if (!watcher) {
      continue;  // data before any meta line: can't interpret it
    } else if (type == "connect") {
      books->reset();
      watcher->on_disconnect(j.value("recv_ms", last_t));
      drain();
    } else if (type == "msg") {
      ++msgs;
      last_t = j["recv_ms"].get<int64_t>();
      const auto r = books->on_message(j["raw"].get<std::string>());
      if (r.event == FeedEvent::Gap || r.event == FeedEvent::Corrupt) {
        ++gaps;
        watcher->on_disconnect(last_t);
      } else if (r.event == FeedEvent::Snapshot || r.event == FeedEvent::Delta) {
        for (const auto& s : watcher->on_book_change(*books, r.ticker, last_t)) {
          ++n_signals;
          if (sig_out) sig_out << to_json(s).dump() << "\n";
        }
      }
      drain();
    }
  }
  if (watcher) { watcher->finish(last_t); drain(); }

  std::cout << "messages " << msgs << " | gaps " << gaps << " | signals " << n_signals << " | episodes "
            << n_episodes << " | catchable at " << latency_ms << "ms: " << catchable << " (sum of max net edge $"
            << catchable_edge.str() << ")\n";
}
