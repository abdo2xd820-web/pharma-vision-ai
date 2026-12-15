"""Phase 2.3.1 real-index smoke check (manual, not a unit test).

Usage:
    PYTHONPATH=src python3 scripts/smoke_name_index.py \
        ../../drug-data-sources/normalized/name-index.json

Reports index load time, per-query latency, and top candidates for
known names, a misspelling, and gibberish. Read-only; no network.
"""
from __future__ import annotations

import resource
import sys
import time

from pharma_vision.app.retrieval import clear_index_cache, retrieve

QUERIES = [
    ("Augmentin", {"form": "tablet", "strength": "1 g"}),
    ("Conventin", {}),
    ("Coversyl", {}),
    ("augmentn", {}),
    ("conventn", {}),
    ("xqzwkj", {}),
]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    path = sys.argv[1]
    clear_index_cache()
    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    start = time.perf_counter()
    first = retrieve("Augmentin", index_path=path)
    load_s = time.perf_counter() - start
    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(f"index_status={first['catalog']['index_status']} "
          f"entries={first['catalog']['index_entries']}")
    print(f"first_query_incl_load={load_s:.3f}s "
          f"maxrss_delta={(rss_after - rss_before) / 1024:.1f} MiB "
          f"maxrss={rss_after / 1024:.1f} MiB")
    for raw, kwargs in QUERIES:
        start = time.perf_counter()
        result = retrieve(raw, index_path=path, **kwargs)
        elapsed_ms = (time.perf_counter() - start) * 1000
        print(f"\n{raw!r} {kwargs} -> {result['state']} "
              f"({elapsed_ms:.1f} ms)")
        for cand in result["candidates"]:
            print(f"  #{cand['rank']} {cand['name']} "
                  f"score={cand['score']} category={cand['category']} "
                  f"source={cand['source_id']} "
                  f"verification={cand['verification_status']} "
                  f"confirmed={cand['confirmed']}"
                  + (f" lasa_of={cand['lasa_of']}"
                     if cand.get("lasa_of") else ""))
    # Warm-query latency distribution over repeated known queries.
    times = []
    for _ in range(20):
        for raw, kwargs in QUERIES:
            start = time.perf_counter()
            retrieve(raw, index_path=path, **kwargs)
            times.append((time.perf_counter() - start) * 1000)
    times.sort()
    print(f"\nwarm queries n={len(times)} median={times[len(times)//2]:.1f} ms "
          f"p95={times[int(len(times)*0.95)]:.1f} ms max={times[-1]:.1f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
