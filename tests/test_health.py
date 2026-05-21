from outbound.infra.health import compute_score


def test_score_perfect_health() -> None:
    assert compute_score(1.0, 0.0, 0.0) == 1.0


def test_score_total_failure() -> None:
    assert compute_score(0.0, 1.0, 1.0) == 0.0


def test_score_weighting() -> None:
    # warmup 0.8, bounce 0.05, spam 0.02
    # = 0.5 * 0.8 + 0.3 * 0.95 + 0.2 * 0.98 = 0.4 + 0.285 + 0.196 = 0.881
    score = compute_score(0.8, 0.05, 0.02)
    assert abs(score - 0.881) < 1e-6


def test_score_clamps_to_zero_one() -> None:
    # Defensive: clamp out-of-range inputs
    assert compute_score(2.0, -1.0, 0.0) == 1.0
    assert compute_score(-1.0, 2.0, 2.0) == 0.0


def test_threshold_decision() -> None:
    # Default threshold is 0.6 — a score below that should be flagged
    # warmup 0.2, bounce 0.2, spam 0.1
    # = 0.5*0.2 + 0.3*0.8 + 0.2*0.9 = 0.1 + 0.24 + 0.18 = 0.52
    bad = compute_score(0.2, 0.2, 0.1)
    assert bad < 0.6
    good = compute_score(0.9, 0.01, 0.01)
    assert good >= 0.6
