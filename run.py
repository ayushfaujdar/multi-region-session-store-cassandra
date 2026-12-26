"""Entry point: python run.py  (memory mode by default)."""

import os

from app.api import create_app

if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
