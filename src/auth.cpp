#include "kx/auth.hpp"

#include <chrono>
#include <cstdio>
#include <stdexcept>
#include <vector>

#include <openssl/evp.h>
#include <openssl/pem.h>
#include <openssl/rsa.h>

namespace kx {

namespace {
std::string to_base64(const std::vector<unsigned char>& bytes) {
  std::string out(4 * ((bytes.size() + 2) / 3), '\0');
  int n = EVP_EncodeBlock(reinterpret_cast<unsigned char*>(out.data()), bytes.data(), int(bytes.size()));
  out.resize(n);
  return out;
}
}  // namespace

long long now_ms() {
  using namespace std::chrono;
  return duration_cast<milliseconds>(system_clock::now().time_since_epoch()).count();
}

Signer::Signer(std::string key_id, const std::string& pem_path) : key_id_(std::move(key_id)), key_(nullptr) {
  FILE* f = std::fopen(pem_path.c_str(), "r");
  if (!f) throw std::runtime_error("cannot open key file " + pem_path);
  key_ = PEM_read_PrivateKey(f, nullptr, nullptr, nullptr);
  std::fclose(f);
  if (!key_) throw std::runtime_error(pem_path + " is not a valid private key");
}

Signer::~Signer() { EVP_PKEY_free(static_cast<EVP_PKEY*>(key_)); }

std::string Signer::sign_message(const std::string& message) const {
  auto* key = static_cast<EVP_PKEY*>(key_);
  EVP_MD_CTX* ctx = EVP_MD_CTX_new();
  EVP_PKEY_CTX* pctx = nullptr;
  const bool is_rsa = EVP_PKEY_base_id(key) == EVP_PKEY_RSA;
  bool ok = EVP_DigestSignInit(ctx, &pctx, is_rsa ? EVP_sha256() : nullptr, nullptr, key) == 1;
  if (ok && is_rsa) {
    ok = EVP_PKEY_CTX_set_rsa_padding(pctx, RSA_PKCS1_PSS_PADDING) == 1 &&
         EVP_PKEY_CTX_set_rsa_pss_saltlen(pctx, RSA_PSS_SALTLEN_DIGEST) == 1;
  }
  size_t len = 0;
  const auto* msg = reinterpret_cast<const unsigned char*>(message.data());
  ok = ok && EVP_DigestSign(ctx, nullptr, &len, msg, message.size()) == 1;
  std::vector<unsigned char> sig(len);
  ok = ok && EVP_DigestSign(ctx, sig.data(), &len, msg, message.size()) == 1;
  EVP_MD_CTX_free(ctx);
  if (!ok) throw std::runtime_error("signing failed");
  sig.resize(len);
  return to_base64(sig);
}

Signer::Headers Signer::sign(const std::string& method, const std::string& path) const {
  const std::string ts = std::to_string(now_ms());
  return {key_id_, ts, sign_message(ts + method + path)};
}

}  // namespace kx
