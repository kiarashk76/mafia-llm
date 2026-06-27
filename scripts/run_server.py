#!/usr/bin/env python3
"""Launch the web app (round-table UI + API + WebSocket).

    python scripts/run_server.py            # http://127.0.0.1:8000
    python scripts/run_server.py --port 9000 --reload

For real LLM seats, export OPENAI_API_KEY and OPENAI_BASE_URL first (Gemini's
OpenAI-compatible endpoint works). Without them, LLM seats fall back to safe
default moves so the app still runs.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--reload", action="store_true")
    args = ap.parse_args()
    import uvicorn
    print(f"Open http://{args.host}:{args.port}  (God view shows all roles & beliefs)")
    uvicorn.run("mafia.server.app:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
