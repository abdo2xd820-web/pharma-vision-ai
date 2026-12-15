"""Deterministic, stratified dataset splitting with leakage groups."""
from __future__ import annotations

import hashlib
from collections import defaultdict


def _hash_key(seed: str, value: str) -> str:
    return hashlib.sha256(f"{seed}:{value}".encode()).hexdigest()


def split_dataset(
    entries: list[dict],
    seed: str = "pharma-vision-v1",
    ratios: tuple[float, float, float] = (0.70, 0.15, 0.15),
) -> dict[str, list[str]]:
    """Split manifest entries into train/dev/test sample_id lists.

    Stratified by (legibility, language_mix). Entries sharing a
    `group_id` (same patient/pharmacy batch/near-duplicates) always
    land in the same split to prevent leakage.
    """
    if abs(sum(ratios) - 1.0) > 1e-9:
        raise ValueError("ratios must sum to 1.0")

    # Group entries first; a group is assigned as one unit.
    groups: dict[str, list[dict]] = defaultdict(list)
    for entry in entries:
        groups[entry.get("group_id") or entry["sample_id"]].append(entry)

    strata: dict[tuple, list[str]] = defaultdict(list)
    for group_id, members in groups.items():
        first = members[0]
        strata[(first.get("legibility", "medium"), first.get("language_mix", "mixed"))].append(group_id)

    assignment: dict[str, str] = {}
    for stratum, group_ids in strata.items():
        ordered = sorted(group_ids, key=lambda g: _hash_key(seed, g))
        n = len(ordered)
        n_train = round(n * ratios[0])
        n_dev = round(n * ratios[1])
        for i, group_id in enumerate(ordered):
            if i < n_train:
                assignment[group_id] = "train"
            elif i < n_train + n_dev:
                assignment[group_id] = "dev"
            else:
                assignment[group_id] = "test"

    result: dict[str, list[str]] = {"train": [], "dev": [], "test": []}
    for group_id, members in groups.items():
        for entry in members:
            result[assignment[group_id]].append(entry["sample_id"])
    for split in result:
        result[split].sort()
    return result
