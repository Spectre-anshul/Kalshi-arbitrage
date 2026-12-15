#include <fstream>

#include <gtest/gtest.h>
#include <nlohmann/json.hpp>

#include "kx/event.hpp"

using namespace kx;

TEST(Event, ParsesNestedMarkets) {
  std::ifstream f(std::string(KX_FIXTURES) + "/event_me.json");
  auto e = parse_event(nlohmann::json::parse(f).at("event"));
  EXPECT_EQ(e.series_ticker, "KXFEDDECISION");
  EXPECT_TRUE(e.mutually_exclusive);
  EXPECT_EQ(e.collateral_return_type, "MECNET");
  ASSERT_EQ(e.markets.size(), 2u);
  EXPECT_EQ(e.markets[1].yes_ask->str(), "0.6200");
}

TEST(Event, MissingFlagMeansNotExclusive) {
  auto e = parse_event(nlohmann::json{{"event_ticker", "X"}});
  EXPECT_FALSE(e.mutually_exclusive);
  EXPECT_TRUE(e.markets.empty());
}

TEST(Event, SeriesFeeMultiplier) {
  auto f = parse_series_fees(nlohmann::json::parse(R"({"series":{"fee_type":"quadratic","fee_multiplier":0.5}})"));
  EXPECT_EQ(f.taker_mult_milli, 500);
  auto d = parse_series_fees(nlohmann::json::parse(R"({"series":{}})"));
  EXPECT_EQ(d.taker_mult_milli, 1000);
  EXPECT_EQ(d.fee_type, "quadratic");
}
