#include "kx/fees.hpp"

namespace kx {

Money ceil_to(Money m, int64_t unit) {
  if (m.raw <= 0) return Money{};
  return Money::from_raw(((m.raw + unit - 1) / unit) * unit);
}

Money quadratic_fee(int mult_milli, int coef_bp, Price px, Qty qty) {
  if (mult_milli <= 0 || qty.raw <= 0) return Money{};
  // fee$ = (mult/1e3) * (coef/1e4) * (C/1e2) * (P/1e4) * ((1e4-P)/1e4)
  //      = X / 1e17,  with X below. Round up to $0.0001 => units of 1e13.
  __extension__ typedef __int128 i128;  // 128-bit: C x P x (1-P) x coefs overflows int64
  const i128 x = i128(mult_milli) * coef_bp * qty.raw * px.raw * (Price::kScale - px.raw);
  if (x <= 0) return Money{};
  const i128 unit = i128(10'000'000'000'000LL);  // 1e13 -> $0.0001
  const i128 centicents = (x + unit - 1) / unit;
  return Money::from_raw(int64_t(centicents * 100));  // $0.0001 = 100 Money units
}

Money FeeModel::taker_fill_fee(Price px, Qty qty) const { return quadratic_fee(taker_mult_milli, 700, px, qty); }
Money FeeModel::maker_fill_fee(Price px, Qty qty) const { return quadratic_fee(maker_mult_milli, 175, px, qty); }

Money FeeModel::round_order(Money total) const {
  return order_rounding == FeeRounding::Cent ? ceil_to(total, 10'000) : ceil_to(total, 100);
}

}  // namespace kx
