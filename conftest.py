"""Force dev in-memory stores for pytest regardless of local .env.

Tests must never hit the developer's real Postgres (Neon) by accident.
Opt into live-Postgres store tests explicitly with
AUTOCOMPUTE_TEST_DATABASE_URL (see test_postgres_stores.py).
"""

import os

os.environ["USE_IN_MEMORY_STORES"] = "true"
os.environ["OPENAI_API_KEY"] = ""
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-for-pytest-only-32ch!")
