import pytest

from crewloom_core.api.access import DomainError
from crewloom_core.db.reviews import decision_transition


@pytest.mark.parametrize(
    ("current", "next_decision", "allowed"),
    [
        ("PENDING", "APPROVE", True),
        ("PENDING", "REQUEST_CHANGES", True),
        ("APPROVED", "REVOKE", True),
        ("APPROVED", "APPROVE", False),
        ("CHANGES_REQUESTED", "APPROVE", False),
        ("REVOKED", "APPROVE", False),
        ("PENDING", "REVOKE", False),
    ],
)
def test_review_round_decisions(current, next_decision, allowed):
    if allowed:
        decision_transition(current, next_decision)
    else:
        with pytest.raises(DomainError) as exc:
            decision_transition(current, next_decision)
        assert exc.value.status == 409
