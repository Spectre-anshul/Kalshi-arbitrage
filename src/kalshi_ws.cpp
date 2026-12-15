#include "kx/kalshi_ws.hpp"

#include <boost/asio/connect.hpp>
#include <boost/asio/ip/tcp.hpp>
#include <boost/asio/ssl.hpp>
#include <boost/beast/core.hpp>
#include <boost/beast/websocket.hpp>
#include <boost/beast/websocket/ssl.hpp>
#include <nlohmann/json.hpp>

namespace kx {

namespace net = boost::asio;
namespace ssl = boost::asio::ssl;
namespace beast = boost::beast;
namespace websocket = boost::beast::websocket;
using tcp = boost::asio::ip::tcp;

static constexpr const char* kWsPath = "/trade-api/ws/v2";

struct KalshiWs::Impl {
  std::string host;
  const Signer& signer;
  net::io_context ioc;
  ssl::context tls{ssl::context::tls_client};
  std::unique_ptr<websocket::stream<ssl::stream<tcp::socket>>> ws;

  Impl(std::string h, const Signer& s) : host(std::move(h)), signer(s) {
    tls.set_default_verify_paths();
    tls.set_verify_mode(ssl::verify_peer);
  }
};

KalshiWs::KalshiWs(std::string host, const Signer& signer) : impl_(std::make_unique<Impl>(std::move(host), signer)) {}
KalshiWs::~KalshiWs() {
  try { close(); } catch (...) {}
}

void KalshiWs::connect() {
  auto& I = *impl_;
  I.ws = std::make_unique<websocket::stream<ssl::stream<tcp::socket>>>(I.ioc, I.tls);
  tcp::resolver resolver{I.ioc};
  net::connect(beast::get_lowest_layer(*I.ws), resolver.resolve(I.host, "443"));
  SSL_set_tlsext_host_name(I.ws->next_layer().native_handle(), I.host.c_str());
  I.ws->next_layer().set_verify_callback(ssl::host_name_verification(I.host));
  I.ws->next_layer().handshake(ssl::stream_base::client);

  const auto h = I.signer.sign("GET", kWsPath);
  I.ws->set_option(websocket::stream_base::decorator([h](websocket::request_type& req) {
    req.set("KALSHI-ACCESS-KEY", h.key_id);
    req.set("KALSHI-ACCESS-TIMESTAMP", h.timestamp);
    req.set("KALSHI-ACCESS-SIGNATURE", h.signature);
  }));
  I.ws->handshake(I.host, kWsPath);
}

void KalshiWs::subscribe_orderbooks(const std::vector<std::string>& tickers, int id) {
  nlohmann::json sub = {{"id", id},
                        {"cmd", "subscribe"},
                        {"params", {{"channels", {"orderbook_delta"}}, {"market_tickers", tickers}}}};
  impl_->ws->write(net::buffer(sub.dump()));
}

std::string KalshiWs::read() {
  beast::flat_buffer buf;
  impl_->ws->read(buf);
  return beast::buffers_to_string(buf.data());
}

void KalshiWs::close() {
  auto& ws = impl_->ws;
  if (ws && ws->is_open()) ws->close(websocket::close_code::normal);
  ws.reset();
}

}  // namespace kx
