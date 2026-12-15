#include "kx/fixed_point.hpp"

#include <cstdlib>

namespace kx {

std::optional<int64_t> parse_scaled(std::string_view s, int decimals) {
  if (s.empty()) return std::nullopt;
  bool neg = false;
  if (s.front() == '-' || s.front() == '+') {
    neg = s.front() == '-';
    s.remove_prefix(1);
    if (s.empty()) return std::nullopt;
  }
  int64_t whole = 0, frac = 0;
  int frac_digits = 0;
  bool seen_dot = false, seen_digit = false;
  for (char c : s) {
    if (c == '.') {
      if (seen_dot) return std::nullopt;
      seen_dot = true;
      continue;
    }
    if (c < '0' || c > '9') return std::nullopt;
    seen_digit = true;
    if (!seen_dot) {
      if (whole > (INT64_MAX / 10) - 10) return std::nullopt;  // overflow guard
      whole = whole * 10 + (c - '0');
    } else {
      if (frac_digits == decimals) {
        if (c != '0') return std::nullopt;  // would lose precision
        continue;                           // trailing zeros are fine
      }
      frac = frac * 10 + (c - '0');
      ++frac_digits;
    }
  }
  if (!seen_digit) return std::nullopt;
  int64_t scale = 1;
  for (int i = 0; i < decimals; ++i) scale *= 10;
  for (int i = frac_digits; i < decimals; ++i) frac *= 10;
  int64_t v = whole * scale + frac;
  return neg ? -v : v;
}

std::optional<Price> parse_price(std::string_view s) {
  auto v = parse_scaled(s, Price::kDecimals);
  if (!v) return std::nullopt;
  return Price::from_raw(*v);
}

std::optional<Qty> parse_qty(std::string_view s) {
  auto v = parse_scaled(s, Qty::kDecimals);
  if (!v) return std::nullopt;
  return Qty::from_raw(*v);
}

std::string format_scaled(int64_t raw, int decimals) {
  int64_t scale = 1;
  for (int i = 0; i < decimals; ++i) scale *= 10;
  const bool neg = raw < 0;
  uint64_t a = neg ? uint64_t(0) - uint64_t(raw) : uint64_t(raw);
  std::string frac = std::to_string(a % uint64_t(scale));
  frac.insert(0, size_t(decimals) - frac.size(), '0');
  return (neg ? "-" : "") + std::to_string(a / uint64_t(scale)) + (decimals ? "." + frac : "");
}

}  // namespace kx
