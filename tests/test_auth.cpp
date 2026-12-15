#include <gtest/gtest.h>

#include <cstdio>
#include <cstdlib>
#include <string>

#include "kx/auth.hpp"

// Generates throwaway keys with the openssl CLI, signs, then verifies with the public key.
static bool sign_and_verify(const std::string& genkey_args, const std::string& verify_opts) {
  const std::string dir = ::testing::TempDir();
  const std::string pem = dir + "/k.pem", pub = dir + "/k.pub", msg = dir + "/m.txt", sig = dir + "/s.bin",
                    b64 = dir + "/s.b64";
  if (std::system(("openssl genpkey " + genkey_args + " -out " + pem + " 2>/dev/null").c_str())) return false;
  if (std::system(("openssl pkey -in " + pem + " -pubout -out " + pub).c_str()) != 0) return false;
  kx::Signer s("id", pem);
  const std::string message = "1765731000000GET/trade-api/ws/v2";
  FILE* f = std::fopen(msg.c_str(), "w"); std::fputs(message.c_str(), f); std::fclose(f);
  f = std::fopen(b64.c_str(), "w"); std::fputs((s.sign_message(message) + "\n").c_str(), f); std::fclose(f);
  if (std::system(("openssl base64 -d -A -in " + b64 + " -out " + sig).c_str()) != 0) return false;
  return std::system(("openssl pkeyutl -verify -pubin -inkey " + pub + " -rawin -in " + msg + " -sigfile " + sig +
                      " " + verify_opts + " >/dev/null 2>&1").c_str()) == 0;
}

TEST(Auth, Ed25519SignatureVerifies) { EXPECT_TRUE(sign_and_verify("-algorithm ed25519", "")); }

TEST(Auth, RsaPssSignatureVerifies) {
  EXPECT_TRUE(sign_and_verify("-algorithm RSA -pkeyopt rsa_keygen_bits:2048",
                              "-digest sha256 -pkeyopt rsa_padding_mode:pss -pkeyopt rsa_pss_saltlen:32"));
}

TEST(Auth, HeadersCarryKeyIdAndFreshTimestamp) {
  const std::string pem = ::testing::TempDir() + "/e.pem";
  ASSERT_EQ(std::system(("openssl genpkey -algorithm ed25519 -out " + pem).c_str()), 0);
  kx::Signer s("my-key", pem);
  auto h = s.sign("GET", "/trade-api/ws/v2");
  EXPECT_EQ(h.key_id, "my-key");
  EXPECT_LE(std::llabs(std::stoll(h.timestamp) - kx::now_ms()), 5000);
  EXPECT_FALSE(h.signature.empty());
}
