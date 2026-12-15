#pragma once
// Kalshi trading fees (event contracts), from the official fee schedule:
//   taker fee = round_up( M_taker x 0.07   x C x P x (1 - P) )
//   maker fee = round_up( M_maker x 0.0175 x C x P x (1 - P) )
// C = contracts, P = price in dollars, M = per-series multiplier (usually 1).
// Fees peak at P = $0.50 and shrink toward $0.01 / $0.99.
//
// We compute it exactly with 128-bit integers, then round UP:
//   - to $0.0001 per fill (Kalshi's "centicent")
//   - and, for retail accounts, the whole order up to $0.01.
// Rounding up on every step makes our estimate slightly pessimistic, which is
// the safe direction for an arbitrage engine.
#include "kx/fixed_point.hpp"

namespace kx {

enum class FeeRounding { Centicent, Cent };

struct FeeModel {
  int taker_mult_milli = 1000;  // M_taker x 1000 (1.0 -> 1000)
  int maker_mult_milli = 0;     // M_maker x 1000
  FeeRounding order_rounding = FeeRounding::Cent;  // retail default

  // Fee for one fill of `qty` contracts at `px`, rounded up to $0.0001.
  Money taker_fill_fee(Price px, Qty qty) const;
  Money maker_fill_fee(Price px, Qty qty) const;

  // Final rounding applied once per order (sum of its fills).
  Money round_order(Money fills_total) const;
};

// Core formula, exposed for tests. coef_bp: 700 = 0.07, 175 = 0.0175.
Money quadratic_fee(int mult_milli, int coef_bp, Price px, Qty qty);

Money ceil_to(Money m, int64_t unit_raw);

}  // namespace kx
