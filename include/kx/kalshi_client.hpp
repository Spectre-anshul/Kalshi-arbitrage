#pragma once
// Minimal, blocking Kalshi REST client over libcurl.
// Public market-data endpoints only (no API key needed yet).
#include <string>
#include <utility>
#include <vector>

#include <nlohmann/json.hpp>

#include "kx/event.hpp"
#include "kx/market.hpp"
#include "kx/order_book.hpp"

namespace kx {

inline constexpr const char* kProdBaseUrl = "https://external-api.kalshi.com/trade-api/v2";
inline constexpr const char* kDemoBaseUrl = "https://external-api.demo.kalshi.co/trade-api/v2";

using Query = std::vector<std::pair<std::string, std::string>>;

class KalshiClient {
 public:
  explicit KalshiClient(std::string base_url = kProdBaseUrl);
  ~KalshiClient();
  KalshiClient(const KalshiClient&) = delete;
  KalshiClient& operator=(const KalshiClient&) = delete;

  // GET base_url + path. Retries 429 / 5xx with exponential backoff.
  nlohmann::json get(const std::string& path, const Query& query = {});

  // Follows the cursor until it is empty or max_pages is hit.
  std::vector<Market> list_markets(const Query& filters, int max_pages = 5, int page_size = 1000);

  Market market(const std::string& ticker);
  OrderBook orderbook(const std::string& ticker, int depth = 0);
  nlohmann::json exchange_status();

  // Lesson 2
  std::vector<Event> list_events(const Query& filters, int max_pages = 5, int page_size = 200);
  Event event(const std::string& event_ticker);  // with nested markets
  SeriesFees series_fees(const std::string& series_ticker);

 private:
  std::string base_url_;
  void* curl_;  // CURL*, kept opaque so callers don't need curl headers
};

}  // namespace kx
