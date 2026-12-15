#pragma once
// Fixed-point money and quantity types.
// Kalshi sends prices as dollar strings with up to 4 decimals ("0.1234")
// and contract counts with 2 decimals ("10.50"). We store both as integers
// so arithmetic is exact. No double ever touches a price.
#include <compare>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace kx {

template <int64_t Scale, int Decimals, class Tag>
struct Fixed {
  int64_t raw{0};  // value * Scale

  static constexpr int64_t kScale = Scale;
  static constexpr int kDecimals = Decimals;

  static constexpr Fixed from_raw(int64_t r) { return Fixed{r}; }
  static constexpr Fixed whole(int64_t units) { return Fixed{units * Scale}; }

  constexpr auto operator<=>(const Fixed&) const = default;
  constexpr Fixed operator+(Fixed o) const { return Fixed{raw + o.raw}; }
  constexpr Fixed operator-(Fixed o) const { return Fixed{raw - o.raw}; }
  constexpr Fixed& operator+=(Fixed o) { raw += o.raw; return *this; }
  constexpr Fixed& operator-=(Fixed o) { raw -= o.raw; return *this; }
  constexpr bool is_zero() const { return raw == 0; }

  std::string str() const;
};

struct PriceTag {};
struct QtyTag {};
struct MoneyTag {};

using Price = Fixed<10'000, 4, PriceTag>;     // 1 unit = $0.0001 (Kalshi's finest tick)
using Qty   = Fixed<100, 2, QtyTag>;          // 1 unit = 0.01 contracts
using Money = Fixed<1'000'000, 6, MoneyTag>;  // Price x Qty = $0.000001

inline constexpr Price kOneDollar = Price::whole(1);

// price * quantity, exact.
constexpr Money notional(Price p, Qty q) { return Money::from_raw(p.raw * q.raw); }

// Parse "0.4500", "12", "-3.25". Returns nullopt for junk or for more
// decimals than the type can hold (we refuse to silently round money).
std::optional<int64_t> parse_scaled(std::string_view s, int decimals);

std::optional<Price> parse_price(std::string_view s);
std::optional<Qty> parse_qty(std::string_view s);

std::string format_scaled(int64_t raw, int decimals);

template <int64_t S, int D, class T>
std::string Fixed<S, D, T>::str() const { return format_scaled(raw, D); }

}  // namespace kx
