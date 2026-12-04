"""Start the local dashboard: python app.py, then open http://127.0.0.1:8765/monitor"""
from __future__ import annotations

import argparse

from opinion.server import serve
from opinion.service import load_settings

if __name__ == "__main__":
    load_settings()
    parser = argparse.ArgumentParser(description="서울시설공단 시민 여론 관제 대시보드")
    parser.add_argument("--port", type=int, default=8765)
    serve(parser.parse_args().port)
