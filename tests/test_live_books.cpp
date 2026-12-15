#include <gtest/gtest.h>

#include "kx/basket.hpp"
#include "kx/live_books.hpp"

using namespace kx;

namespace {
std::string snap(int seq, const std::string& t, const std::string& yes, const std::string& no) {
  std::string m = R"({"type":"orderbook_snapshot","sid":1,"seq":)" + std::to_string(seq) +
                  R"(,"msg":{"market_ticker":")" + t + "\"";
  if (!yes.empty()) m += R"(,"yes_dollars_fp":)" + yes;
  if (!no.empty()) m += R"(,"no_dollars_fp":)" + no;
  return m + "}}";
}
std::string delta(int seq, const std::string& t, const char* side, const char* px, const char* d) {
  return R"({"type":"orderbook_delta","sid":1,"seq":)" + std::to_string(seq) + R"(,"msg":{"market_ticker":")" + t +
         R"(","price_dollars":")" + px + R"(","delta_fp":")" + d + R"(","side":")" + side + R"("}})";
}
}  // namespace

TEST(LiveBooks, WaitsForEverySnapshot) {
  LiveBooks lb({"A", "B"});
  EXPECT_EQ(lb.on_message(R"({"type":"subscribed","id":1,"msg":{"channel":"orderbook_delta","sid":1}})").event,
            FeedEvent::Ignored);
  EXPECT_EQ(lb.on_message(snap(1, "A", R"([["0.4000","10.00"]])", R"([["0.5500","20.00"]])")).event,
            FeedEvent::Snapshot);
  EXPECT_FALSE(lb.all_in_sync());
  lb.on_message(snap(2, "B", "", R"([["0.5000","5.00"]])"));  // YES side missing = empty
  EXPECT_TRUE(lb.all_in_sync());
  EXPECT_FALSE(lb.book("B").best_bid(Side::Yes).has_value());
  EXPECT_EQ(lb.book("A").best_ask(Side::Yes)->px.str(), "0.4500");
}

TEST(LiveBooks, AppliesDeltasAndRemovesEmptyLevels) {
  LiveBooks lb({"A"});
  lb.on_message(snap(1, "A", R"([["0.4000","10.00"]])", R"([["0.5500","20.00"]])"));
  EXPECT_EQ(lb.on_message(delta(2, "A", "no", "0.5600", "2.50")).event, FeedEvent::Delta);
  EXPECT_EQ(lb.book("A").best_ask(Side::Yes)->px.str(), "0.4400");
  EXPECT_EQ(lb.book("A").best_ask(Side::Yes)->qty.str(), "2.50");
  lb.on_message(delta(3, "A", "no", "0.5600", "-2.50"));
  EXPECT_EQ(lb.book("A").best_ask(Side::Yes)->px.str(), "0.4500");
}

TEST(LiveBooks, GapOnSharedSidBreaksEveryBook) {
  LiveBooks lb({"A", "B"});
  lb.on_message(snap(1, "A", R"([["0.4000","10.00"]])", ""));
  lb.on_message(snap(2, "B", R"([["0.4000","10.00"]])", ""));
  auto r = lb.on_message(delta(4, "A", "yes", "0.4100", "1.00"));  // seq 3 lost
  EXPECT_EQ(r.event, FeedEvent::Gap);
  EXPECT_FALSE(lb.all_in_sync());
  EXPECT_EQ(lb.on_message(delta(5, "B", "yes", "0.4100", "1.00")).event, FeedEvent::Ignored);
  lb.reset();
  EXPECT_FALSE(lb.broken());
}

TEST(LiveBooks, NegativeQuantityIsCorrupt) {
  LiveBooks lb({"A"});
  lb.on_message(snap(1, "A", R"([["0.4000","10.00"]])", ""));
  EXPECT_EQ(lb.on_message(delta(2, "A", "yes", "0.4000", "-11.00")).event, FeedEvent::Corrupt);
}

TEST(LiveBooks, ErrorMessageSurfaces) {
  LiveBooks lb({"A"});
  auto r = lb.on_message(R"({"id":1,"type":"error","msg":{"code":6,"msg":"Already subscribed"}})");
  EXPECT_EQ(r.event, FeedEvent::Error);
}

// End to end: a delta turns a losing YES basket into a winning one.
TEST(LiveBooks, LiveDeltaCreatesBasketArb) {
  LiveBooks lb({"A", "B", "C"});
  // YES asks: A 0.35, B 0.35, C 0.35 = $1.05 -> no arb
  lb.on_message(snap(1, "A", "", R"([["0.6500","100.00"]])"));
  lb.on_message(snap(2, "B", "", R"([["0.6500","100.00"]])"));
  lb.on_message(snap(3, "C", "", R"([["0.6500","100.00"]])"));
  auto spec = [&] {
    BasketSpec s;
    s.kind = "yes_basket";
    for (const char* t : {"A", "B", "C"}) s.legs.push_back({t, Side::Yes, &lb.book(t)});
    return s;
  };
  FeeModel fees;
  EXPECT_EQ(evaluate(spec(), fees).verdict, Verdict::Rejected);
  // Someone bids 0.80 NO on C -> YES ask on C drops to 0.20 for 50 contracts: total 0.90
  lb.on_message(delta(4, "C", "no", "0.8000", "50.00"));
  auto opp = evaluate(spec(), fees);
  EXPECT_NE(opp.verdict, Verdict::Rejected);
  EXPECT_EQ(opp.top_of_book_cost.str(), "0.9000");
  EXPECT_EQ(opp.qty.str(), "50.00");
}
