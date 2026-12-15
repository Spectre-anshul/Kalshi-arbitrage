#pragma once
// Blocking, authenticated Kalshi WebSocket (Lesson 3, Step 3), now a class.
// Boost.Beast is hidden behind a pointer, so including this header is cheap.
#include <memory>
#include <string>
#include <vector>

#include "kx/auth.hpp"

namespace kx {

inline constexpr const char* kProdWsHost = "external-api-ws.kalshi.com";
inline constexpr const char* kDemoWsHost = "external-api-ws.demo.kalshi.co";

class KalshiWs {
 public:
  KalshiWs(std::string host, const Signer& signer);
  ~KalshiWs();

  void connect();                                              // TCP + TLS + signed handshake
  void subscribe_orderbooks(const std::vector<std::string>& tickers, int id = 1);
  std::string read();                                          // blocks until one message
  void close();

 private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};

}  // namespace kx
