"""HTTP layer for Kavach: per-session state, market data access, paper trading and the streamed desk.

`server.py` wires these modules into FastAPI routes; all research logic lives in the `desk` package.
"""
