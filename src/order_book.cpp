#include "kx/order_book.hpp"

#include <algorithm>
#include <stdexcept>

#include <nlohmann/json.hpp>

namespace kx {

const char* to_string(Side s) { return s == Side::Yes ? "YES" : "NO"; }

namespace {
bool by_price(const Level& a, const Level& b) { return a.px < b.px; }

void normalize(std::vector<Level>& v) {
  // Drop empty levels, sort ascending, merge duplicate prices.
  std::erase_if(v, [](const Level& l) { return l.qty.raw <= 0; });
  std::sort(v.begin(), v.end(), by_price);
  std::vector<Level> merged;
  merged.reserve(v.size());
  for (const auto& l : v) {
    if (!merged.empty() && merged.back().px == l.px) merged.back().qty += l.qty;
    else merged.push_back(l);
  }
  v.swap(merged);
}
}  // namespace

void OrderBook::apply_snapshot(std::vector<Level> yes_bids, std::vector<Level> no_bids) {
  normalize(yes_bids);
  normalize(no_bids);
  yes_ = std::move(yes_bids);
  no_ = std::move(no_bids);
}

bool OrderBook::apply_delta(Side side, Price px, Qty delta) {
  auto& v = bids_mut(side);
  auto it = std::lower_bound(v.begin(), v.end(), Level{px, {}}, by_price);
  if (it != v.end() && it->px == px) {
    Qty next = it->qty + delta;
    if (next.raw < 0) return false;
    if (next.is_zero()) v.erase(it);
    else it->qty = next;
    return true;
  }
  if (delta.raw < 0) return false;  // removing from a level we don't have
  if (delta.raw > 0) v.insert(it, Level{px, delta});
  return true;
}

std::optional<Level> OrderBook::best_bid(Side s) const {
  const auto& v = bids(s);
  if (v.empty()) return std::nullopt;
  return v.back();
}

std::optional<Level> OrderBook::best_ask(Side s) const {
  auto opp = best_bid(opposite(s));
  if (!opp) return std::nullopt;
  return Level{kOneDollar - opp->px, opp->qty};
}

FillEstimate OrderBook::cost_to_buy(Side s, Qty want) const {
  FillEstimate f;
  const auto& opp = bids(opposite(s));
  // Best ask for s = highest bid on the other side, so walk from the back.
  for (auto it = opp.rbegin(); it != opp.rend() && f.filled < want; ++it) {
    const Price ask_px = kOneDollar - it->px;
    const Qty take = std::min(it->qty, want - f.filled);
    f.filled += take;
    f.cost += notional(ask_px, take);
    f.worst_px = ask_px;
    ++f.levels_used;
  }
  f.complete = (f.filled == want);
  return f;
}

Qty OrderBook::depth(Side s) const {
  Qty total{};
  for (const auto& l : bids(s)) total += l.qty;
  return total;
}

namespace {
std::vector<Level> parse_side(const nlohmann::json& book, const char* key) {
  std::vector<Level> out;
  auto it = book.find(key);
  if (it == book.end() || !it->is_array()) return out;  // null = empty side
  for (const auto& lvl : *it) {
    if (!lvl.is_array() || lvl.size() < 2 || !lvl[0].is_string() || !lvl[1].is_string())
      throw std::runtime_error("bad order book level");
    auto px = parse_price(lvl[0].get_ref<const std::string&>());
    auto qty = parse_qty(lvl[1].get_ref<const std::string&>());
    if (!px || !qty) throw std::runtime_error("unparseable order book level");
    out.push_back({*px, *qty});
  }
  return out;
}
}  // namespace

OrderBook parse_orderbook(const nlohmann::json& j) {
  auto it = j.find("orderbook_fp");
  if (it == j.end()) throw std::runtime_error("response has no orderbook_fp");
  OrderBook b;
  b.apply_snapshot(parse_side(*it, "yes_dollars"), parse_side(*it, "no_dollars"));
  return b;
}

}  // namespace kx
