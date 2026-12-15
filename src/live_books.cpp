#include "kx/live_books.hpp"

#include <nlohmann/json.hpp>

namespace kx {

using json = nlohmann::json;

const char* to_string(FeedEvent e) {
  switch (e) {
    case FeedEvent::Snapshot: return "SNAPSHOT";
    case FeedEvent::Delta: return "DELTA";
    case FeedEvent::Gap: return "GAP";
    case FeedEvent::Corrupt: return "CORRUPT";
    case FeedEvent::Error: return "ERROR";
    default: return "IGNORED";
  }
}

namespace {
// [["0.4200","120.00"], ...]  ->  levels. A missing key means an empty side.
std::vector<Level> parse_levels(const json& msg, const char* key) {
  std::vector<Level> out;
  if (!msg.contains(key)) return out;
  for (const auto& lvl : msg.at(key)) {
    auto px = parse_price(lvl.at(0).get<std::string>());
    auto qty = parse_qty(lvl.at(1).get<std::string>());
    if (!px || !qty) throw std::runtime_error("bad level in snapshot");
    out.push_back({*px, *qty});
  }
  return out;
}
}  // namespace

LiveBooks::LiveBooks(const std::vector<std::string>& tickers) {
  for (const auto& t : tickers) books_[t];
}

void LiveBooks::reset() {
  for (auto& [t, e] : books_) e = Entry{};
  last_seq_.clear();
  broken_ = false;
}

bool LiveBooks::all_in_sync() const {
  if (broken_) return false;
  for (const auto& [t, e] : books_)
    if (!e.have_snapshot) return false;
  return true;
}

bool LiveBooks::check_seq(int64_t sid, int64_t seq, FeedResult& r) {
  auto it = last_seq_.find(sid);
  if (it != last_seq_.end() && seq != it->second + 1) {
    broken_ = true;
    r.event = FeedEvent::Gap;
    r.detail = "sid " + std::to_string(sid) + ": expected seq " + std::to_string(it->second + 1) + ", got " +
               std::to_string(seq);
    return false;
  }
  last_seq_[sid] = seq;
  return true;
}

FeedResult LiveBooks::on_message(std::string_view text) {
  ++messages_;
  FeedResult r;
  json j;
  try {
    j = json::parse(text);
  } catch (const std::exception& e) {
    r.event = FeedEvent::Error;
    r.detail = std::string("not JSON: ") + e.what();
    return r;
  }
  const std::string type = j.value("type", "");

  if (type == "error") {
    r.event = FeedEvent::Error;
    r.detail = j.dump();
    return r;
  }
  if (type != "orderbook_snapshot" && type != "orderbook_delta") return r;  // "subscribed", "ok", ...
  if (broken_) return r;  // nothing is trustworthy until we resubscribe

  const json& m = j.at("msg");
  r.ticker = m.value("market_ticker", "");
  auto book_it = books_.find(r.ticker);
  if (book_it == books_.end()) return r;  // a market we didn't ask for
  Entry& entry = book_it->second;

  if (!check_seq(j.at("sid").get<int64_t>(), j.at("seq").get<int64_t>(), r)) return r;

  if (type == "orderbook_snapshot") {
    entry.book.apply_snapshot(parse_levels(m, "yes_dollars_fp"), parse_levels(m, "no_dollars_fp"));
    entry.have_snapshot = true;
    r.event = FeedEvent::Snapshot;
    return r;
  }

  // Delta
  if (!entry.have_snapshot) {  // a delta for a book we never loaded
    broken_ = true;
    r.event = FeedEvent::Corrupt;
    r.detail = "delta before snapshot for " + r.ticker;
    return r;
  }
  auto px = parse_price(m.at("price_dollars").get<std::string>());
  auto delta = parse_qty(m.at("delta_fp").get<std::string>());
  const std::string side = m.at("side").get<std::string>();
  if (!px || !delta || (side != "yes" && side != "no")) {
    broken_ = true;
    r.event = FeedEvent::Corrupt;
    r.detail = "unreadable delta: " + std::string(text);
    return r;
  }
  if (!entry.book.apply_delta(side == "yes" ? Side::Yes : Side::No, *px, *delta)) {
    broken_ = true;
    r.event = FeedEvent::Corrupt;
    r.detail = "negative quantity on " + r.ticker + " at " + px->str();
    return r;
  }
  r.event = FeedEvent::Delta;
  return r;
}

}  // namespace kx
