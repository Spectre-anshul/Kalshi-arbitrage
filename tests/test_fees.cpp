#include <gtest/gtest.h>

#include "kx/fees.hpp"

using namespace kx;
static Price P(const char* s) { return *parse_price(s); }
static Qty Q(const char* s) { return *parse_qty(s); }

TEST(Fees, MatchesPublishedExamples) {
  // 0.07 x 100 x 0.50 x 0.50 = $1.75
  EXPECT_EQ(quadratic_fee(1000, 700, P("0.50"), Q("100")).str(), "1.750000");
  // 0.07 x 100 x 0.25 x 0.75 = $1.3125 (exact at centicent precision)
  EXPECT_EQ(quadratic_fee(1000, 700, P("0.25"), Q("100")).str(), "1.312500");
  // 0.07 x 100 x 0.10 x 0.90 = $0.63
  EXPECT_EQ(quadratic_fee(1000, 700, P("0.10"), Q("100")).str(), "0.630000");
}

TEST(Fees, RoundsUpNeverDown) {
  // 0.07 x 1 x 0.33 x 0.67 = 0.015477 -> centicent 0.0155 -> retail cent 0.02
  FeeModel retail;
  Money fill = retail.taker_fill_fee(P("0.33"), Q("1"));
  EXPECT_EQ(fill.str(), "0.015500");
  EXPECT_EQ(retail.round_order(fill).str(), "0.020000");
  FeeModel direct;
  direct.order_rounding = FeeRounding::Centicent;
  EXPECT_EQ(direct.round_order(fill).str(), "0.015500");
}

TEST(Fees, MultiplierAndMaker) {
  EXPECT_EQ(quadratic_fee(500, 700, P("0.50"), Q("100")).str(), "0.875000");   // half-fee series
  EXPECT_EQ(quadratic_fee(1000, 175, P("0.50"), Q("100")).str(), "0.437500");  // maker 0.0175
  FeeModel f;  // maker multiplier defaults to 0
  EXPECT_TRUE(f.maker_fill_fee(P("0.50"), Q("100")).is_zero());
}

TEST(Fees, ZeroAtTheEdgesAndForNothing) {
  EXPECT_TRUE(quadratic_fee(1000, 700, P("1.00"), Q("10")).is_zero());
  EXPECT_TRUE(quadratic_fee(1000, 700, P("0.50"), Q("0")).is_zero());
}

TEST(Fees, NoOverflowOnHugeOrders) {
  // 1,000,000 contracts at $0.50 -> $17,500
  EXPECT_EQ(quadratic_fee(1000, 700, P("0.50"), Q("1000000")).str(), "17500.000000");
}
