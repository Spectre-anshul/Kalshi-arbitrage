#include "kx/kalshi_client.hpp"

#include <chrono>
#include <stdexcept>
#include <thread>

#include <curl/curl.h>

namespace kx {
namespace {

struct CurlGlobal {
  CurlGlobal() { curl_global_init(CURL_GLOBAL_DEFAULT); }
  ~CurlGlobal() { curl_global_cleanup(); }
};

size_t write_cb(char* data, size_t size, size_t n, void* user) {
  static_cast<std::string*>(user)->append(data, size * n);
  return size * n;
}

std::string build_url(CURL* c, const std::string& base, const std::string& path, const Query& q) {
  std::string url = base + path;
  char sep = '?';
  for (const auto& [k, v] : q) {
    char* ek = curl_easy_escape(c, k.c_str(), int(k.size()));
    char* ev = curl_easy_escape(c, v.c_str(), int(v.size()));
    url += sep;
    url += ek;
    url += '=';
    url += ev;
    curl_free(ek);
    curl_free(ev);
    sep = '&';
  }
  return url;
}

}  // namespace

KalshiClient::KalshiClient(std::string base_url) : base_url_(std::move(base_url)) {
  static CurlGlobal global;  // initialised once, thread-safe since C++11
  curl_ = curl_easy_init();
  if (!curl_) throw std::runtime_error("curl_easy_init failed");
}

KalshiClient::~KalshiClient() { curl_easy_cleanup(static_cast<CURL*>(curl_)); }

nlohmann::json KalshiClient::get(const std::string& path, const Query& query) {
  CURL* c = static_cast<CURL*>(curl_);
  const std::string url = build_url(c, base_url_, path, query);

  auto backoff = std::chrono::milliseconds(250);
  for (int attempt = 0; attempt < 5; ++attempt) {
    std::string body;
    curl_easy_reset(c);
    curl_easy_setopt(c, CURLOPT_URL, url.c_str());
    curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, write_cb);
    curl_easy_setopt(c, CURLOPT_WRITEDATA, &body);
    curl_easy_setopt(c, CURLOPT_TIMEOUT, 15L);
    curl_easy_setopt(c, CURLOPT_USERAGENT, "kalshi-lab/0.1");
    curl_easy_setopt(c, CURLOPT_ACCEPT_ENCODING, "");  // allow gzip

    CURLcode rc = curl_easy_perform(c);
    long status = 0;
    curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &status);

    const bool retryable = rc != CURLE_OK || status == 429 || status >= 500;
    if (!retryable) {
      if (status != 200)
        throw std::runtime_error("GET " + path + " -> HTTP " + std::to_string(status) + ": " + body.substr(0, 300));
      return nlohmann::json::parse(body);
    }
    std::this_thread::sleep_for(backoff);
    backoff *= 2;
  }
  throw std::runtime_error("GET " + path + " failed after retries");
}

std::vector<Market> KalshiClient::list_markets(const Query& filters, int max_pages, int page_size) {
  std::vector<Market> all;
  std::string cursor;
  for (int page = 0; page < max_pages; ++page) {
    Query q = filters;
    q.emplace_back("limit", std::to_string(page_size));
    if (!cursor.empty()) q.emplace_back("cursor", cursor);
    auto batch = parse_markets_page(get("/markets", q), &cursor);
    all.insert(all.end(), batch.begin(), batch.end());
    if (cursor.empty()) break;
  }
  return all;
}

Market KalshiClient::market(const std::string& ticker) {
  auto j = get("/markets/" + ticker);
  return parse_market(j.at("market"));
}

OrderBook KalshiClient::orderbook(const std::string& ticker, int depth) {
  Query q;
  if (depth > 0) q.emplace_back("depth", std::to_string(depth));
  return parse_orderbook(get("/markets/" + ticker + "/orderbook", q));
}

std::vector<Event> KalshiClient::list_events(const Query& filters, int max_pages, int page_size) {
  std::vector<Event> all;
  std::string cursor;
  for (int page = 0; page < max_pages; ++page) {
    Query q = filters;
    q.emplace_back("limit", std::to_string(page_size));
    q.emplace_back("with_nested_markets", "true");
    if (!cursor.empty()) q.emplace_back("cursor", cursor);
    auto batch = parse_events_page(get("/events", q), &cursor);
    all.insert(all.end(), batch.begin(), batch.end());
    if (cursor.empty()) break;
  }
  return all;
}

Event KalshiClient::event(const std::string& event_ticker) {
  return parse_event(get("/events/" + event_ticker, {{"with_nested_markets", "true"}}).at("event"));
}

SeriesFees KalshiClient::series_fees(const std::string& series_ticker) {
  return parse_series_fees(get("/series/" + series_ticker));
}

nlohmann::json KalshiClient::exchange_status() { return get("/exchange/status"); }

}  // namespace kx
