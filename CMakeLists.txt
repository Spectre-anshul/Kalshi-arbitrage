cmake_minimum_required(VERSION 3.20)
project(kalshi_lab LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

option(KX_SANITIZE "Build with AddressSanitizer + UBSan" OFF)
if(KX_SANITIZE)
  add_compile_options(-fsanitize=address,undefined -fno-omit-frame-pointer)
  add_link_options(-fsanitize=address,undefined)
endif()
add_compile_options(-Wall -Wextra -Wpedantic)

include(FetchContent)

# --- nlohmann/json: use system copy if present, otherwise download ---
find_package(nlohmann_json 3.11 QUIET)
if(NOT nlohmann_json_FOUND)
  FetchContent_Declare(json URL https://github.com/nlohmann/json/releases/download/v3.11.3/json.tar.xz)
  FetchContent_MakeAvailable(json)
endif()

# --- libcurl: must be installed on the system (see README) ---
find_package(CURL REQUIRED)

# --- Core library: no network code, so it is fast to test ---
add_library(kx_core
  src/fixed_point.cpp
  src/market.cpp
  src/order_book.cpp
  src/fees.cpp
  src/event.cpp
  src/basket.cpp
  src/live_books.cpp
  src/arb_watcher.cpp)
target_include_directories(kx_core PUBLIC include)
target_link_libraries(kx_core PUBLIC nlohmann_json::nlohmann_json)

# --- REST client: the only part that touches the network ---
add_library(kx_rest src/kalshi_client.cpp)
target_link_libraries(kx_rest PUBLIC kx_core CURL::libcurl)

# --- Lesson 3: signing + WebSocket (OpenSSL + header-only Boost.Beast) ---
find_package(OpenSSL REQUIRED)
find_package(Boost 1.74 REQUIRED)
find_package(Threads REQUIRED)
add_library(kx_auth src/auth.cpp)
target_include_directories(kx_auth PUBLIC include)
target_link_libraries(kx_auth PUBLIC OpenSSL::Crypto)
add_library(kx_ws src/kalshi_ws.cpp)
target_link_libraries(kx_ws PUBLIC kx_auth kx_core Boost::boost OpenSSL::SSL Threads::Threads)

add_executable(kx_scan apps/kx_scan.cpp)
target_link_libraries(kx_scan PRIVATE kx_rest)

add_executable(kx_arb apps/kx_arb.cpp)
target_link_libraries(kx_arb PRIVATE kx_rest)

add_executable(kx_live_arb apps/kx_live_arb.cpp)
target_link_libraries(kx_live_arb PRIVATE kx_rest kx_ws)

add_executable(kx_event_arb apps/kx_event_arb.cpp)
target_link_libraries(kx_event_arb PRIVATE kx_rest)

add_executable(kx_replay apps/kx_replay.cpp)
target_link_libraries(kx_replay PRIVATE kx_core)

# --- Tests ---
enable_testing()
find_package(GTest QUIET)
if(NOT GTest_FOUND)
  FetchContent_Declare(googletest URL https://github.com/google/googletest/archive/refs/tags/v1.14.0.tar.gz)
  set(gtest_force_shared_crt ON CACHE BOOL "" FORCE)
  FetchContent_MakeAvailable(googletest)
endif()
add_executable(kx_tests tests/test_fixed_point.cpp tests/test_market.cpp tests/test_order_book.cpp
  tests/test_fees.cpp tests/test_event.cpp tests/test_basket.cpp
  tests/test_live_books.cpp tests/test_auth.cpp tests/test_arb_watcher.cpp)
target_link_libraries(kx_tests PRIVATE kx_core kx_auth GTest::gtest_main)
target_compile_definitions(kx_tests PRIVATE KX_FIXTURES="${CMAKE_CURRENT_SOURCE_DIR}/tests/fixtures")
include(GoogleTest)
gtest_discover_tests(kx_tests)
