"""Compatibility scoring — weights are DB-configurable via ScoringWeight."""
import logging

from apps.matchmaking.models import ScoringWeight

logger = logging.getLogger(__name__)

DEFAULT_WEIGHTS = {
    "intentions": 0.25,
    "values": 0.20,
    "shared_interests": 0.20,
    "lifestyle": 0.15,
    "communication": 0.10,
    "location": 0.10,
}


def get_weights() -> dict[str, float]:
    """Use configured positive weights, falling back per factor to safe defaults.

    New ScoringWeight rows default to 0.0. Treating such rows as a complete
    configuration zeroed every compatibility score and removed all AI
    discovery candidates. Zero values are treated as unset until configured.
    """
    configured = {
        w.factor: w.weight
        for w in ScoringWeight.objects.filter(is_active=True, weight__gt=0)
    }
    return {**DEFAULT_WEIGHTS, **configured}


def score_pair(user_a, user_b) -> tuple[float, dict]:
    """Return (score 0..1, factor breakdown with safe explanations)."""
    pa = getattr(user_a, "profile", None)
    pb = getattr(user_b, "profile", None)
    if not pa or not pb:
        return 0.0, {}

    weights = get_weights()
    factors = {}
    total = 0.0

    def add(name, value, reason):
        nonlocal total
        w = weights.get(name, DEFAULT_WEIGHTS.get(name, 0))
        total += w * value
        if value > 0:
            factors[name] = {"score": round(value, 3), "reason": reason}

    # Intentions overlap
    a_int = set(pa.relationship_intentions or [])
    b_int = set(pb.relationship_intentions or [])
    if a_int and b_int:
        overlap = len(a_int & b_int) / len(a_int | b_int)
        add("intentions", overlap, "Shared relationship goals")

    # Shared interests
    a_ints = set(pa.interests.values_list("id", flat=True))
    b_ints = set(pb.interests.values_list("id", flat=True))
    if a_ints and b_ints:
        overlap = len(a_ints & b_ints) / min(len(a_ints), len(b_ints))
        add("shared_interests", overlap, "Common interests")

    # Languages overlap
    a_lang = set(pa.languages.values_list("code", flat=True))
    b_lang = set(pb.languages.values_list("code", flat=True))
    if a_lang and b_lang:
        overlap = len(a_lang & b_lang) / len(a_lang | b_lang)
        add("communication", overlap, "Shared languages")

    # Location proximity (coarse)
    if pa.country_code and pb.country_code:
        if pa.country_code == pb.country_code:
            add("location", 1.0, "Same country")
        else:
            add("location", 0.3, "International match")

    # Lifestyle keys overlap (non-sensitive self-described tags only)
    a_life = set((pa.lifestyle or {}).keys())
    b_life = set((pb.lifestyle or {}).keys())
    if a_life and b_life:
        overlap = len(a_life & b_life) / min(len(a_life), len(b_life))
        add("lifestyle", overlap, "Similar lifestyle")

    return round(total, 4), factors
