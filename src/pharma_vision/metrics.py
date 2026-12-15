"""Safety metrics: never report accuracy alone.

Always report false positives, false negatives, coverage, abstention,
selective accuracy and Wilson confidence intervals together.
Target (Marvin, 2026-12-15): near-zero false-positive identifications
presented as confirmed. This module measures; it does not claim the
target is achieved — that requires independent validation data.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a binomial proportion."""
    if total == 0:
        return (0.0, 1.0)
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    margin = (z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


@dataclass
class ItemOutcome:
    gold_name: str | None          # None = no such medicine / unreadable gold
    predicted_name: str | None     # None = system abstained (ambiguous/unreadable)
    presented_as_confirmed: bool = False
    language: str = "mixed"        # arabic | english | mixed
    dosage_form: str | None = None


def _norm(name: str | None) -> str | None:
    return name.strip().lower() if name else None


def compute_metrics(outcomes: list[ItemOutcome]) -> dict:
    total = len(outcomes)
    answered = [o for o in outcomes if o.predicted_name is not None]
    abstained = total - len(answered)
    correct = sum(1 for o in answered if _norm(o.predicted_name) == _norm(o.gold_name) and o.gold_name)
    false_positives = [o for o in answered if _norm(o.predicted_name) != _norm(o.gold_name)]
    confirmed_fp = [o for o in false_positives if o.presented_as_confirmed]
    false_negatives = sum(1 for o in outcomes if o.gold_name and o.predicted_name is None)

    def rate_ci(num: int, den: int) -> dict:
        lo, hi = wilson_interval(num, den)
        return {"rate": (num / den if den else None), "ci95": [lo, hi], "n": den}

    return {
        "total_items": total,
        "coverage": rate_ci(len(answered), total),
        "abstention_rate": rate_ci(abstained, total),
        "selective_accuracy": rate_ci(correct, len(answered)),
        "false_positive_rate": rate_ci(len(false_positives), len(answered)),
        "confirmed_false_positive_rate": rate_ci(len(confirmed_fp), len(answered)),
        "false_negative_rate": rate_ci(false_negatives, sum(1 for o in outcomes if o.gold_name)),
        "slices": {
            "by_language": _slice(outcomes, key=lambda o: o.language),
            "by_dosage_form": _slice(outcomes, key=lambda o: o.dosage_form or "unknown"),
        },
        "note": "Near-zero confirmed false positives is the target; it is not claimed achieved without independent validation.",
    }


def _slice(outcomes: list[ItemOutcome], key) -> dict:
    groups: dict[str, list[ItemOutcome]] = {}
    for o in outcomes:
        groups.setdefault(key(o), []).append(o)
    result = {}
    for name, items in sorted(groups.items()):
        answered = [o for o in items if o.predicted_name is not None]
        correct = sum(1 for o in answered if _norm(o.predicted_name) == _norm(o.gold_name) and o.gold_name)
        fp = sum(1 for o in answered if _norm(o.predicted_name) != _norm(o.gold_name))
        result[name] = {
            "total": len(items),
            "coverage": (len(answered) / len(items) if items else None),
            "selective_accuracy": (correct / len(answered) if answered else None),
            "false_positives": fp,
        }
    return result


def calibration_error(predictions: list[tuple[float, bool]], bins: int = 10) -> float:
    """Expected calibration error for (confidence, correct) pairs."""
    if not predictions:
        return 0.0
    total = len(predictions)
    ece = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        bucket = [(c, ok) for c, ok in predictions if lo <= c < hi or (b == bins - 1 and c == 1.0)]
        if not bucket:
            continue
        avg_conf = sum(c for c, _ in bucket) / len(bucket)
        avg_acc = sum(1 for _, ok in bucket if ok) / len(bucket)
        ece += (len(bucket) / total) * abs(avg_conf - avg_acc)
    return ece
