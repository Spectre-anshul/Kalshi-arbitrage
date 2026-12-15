#pragma once
// Kalshi API-key signing (Lesson 3, Step 2), now part of the project.
//   message   = timestamp_ms + METHOD + path
//   signature = base64( RSA-PSS-SHA256 or Ed25519 signature of message )
#include <memory>
#include <string>

namespace kx {

class Signer {
 public:
  // Loads a .pem private key. Throws std::runtime_error if it can't.
  Signer(std::string key_id, const std::string& pem_path);
  ~Signer();
  Signer(const Signer&) = delete;
  Signer& operator=(const Signer&) = delete;

  struct Headers {
    std::string key_id, timestamp, signature;
  };
  // Builds the 3 KALSHI-ACCESS-* header values for one request, signed now.
  Headers sign(const std::string& method, const std::string& path) const;

  // Exposed for tests: sign an arbitrary message.
  std::string sign_message(const std::string& message) const;

 private:
  std::string key_id_;
  void* key_;  // EVP_PKEY*, kept opaque so callers don't need OpenSSL headers
};

long long now_ms();

}  // namespace kx
