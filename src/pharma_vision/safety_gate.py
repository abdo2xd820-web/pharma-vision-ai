"""Budget and privacy gates (Marvin's Phase 1 v2 clarifications).

- Initial AI testing budget: hard cap $10.
- Real prescriptions: only with confirmed provider privacy terms,
  paid-tier (or enterprise/self-hosted) data handling, consent and
  secure processing. Free-tier providers are blocked for real data.
"""
from __future__ import annotations

from dataclasses import dataclass

INITIAL_AI_TESTING_CAP_USD = 10.00


class GateBlocked(Exception):
    pass


@dataclass
class ProviderTerms:
    provider: str
    model: str
    tier: str  # free | paid | enterprise | self_hosted
    privacy_terms_confirmed: bool = False
    data_used_for_training: bool | None = None  # None = unconfirmed
    credential_verified: bool = False


@dataclass
class ProcessingRequest:
    is_real_prescription: bool
    consent_confirmed: bool = False
    secure_processing_confirmed: bool = False
    estimated_cost_usd: float = 0.0


def check_processing_allowed(
    provider: ProviderTerms,
    request: ProcessingRequest,
    spent_usd: float,
    cap_usd: float = INITIAL_AI_TESTING_CAP_USD,
) -> None:
    """Raise GateBlocked with a human-readable reason if processing is not allowed."""
    if not provider.credential_verified:
        raise GateBlocked(f"{provider.provider}: credentials not verified with a real call")
    if spent_usd + request.estimated_cost_usd > cap_usd:
        raise GateBlocked(
            f"budget cap exceeded: spent ${spent_usd:.4f} + estimated ${request.estimated_cost_usd:.4f} > cap ${cap_usd:.2f}"
        )
    if request.is_real_prescription:
        if provider.tier == "free":
            raise GateBlocked("real prescriptions must never be processed on a free-tier provider")
        if not provider.privacy_terms_confirmed:
            raise GateBlocked(f"{provider.provider}: privacy terms not confirmed")
        if provider.data_used_for_training is not False:
            raise GateBlocked(f"{provider.provider}: data-training use must be confirmed as off")
        if not request.consent_confirmed:
            raise GateBlocked("real prescription requires confirmed consent basis")
        if not request.secure_processing_confirmed:
            raise GateBlocked("real prescription requires confirmed secure processing")


def record_spend(spent_usd: float, cost_usd: float, cap_usd: float = INITIAL_AI_TESTING_CAP_USD) -> float:
    if cost_usd < 0:
        raise ValueError("cost cannot be negative")
    new_total = spent_usd + cost_usd
    if new_total > cap_usd:
        raise GateBlocked(f"spend ${new_total:.4f} would exceed hard cap ${cap_usd:.2f}")
    return new_total
