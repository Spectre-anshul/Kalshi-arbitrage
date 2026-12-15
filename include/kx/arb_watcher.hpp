#pragma once
// ArbWatcher: the "brain" shared by the live app (kx_live_arb), the recorder
// and the replayer (kx_replay). Feed it "book X changed at time T" and it:
//   1) re-evaluates every basket that uses X,
//   2) returns a Signal only when a basket's answer CHANGED,
//   3) tracks EPISODES: one continuous stretch of time a basket stayed
//      non-rejected. Episodes answer the backtest question "how long did
//      the opportunity last, and could we have caught it?"
// No network, no clock: time is passed in, so replay is deterministic.
#include <map>
#include <optional>
#include <string>
#include <vector>

#include "kx/basket.hpp"
#include "kx/live_books.hpp"

namespace kx {

struct WatchedEvent {
  std::string event_ticker;
  std::vector<std::string> tickers;
  int taker_mult_milli = 1000;
};

struct Signal {
  int64_t ts_ms = 0;
  std::string event_ticker, kind, trigger;
  Verdict verdict = Verdict::Rejected;
  Price top_cost{};
  Qty qty{};
  Money net_edge{};
};

struct Episode {
  std::string event_ticker, kind;
  int64_t start_ms = 0, end_ms = 0;
  Money max_net_edge{};
  Qty qty_at_max{};
  int updates = 0;  // how many book changes happened during the episode
};

class ArbWatcher {
 public:
  explicit ArbWatcher(std::vector<WatchedEvent> events);

  // All tickers across all watched events (what to subscribe to).
  std::vector<std::string> all_tickers() const;

  // Call after LiveBooks applied a Snapshot/Delta for `ticker`.
  std::vector<Signal> on_book_change(const LiveBooks& books, const std::string& ticker, int64_t ts_ms);

  // Connection lost / gap: any open episode ends now (we can't see it anymore).
  void on_disconnect(int64_t ts_ms);

  // Episodes that finished since the last call (moves them out).
  std::vector<Episode> take_finished();
  // Close everything still open (end of replay).
  void finish(int64_t ts_ms);

 private:
  struct State {
    std::string fingerprint;
    std::optional<Episode> open;
  };
  void close_episode(State& st, int64_t ts_ms);

  std::vector<WatchedEvent> events_;
  std::map<std::string, std::vector<size_t>> by_ticker_;  // ticker -> event indexes
  std::map<std::string, State> state_;                    // "event|kind" -> state
  std::vector<Episode> finished_;
};

}  // namespace kx
