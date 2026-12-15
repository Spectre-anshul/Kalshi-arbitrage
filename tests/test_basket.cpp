#include <gtest/gtest.h>

#include "kx/basket.hpp"

using namespace kx;
static Price P(const char* s) { return *parse_price(s); }
static Qty Q(const char* s) { return *parse_qty(s); }

// Book where buying YES costs `yes_ask` (i.e. a NO bid at 1 - yes_ask) and
// buying NO costs `no_ask`.
static OrderBook book(std::vector<Level> yes_asks, std::vector<Level> no_asks) {
  std::vector<Level> no_bids, yes_bids;
  for (auto l : yes_asks) no_bids.push_back({kOneDollar - l.px, l.qty});
  for (auto l : no_asks) yes_bids.push_back({kOneDollar - l.px, l.qty});
  OrderBook b;
  b.apply_snapshot(yes_bids, no_bids);
  return b;
}

TEST(Basket, YesBasketFindsArbAndSizesToDepth) {
  // 3 exclusive+exhaustive outcomes. Best YES asks 0.30 + 0.30 + 0.30 = 0.90.
  auto a = book({{P("0.30"), Q("20")}, {P("0.40"), Q("100")}}, {});
  auto b = book({{P("0.30"), Q("50")}}, {});
  auto c = book({{P("0.30"), Q("50")}, {P("0.35"), Q("50")}}, {});
  BasketSpec s{"yes_basket", "EVT", {{"A", Side::Yes, &a}, {"B", Side::Yes, &b}, {"C", Side::Yes, &c}}, 1, {}};
  FeeModel fees;
  auto o = evaluate(s, fees);

  // Up to 20 units: 0.90/unit. Units 21..50: 0.40+0.30+0.30 = 1.00 -> no edge. So size = 20.
  EXPECT_EQ(o.verdict, Verdict::Valid);
  EXPECT_EQ(o.qty, Q("20"));
  EXPECT_EQ(o.payout.str(), "20.000000");
  EXPECT_EQ(o.cost.str(), "18.000000");
  EXPECT_EQ(o.gross_edge.str(), "2.000000");
  // fee per leg: 0.07*20*0.3*0.7 = 0.294 -> 0.30 retail; x3 = 0.90
  EXPECT_EQ(o.fees.str(), "0.900000");
  EXPECT_EQ(o.net_edge.str(), "1.100000");
}

TEST(Basket, AssumptionsDowngradeToNeedsReview) {
  auto a = book({{P("0.40"), Q("10")}}, {});
  auto b = book({{P("0.40"), Q("10")}}, {});
  BasketSpec s{"yes_basket", "EVT", {{"A", Side::Yes, &a}, {"B", Side::Yes, &b}}, 1, {"exhaustive?"}};
  auto o = evaluate(s, FeeModel{});
  EXPECT_EQ(o.verdict, Verdict::NeedsReview);
  EXPECT_GT(o.net_edge, Money{});
}

TEST(Basket, FeesCanKillASmallEdge) {
  // 0.49 + 0.50 = 0.99: one cent gross per unit, but fees ~0.0175 per unit per leg.
  auto a = book({{P("0.49"), Q("100")}}, {});
  auto b = book({{P("0.50"), Q("100")}}, {});
  BasketSpec s{"yes_basket", "EVT", {{"A", Side::Yes, &a}, {"B", Side::Yes, &b}}, 1, {}};
  auto o = evaluate(s, FeeModel{});
  EXPECT_GT(o.gross_edge, Money{});
  EXPECT_EQ(o.verdict, Verdict::Rejected);
  EXPECT_LT(o.net_edge, Money{});
}

TEST(Basket, NoBasketUsesNMinusOnePayout) {
  // 4 exclusive outcomes, NO asks 0.70 each = 2.80 < 3.00 guaranteed.
  std::vector<OrderBook> bs;
  for (int i = 0; i < 4; ++i) bs.push_back(book({}, {{P("0.70"), Q("10")}}));
  BasketSpec s{"no_basket", "EVT", {}, 3, {}};
  for (int i = 0; i < 4; ++i) s.legs.push_back({"M" + std::to_string(i), Side::No, &bs[i]});
  auto o = evaluate(s, FeeModel{});
  EXPECT_EQ(o.qty, Q("10"));
  EXPECT_EQ(o.payout.str(), "30.000000");
  EXPECT_EQ(o.cost.str(), "28.000000");
  EXPECT_EQ(o.verdict, Verdict::Valid);
}

TEST(Basket, ImplicationPair) {
  // A = "rate above 4.50", B = "rate above 4.25". A implies B, so P(A) <= P(B).
  // Market is wrong: B's YES ask 0.40, A's NO ask 0.50 -> pay 0.90, always get >= 1.
  auto B = book({{P("0.40"), Q("30")}}, {});
  auto A = book({}, {{P("0.50"), Q("30")}});
  BasketSpec s{"implication", "A=>B", {{"B", Side::Yes, &B}, {"A", Side::No, &A}}, 1, {}};
  auto o = evaluate(s, FeeModel{});
  EXPECT_EQ(o.qty, Q("30"));
  EXPECT_EQ(o.gross_edge.str(), "3.000000");
  EXPECT_EQ(o.verdict, Verdict::Valid);
}

TEST(Basket, MissingLegIsRejectedWithReason) {
  auto a = book({{P("0.30"), Q("10")}}, {});
  OrderBook empty;
  BasketSpec s{"yes_basket", "EVT", {{"A", Side::Yes, &a}, {"B", Side::Yes, &empty}}, 1, {}};
  auto o = evaluate(s, FeeModel{});
  EXPECT_EQ(o.verdict, Verdict::Rejected);
  ASSERT_FALSE(o.reasons.empty());
  EXPECT_NE(o.reasons[0].find("no ask on B"), std::string::npos);
}

TEST(Basket, NoEdgeAtTopOfBook) {
  auto a = book({{P("0.55"), Q("10")}}, {});
  auto b = book({{P("0.50"), Q("10")}}, {});
  BasketSpec s{"yes_basket", "EVT", {{"A", Side::Yes, &a}, {"B", Side::Yes, &b}}, 1, {}};
  auto o = evaluate(s, FeeModel{});
  EXPECT_EQ(o.verdict, Verdict::Rejected);
  EXPECT_EQ(o.top_of_book_cost.str(), "1.0500");
}

TEST(Basket, RespectsMaxQty) {
  auto a = book({{P("0.30"), Q("5000")}}, {});
  auto b = book({{P("0.30"), Q("5000")}}, {});
  BasketSpec s{"yes_basket", "EVT", {{"A", Side::Yes, &a}, {"B", Side::Yes, &b}}, 1, {}};
  EngineLimits lim;
  lim.max_qty = Q("250");
  auto o = evaluate(s, FeeModel{}, lim);
  EXPECT_EQ(o.qty, Q("250"));
}
