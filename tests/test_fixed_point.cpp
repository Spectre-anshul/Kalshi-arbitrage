#include <gtest/gtest.h>

#include "kx/fixed_point.hpp"

using namespace kx;

TEST(FixedPoint, ParsesKalshiStrings) {
  EXPECT_EQ(parse_price("0.4500")->raw, 4500);
  EXPECT_EQ(parse_price("0.45")->raw, 4500);
  EXPECT_EQ(parse_price("1")->raw, 10000);
  EXPECT_EQ(parse_price("0.0001")->raw, 1);  // sub-cent tick
  EXPECT_EQ(parse_qty("10.50")->raw, 1050);
  EXPECT_EQ(parse_qty("-3.25")->raw, -325);   // deltas can be negative
}

TEST(FixedPoint, RefusesToRoundMoney) {
  EXPECT_FALSE(parse_price("0.12345"));      // 5 decimals: would lose precision
  EXPECT_TRUE(parse_price("0.123400"));      // extra zeros are harmless
  EXPECT_FALSE(parse_price(""));
  EXPECT_FALSE(parse_price("abc"));
  EXPECT_FALSE(parse_price("0.1.2"));
  EXPECT_FALSE(parse_price("-"));
}

TEST(FixedPoint, ExactArithmetic) {
  // The classic float trap: 0.1 + 0.2 != 0.3 in double. Not here.
  EXPECT_EQ(*parse_price("0.1") + *parse_price("0.2"), *parse_price("0.3"));
  // 35.50 contracts at $0.4500 = $15.975000 exactly.
  EXPECT_EQ(notional(*parse_price("0.45"), *parse_qty("35.5")).str(), "15.975000");
}

TEST(FixedPoint, Formats) {
  EXPECT_EQ(Price::from_raw(4500).str(), "0.4500");
  EXPECT_EQ(Qty::from_raw(-325).str(), "-3.25");
  EXPECT_EQ(Price::from_raw(0).str(), "0.0000");
}
