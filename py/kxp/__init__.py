"""kxp: the Python half of the platform (data, ML, RAG, agent, paper trading, web).

The C++ half (../) owns the hot path: order books, live feed, arbitrage math.
Python owns everything that is slower and benefits from libraries.
"""
