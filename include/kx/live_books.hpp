#pragma once
// Live order books for MANY markets, fed by Kalshi's orderbook_delta channel.
// No network code here, so it is fully testable with recorded messages.
//
// Important: Kalshi's `seq` counts messages per SUBSCRIPTION (sid), not per
// market. With 5 markets on one subscription, their snapshots and deltas share
// one counter. So one lost message means we can't tell WHICH book is wrong,
// and every book on that subscription becomes untrusted.
#include <map>
#include <string>
#include <string_view>
#include <vector>

#include "kx/order_book.hpp"

namespace kx {

enum class FeedEvent { Ignored, Snapshot, Delta, Gap, Corrupt, Error };
const char* to_string(FeedEvent e);

struct FeedResult {
  FeedEvent event = FeedEvent::Ignored;
  std::string ticker;  // which book changed (Snapshot / Delta)
  std::string detail;  // human-readable reason for Gap / Corrupt / Error
};

class LiveBooks {
 public:
  explicit LiveBooks(const std::vector<std::string>& tickers);

  // Feed one raw WebSocket text message.
  FeedResult on_message(std::string_view text);

  // True once every market has a snapshot and no gap has happened.
  bool all_in_sync() const;
  bool broken() const { return broken_; }

  // Forget everything (call before reconnecting).
  void reset();

  const OrderBook& book(const std::string& ticker) const { return books_.at(ticker).book; }
  bool has_snapshot(const std::string& ticker) const {
    auto it = books_.find(ticker);
    return it != books_.end() && it->second.have_snapshot;
  }
  int64_t messages() const { return messages_; }

 private:
  struct Entry {
    OrderBook book;
    bool have_snapshot = false;
  };
  bool check_seq(int64_t sid, int64_t seq, FeedResult& r);

  std::map<std::string, Entry> books_;
  std::map<int64_t, int64_t> last_seq_;  // sid -> last seq seen
  bool broken_ = false;
  int64_t messages_ = 0;
};

}  // namespace kx
