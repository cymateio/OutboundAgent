import pytest
from pydantic import ValidationError

from outbound.replies.classifier import Classification


def test_classification_valid() -> None:
    c = Classification(
        category="positive",
        confidence=0.9,
        reasoning="Clear interest in scheduling.",
    )
    assert c.category == "positive"
    assert c.mentioned_objection is None


def test_classification_rejects_unknown_category() -> None:
    with pytest.raises(ValidationError):
        Classification(category="enthusiastic", confidence=0.9, reasoning="x")  # type: ignore[arg-type]


def test_confidence_bounded() -> None:
    with pytest.raises(ValidationError):
        Classification(category="positive", confidence=1.5, reasoning="x")
    with pytest.raises(ValidationError):
        Classification(category="positive", confidence=-0.1, reasoning="x")


def test_objection_with_mention() -> None:
    c = Classification(
        category="objection",
        confidence=0.88,
        reasoning="They named the competitor.",
        mentioned_objection="We already use another cold-email tool",
    )
    assert c.mentioned_objection == "We already use another cold-email tool"
