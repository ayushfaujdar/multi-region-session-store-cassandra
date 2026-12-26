"""Vercel serverless entrypoint: serves dashboard + API (memory mode)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.api import create_app  # noqa: E402

app = create_app()
