"""All settings come from environment variables, so no secret ends up in git."""
import os

DATABASE_URL = os.environ.get("KX_DATABASE_URL", "postgresql://kx:kx@localhost:5432/kalshi")

KALSHI_ENV = os.environ.get("KX_ENV", "prod")  # public market data is the same either way
REST_BASE = {
    "prod": "https://external-api.kalshi.com/trade-api/v2",
    "demo": "https://external-api.demo.kalshi.co/trade-api/v2",
}[KALSHI_ENV]

# Where the C++ binaries live (Lesson 7's agent calls them as tools).
CPP_BUILD_DIR = os.environ.get("KX_BUILD_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "build"))
