#include <gtest/gtest.h>

#include "kx/arb_watcher.hpp"

using namespace kx;

namespace {
std::string snap(int seq, const char* t, const char* no_px, const char* no_qty) {
  return std::string(R"({"type":"orderbook_snapshot","sid":1,"seq":)") + std::to_string(seq) +
         R"(,"msg":{"market_ticker":")" + t + R"(","no_dollars_fp":[[")" + no_px + R"(",")" + no_qty + R"("]]}})";
}
std::string delta(int seq, const char* t, const char* px, const char* d) {
  return std::string(R"({"type":"orderbook_delta","sid":1,"seq":)") + std::to_string(seq) +
         R"(,"msg":{"market_ticker":")" + t + R"(","price_dollars":")" + px + R"(","delta_fp":")" + d +
         R"(","side":"no"}})";
}
struct Rig {
  ArbWatcher w{{{"E", {"A", "B", "C"}, 1000}}};
  LiveBooks b{w.all_tickers()};
  std::vector<Signal> feed(const std::string& raw, int64_t t) {
    auto r = b.on_message(raw);
    return w.on_book_change(b, r.ticker, t);
  }
};
}  // namespace

TEST(ArbWatcher, SilentUntilEveryLegHasABook) {
  Rig r;
  EXPECT_TRUE(r.feed(snap(1, "A", "0.6500", "100.00"), 0).empty());
  EXPECT_TRUE(r.feed(snap(2, "B", "0.6500", "100.00"), 0).empty());
  auto s = r.feed(snap(3, "C", "0.6500", "100.00"), 0);
  ASSERT_EQ(s.size(), 2u);  // first answer for yes_basket and no_basket
  EXPECT_EQ(s[0].kind, "yes_basket");
  EXPECT_EQ(s[0].verdict, Verdict::Rejected);
}

TEST(ArbWatcher, EpisodeMeasuresHowLongTheArbLasted) {
  Rig r;
  r.feed(snap(1, "A", "0.6500", "100.00"), 0);
  r.feed(snap(2, "B", "0.6500", "100.00"), 0);
  r.feed(snap(3, "C", "0.6500", "100.00"), 0);
  auto s = r.feed(delta(4, "C", "0.8000", "50.00"), 1000);  // YES basket now costs 0.90
  ASSERT_EQ(s.size(), 1u);
  EXPECT_NE(s[0].verdict, Verdict::Rejected);
  EXPECT_TRUE(r.feed(delta(5, "A", "0.1000", "1.00"), 1200).empty());  // deep level: nothing changes
  r.feed(delta(6, "C", "0.8000", "-50.00"), 1600);                       // arb gone
  auto eps = r.w.take_finished();
  ASSERT_EQ(eps.size(), 1u);
  EXPECT_EQ(eps[0].kind, "yes_basket");
  EXPECT_EQ(eps[0].end_ms - eps[0].start_ms, 600);
  EXPECT_EQ(eps[0].qty_at_max.str(), "50.00");
  EXPECT_EQ(eps[0].updates, 2);
}

TEST(ArbWatcher, DisconnectClosesOpenEpisodes) {
  Rig r;
  r.feed(snap(1, "A", "0.6500", "100.00"), 0);
  r.feed(snap(2, "B", "0.6500", "100.00"), 0);
  r.feed(snap(3, "C", "0.8000", "100.00"), 500);
  r.w.on_disconnect(900);
  auto eps = r.w.take_finished();
  ASSERT_EQ(eps.size(), 1u);
  EXPECT_EQ(eps[0].end_ms, 900);
}
