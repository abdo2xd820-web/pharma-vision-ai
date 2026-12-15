#!/usr/bin/env python3
"""Run the Phase 2.0 shell locally and seed demo users (synthetic only).

Usage:
  PYTHONPATH=src python3 scripts/run_phase20.py --seed-demo
Demo passwords are for local synthetic testing only; change before any
shared deployment. No external provider, no paid calls.
"""
from __future__ import annotations

import argparse
import sqlite3

from pharma_vision.app.config import Config
from pharma_vision.app.server import App, serve

DEMO_USERS = [
    ("admin@demo.local", "admin-demo-pass", "admin", "Demo Admin"),
    ("pharmacist@demo.local", "pharmacist-demo-pass", "pharmacist", "Demo Pharmacist"),
    ("doctor@demo.local", "doctor-demo-pass", "doctor", "Demo Doctor (read-only)"),
    ("viewer@demo.local", "viewer-demo-pass", "viewer", "Demo Viewer (read-only)"),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed-demo", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    config = Config.from_env()
    if args.seed_demo:
        app = App(config)
        for email, password, role, name in DEMO_USERS:
            try:
                app.create_user(email, password, role, name)
                print("seeded", email, role)
            except sqlite3.IntegrityError:
                print("exists", email)
    serve(config, port=args.port)


if __name__ == "__main__":
    main()
