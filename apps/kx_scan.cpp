// kx_scan: pull open markets, show the most liquid ones, and inspect one book.
//   ./kx_scan                 -> production, top 15 markets by 24h volume
//   ./kx_scan --demo          -> demo environment
//   ./kx_scan TICKER [QTY]    -> also walk TICKER's book to buy QTY YES
#include <algorithm>
#include <cstring>
#include <iomanip>
#include <iostream>

#include "kx/kalshi_client.hpp"

using namespace kx;

static std::string opt(const std::optional<Price>& p) { return p ? p->str() : "  --  "; }

int main(int argc, char** argv) {
  std::string base = kProdBaseUrl, ticker;
  Qty want = Qty::whole(10);
  for (int i = 1; i < argc; ++i) {
    if (!std::strcmp(argv[i], "--demo")) base = kDemoBaseUrl;
    else if (ticker.empty()) ticker = argv[i];
    else if (auto q = parse_qty(argv[i])) want = *q;
  }

  try {
    KalshiClient api(base);
    std::cout << "Exchange status: " << api.exchange_status().dump() << "\n\n";

    auto markets = api.list_markets({{"status", "open"}, {"mve_filter", "exclude"}}, /*max_pages=*/3);
    std::cout << "Fetched " << markets.size() << " open markets\n";

    int no_quotes = 0;
    for (const auto& m : markets) no_quotes += (!m.yes_bid && !m.yes_ask);
    std::cout << "  of which " << no_quotes << " have no YES bid and no YES ask\n\n";

    std::sort(markets.begin(), markets.end(),
              [](const Market& a, const Market& b) { return a.volume_24h > b.volume_24h; });
    std::cout << std::left << std::setw(36) << "ticker" << " yes_bid  yes_ask  spread   vol_24h\n";
    for (size_t i = 0; i < std::min<size_t>(15, markets.size()); ++i) {
      const auto& m = markets[i];
      std::cout << std::setw(36) << m.ticker.substr(0, 35) << " " << opt(m.yes_bid) << "   "
                << opt(m.yes_ask) << "   " << opt(m.yes_spread()) << "   " << m.volume_24h.str() << "\n";
    }

    if (ticker.empty() && !markets.empty()) ticker = markets.front().ticker;
    if (ticker.empty()) return 0;

    std::cout << "\nOrder book for " << ticker << "\n";
    OrderBook book = api.orderbook(ticker);
    for (Side s : {Side::Yes, Side::No}) {
      auto bb = book.best_bid(s), ba = book.best_ask(s);
      std::cout << "  " << to_string(s) << ": best bid " << (bb ? bb->px.str() + " x " + bb->qty.str() : "none")
                << " | best ask " << (ba ? ba->px.str() + " x " + ba->qty.str() : "none")
                << " | levels " << book.bids(s).size() << ", depth " << book.depth(s).str() << "\n";
    }

    auto f = book.cost_to_buy(Side::Yes, want);
    std::cout << "\nBuy " << want.str() << " YES: filled " << f.filled.str() << ", cost $" << f.cost.str()
              << ", worst price " << opt(f.worst_px) << ", levels " << f.levels_used
              << (f.complete ? "" : "  (NOT enough depth)") << "\n";
  } catch (const std::exception& e) {
    std::cerr << "error: " << e.what() << "\n";
    return 1;
  }
}
