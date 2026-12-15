#include <fstream>

#include <gtest/gtest.h>
#include <nlohmann/json.hpp>

#include "kx/order_book.hpp"

using namespace kx;

static OrderBook fixture_book() {
  std::ifstream f(std::string(KX_FIXTURES) + "/orderbook.json");
  return parse_orderbook(nlohmann::json::parse(f));
}
static Price P(const char* s) { return *parse_price(s); }
static Qty Q(const char* s) { return *parse_qty(s); }

TEST(OrderBook, SortsUnorderedInput) {
  auto b = fixture_book();
  EXPECT_EQ(b.best_bid(Side::Yes)->px, P("0.42"));
  EXPECT_EQ(b.best_bid(Side::No)->px, P("0.55"));
  EXPECT_EQ(b.bids(Side::No).size(), 3u);
}

TEST(OrderBook, AsksAreDerivedFromOtherSide) {
  auto b = fixture_book();
  auto ya = b.best_ask(Side::Yes);  // 1 - best NO bid 0.55
  EXPECT_EQ(ya->px, P("0.45"));
  EXPECT_EQ(ya->qty, Q("35.5"));
  auto na = b.best_ask(Side::No);   // 1 - best YES bid 0.42
  EXPECT_EQ(na->px, P("0.58"));
}

TEST(OrderBook, YesAskPlusNoAskIsNeverBelowOneDollar) {
  // In a single uncrossed book: (1 - noBid) + (1 - yesBid) >= 1  <=>  yesBid + noBid <= 1.
  // So a "buy YES + buy NO for under $1" arb cannot exist inside one market's book.
  auto b = fixture_book();
  EXPECT_GE(b.best_ask(Side::Yes)->px + b.best_ask(Side::No)->px, kOneDollar);
}

TEST(OrderBook, WalksTheBook) {
  auto b = fixture_book();
  // YES asks: 0.4500 x 35.50, 0.4550 x 5.00, 0.4700 x 40.00
  auto f = b.cost_to_buy(Side::Yes, Q("50"));
  EXPECT_TRUE(f.complete);
  EXPECT_EQ(f.levels_used, 3);
  EXPECT_EQ(f.worst_px, P("0.47"));
  // 35.5*0.45 + 5*0.455 + 9.5*0.47 = 15.975 + 2.275 + 4.465 = 22.715
  EXPECT_EQ(f.cost.str(), "22.715000");
}

TEST(OrderBook, ReportsShortDepth) {
  auto b = fixture_book();
  auto f = b.cost_to_buy(Side::Yes, Q("1000"));
  EXPECT_FALSE(f.complete);
  EXPECT_EQ(f.filled, Q("80.5"));
}

TEST(OrderBook, DeltasInsertUpdateErase) {
  OrderBook b;
  b.apply_snapshot({{P("0.40"), Q("10")}}, {});
  EXPECT_TRUE(b.apply_delta(Side::Yes, P("0.43"), Q("7")));    // new best bid
  EXPECT_EQ(b.best_bid(Side::Yes)->px, P("0.43"));
  EXPECT_TRUE(b.apply_delta(Side::Yes, P("0.43"), Q("-7")));   // level gone
  EXPECT_EQ(b.best_bid(Side::Yes)->px, P("0.40"));
  EXPECT_FALSE(b.apply_delta(Side::Yes, P("0.40"), Q("-11"))); // would go negative: out of sync
  EXPECT_FALSE(b.apply_delta(Side::No, P("0.50"), Q("-1")));   // unknown level
}

TEST(OrderBook, EmptySideMeansNoAsk) {
  OrderBook b;
  b.apply_snapshot({{P("0.40"), Q("10")}}, {});
  EXPECT_FALSE(b.best_ask(Side::Yes).has_value());  // nobody bids NO -> nobody sells YES
  EXPECT_EQ(b.best_ask(Side::No)->px, P("0.60"));
}

TEST(OrderBook, NullSidesParseAsEmpty) {
  auto b = parse_orderbook(nlohmann::json::parse(R"({"orderbook_fp":{"yes_dollars":null,"no_dollars":null}})"));
  EXPECT_FALSE(b.best_bid(Side::Yes));
  EXPECT_FALSE(b.best_ask(Side::No));
}
