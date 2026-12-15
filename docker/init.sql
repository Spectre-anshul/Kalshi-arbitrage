-- Runs once when the database container is first created.
CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS vector SCHEMA extensions;
ALTER DATABASE kalshi SET search_path = public, extensions;
CREATE DATABASE kalshi_test OWNER kx;
\c kalshi_test
CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS vector SCHEMA extensions;
ALTER DATABASE kalshi_test SET search_path = public, extensions;
