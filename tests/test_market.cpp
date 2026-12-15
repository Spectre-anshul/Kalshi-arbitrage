#include <fstream>

#include <gtest/gtest.h>
#include <nlohmann/json.hpp>

#include "kx/market.hpp"

using namespace kx;

static nlohmann::json load(const std::string& name) {
  std::ifstream f(std::string(KX_FIXTURES) + "/" + name);
  return nlohmann::json::parse(f);
}

TEST(Market, ParsesPageAndCursor) {
  std::string cursor;
  auto ms = parse_markets_page(load("markets_page.json"), &cursor);
  ASSERT_EQ(ms.size(), 2u);
  EXPECT_EQ(cursor, "abc123");

  const auto& m = ms[0];
  EXPECT_EQ(m.ticker, "KXFED-26DEC-T4.25");
  EXPECT_EQ(m.event_ticker, "KXFED-26DEC");
  EXPECT_EQ(m.yes_bid->str(), "0.4200");
  EXPECT_EQ(m.yes_ask->str(), "0.4500");
  EXPECT_EQ(m.yes_spread()->str(), "0.0300");
  EXPECT_EQ(m.yes_ask_size->str(), "35.50");
  EXPECT_EQ(m.open_interest.str(), "450.00");
}

TEST(Market, ZeroBidAndDollarAskMeanNoQuote) {
  std::string cursor;
  auto ms = parse_markets_page(load("markets_page.json"), &cursor);
  const auto& m = ms[1];
  EXPECT_FALSE(m.yes_bid.has_value());
  EXPECT_FALSE(m.yes_ask.has_value());
  EXPECT_FALSE(m.no_bid.has_value());
  EXPECT_FALSE(m.yes_spread().has_value());
  EXPECT_FALSE(m.last_price.has_value());  // field missing entirely
}

TEST(Market, LastPageHasEmptyCursor) {
  std::string cursor = "stale";
  parse_markets_page(nlohmann::json{{"markets", nlohmann::json::array()}, {"cursor", ""}}, &cursor);
  EXPECT_TRUE(cursor.empty());
}
