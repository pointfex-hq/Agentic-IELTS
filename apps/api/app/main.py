"""ASGI entry point used by `make dev-api`.

TODO(L-04): replace with the app factory (prefix /api/v1, /health, /ready).
"""

from fastapi import FastAPI

app = FastAPI(title="Agentic IELTS Listening API", version="0.1.0")
