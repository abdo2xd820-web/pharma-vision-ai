#!/usr/bin/env python3
"""Run one retention sweep (also scheduled in-process by serve()).

Deletes past-retention prescription records/files and audits each
deletion as system:retention. Best-effort overwrite; physical erasure
cannot be guaranteed on SSD/CoW/snapshot storage — see checklist.
"""
from pharma_vision.app.config import Config
from pharma_vision.app.server import App

if __name__ == "__main__":
    app = App(Config.from_env())
    print("retention sweep deleted:", app.purge_expired())
