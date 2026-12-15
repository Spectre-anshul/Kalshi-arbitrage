#include "kx/basket.hpp"

#include <algorithm>

namespace kx {

const char* to_string(Verdict v) {
  switch (v) {
    case Verdict::Valid: return "VALID";
    case Verdict::NeedsReview: return "NEEDS_REVIEW";
    default: return "REJECTED";
  }
}

namespace {
// Asks for buying `side`, best (cheapest) first.
std::vector<Level> asks_for(const Leg& leg) {
  std::vector<Level> out;
  const auto& opp = leg.book->bids(opposite(leg.side));
  for (auto it = opp.rbegin(); it != opp.rend(); ++it) out.push_back({kOneDollar - it->px, it->qty});
  return out;
}
}  // namespace

LegFill fill_leg(const Leg& leg, Qty want, const FeeModel& fees) {
  LegFill f{leg.ticker, leg.side, {}, {}, {}, {}, {}};
  Money raw_fee{};
  for (const auto& lvl : asks_for(leg)) {
    if (f.qty >= want) break;
    const Qty take = std::min(lvl.qty, want - f.qty);
    f.qty += take;
    f.cost += notional(lvl.px, take);
    raw_fee += fees.taker_fill_fee(lvl.px, take);
    if (!f.best_px) f.best_px = lvl.px;
    f.worst_px = lvl.px;
  }
  f.fee = fees.round_order(raw_fee);
  return f;
}

Opportunity evaluate(const BasketSpec& spec, const FeeModel& fees, const EngineLimits& lim) {
  Opportunity o;
  o.kind = spec.kind;
  o.group = spec.group;
  o.assumptions = spec.assumptions;
  const Money unit_payout = Money::from_raw(int64_t(spec.min_payout_units) * Money::kScale);

  // 1) Every leg needs at least one ask.
  std::vector<std::vector<Level>> ladders;
  for (const auto& leg : spec.legs) {
    ladders.push_back(asks_for(leg));
    if (ladders.back().empty()) o.reasons.push_back("no ask on " + leg.ticker + " " + to_string(leg.side));
  }
  if (spec.legs.size() < 2) o.reasons.push_back("basket needs at least 2 legs");
  if (!o.reasons.empty()) return o;

  for (const auto& l : ladders) o.top_of_book_cost += l.front().px;

  // 2) Walk all ladders together. While the marginal basket (one more unit
  //    at each leg's current level) costs less than the payout, keep buying.
  //    Every point where some leg moves to its next level is a candidate size.
  std::vector<size_t> idx(ladders.size(), 0);
  std::vector<Qty> left;
  for (const auto& l : ladders) left.push_back(l.front().qty);
  std::vector<Qty> candidates;
  Qty q{};
  while (q < lim.max_qty) {
    Price marginal{};
    for (size_t i = 0; i < ladders.size(); ++i) marginal += ladders[i][idx[i]].px;
    if (Money::from_raw(marginal.raw * 100) >= unit_payout) break;  // Price->Money: x100
    Qty chunk = lim.max_qty - q;
    for (const auto& r : left) chunk = std::min(chunk, r);
    q += chunk;
    candidates.push_back(q);
    bool exhausted = false;
    for (size_t i = 0; i < ladders.size(); ++i) {
      left[i] -= chunk;
      if (left[i].is_zero()) {
        if (++idx[i] == ladders[i].size()) exhausted = true;
        else left[i] = ladders[i][idx[i]].qty;
      }
    }
    if (exhausted) break;
  }
  if (candidates.empty()) {
    o.qty = Qty::whole(1);
    o.reasons.push_back("best asks sum to " + o.top_of_book_cost.str() + " >= payout " +
                        std::to_string(spec.min_payout_units) + ".0000 per unit");
  }

  // 3) Price each candidate exactly (with rounded fees) and keep the best.
  //    Also try 1 unit, where per-order fee rounding hurts most.
  if (candidates.empty()) candidates.push_back(Qty::whole(1));
  bool have = false;
  for (Qty cand : candidates) {
    Opportunity t = o;
    t.qty = cand;
    t.legs.clear();
    t.cost = t.fees = Money{};
    for (const auto& leg : spec.legs) {
      auto lf = fill_leg(leg, cand, fees);
      t.cost += lf.cost;
      t.fees += lf.fee;
      t.legs.push_back(lf);
    }
    t.payout = Money::from_raw(unit_payout.raw * cand.raw / Qty::kScale);
    t.gross_edge = t.payout - t.cost;
    t.net_edge = t.gross_edge - t.fees;
    if (!have || t.net_edge > o.net_edge) { o = t; have = true; }
  }

  // 4) Verdict.
  if (!o.reasons.empty()) { o.verdict = Verdict::Rejected; return o; }
  if (o.net_edge <= Money{}) {
    o.reasons.push_back("gross edge " + o.gross_edge.str() + " is eaten by fees " + o.fees.str());
    o.verdict = Verdict::Rejected;
  } else if (o.net_edge < lim.min_net_edge) {
    o.reasons.push_back("net edge below minimum " + lim.min_net_edge.str());
    o.verdict = Verdict::Rejected;
  } else {
    o.verdict = spec.assumptions.empty() ? Verdict::Valid : Verdict::NeedsReview;
  }
  return o;
}

}  // namespace kx
