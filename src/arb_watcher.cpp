#include "kx/arb_watcher.hpp"

#include <set>

namespace kx {

ArbWatcher::ArbWatcher(std::vector<WatchedEvent> events) : events_(std::move(events)) {
  for (size_t i = 0; i < events_.size(); ++i)
    for (const auto& t : events_[i].tickers) by_ticker_[t].push_back(i);
}

std::vector<std::string> ArbWatcher::all_tickers() const {
  std::set<std::string> s;
  for (const auto& e : events_) s.insert(e.tickers.begin(), e.tickers.end());
  return {s.begin(), s.end()};
}

void ArbWatcher::close_episode(State& st, int64_t ts_ms) {
  if (!st.open) return;
  st.open->end_ms = ts_ms;
  finished_.push_back(*st.open);
  st.open.reset();
}

std::vector<Signal> ArbWatcher::on_book_change(const LiveBooks& books, const std::string& ticker, int64_t ts_ms) {
  std::vector<Signal> out;
  auto it = by_ticker_.find(ticker);
  if (it == by_ticker_.end()) return out;

  for (size_t idx : it->second) {
    const auto& ev = events_[idx];
    bool ready = true;  // every leg must have a trusted book
    for (const auto& t : ev.tickers) ready &= books.has_snapshot(t);
    if (!ready || books.broken()) continue;

    FeeModel fees;
    fees.taker_mult_milli = ev.taker_mult_milli;
    for (Side side : {Side::Yes, Side::No}) {
      BasketSpec spec;
      spec.kind = side == Side::Yes ? "yes_basket" : "no_basket";
      spec.group = ev.event_ticker;
      for (const auto& t : ev.tickers) spec.legs.push_back({t, side, &books.book(t)});
      spec.min_payout_units = side == Side::Yes ? 1 : int(ev.tickers.size()) - 1;
      if (side == Side::Yes) spec.assumptions.push_back("EXHAUSTIVE: one listed outcome must win");

      const Opportunity o = evaluate(spec, fees);
      State& st = state_[ev.event_ticker + "|" + spec.kind];

      // Episode bookkeeping.
      const bool live = o.verdict != Verdict::Rejected;
      if (live) {
        if (!st.open) st.open = Episode{ev.event_ticker, spec.kind, ts_ms, ts_ms, {}, {}, 0};
        st.open->updates++;
        if (o.net_edge > st.open->max_net_edge) {
          st.open->max_net_edge = o.net_edge;
          st.open->qty_at_max = o.qty;
        }
      } else {
        close_episode(st, ts_ms);
      }

      const std::string fp = std::string(to_string(o.verdict)) + "|" + o.top_of_book_cost.str() + "|" +
                             o.net_edge.str() + "|" + o.qty.str();
      if (fp == st.fingerprint) continue;
      st.fingerprint = fp;
      out.push_back({ts_ms, ev.event_ticker, spec.kind, ticker, o.verdict, o.top_of_book_cost, o.qty, o.net_edge});
    }
  }
  return out;
}

void ArbWatcher::on_disconnect(int64_t ts_ms) {
  for (auto& [k, st] : state_) {
    close_episode(st, ts_ms);
    st.fingerprint.clear();
  }
}

std::vector<Episode> ArbWatcher::take_finished() {
  std::vector<Episode> out;
  out.swap(finished_);
  return out;
}

void ArbWatcher::finish(int64_t ts_ms) {
  for (auto& [k, st] : state_) close_episode(st, ts_ms);
}

}  // namespace kx
