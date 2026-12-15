import uuid
from datetime import datetime

import pytest

from app.claim_rules import ConflictingClaimVersions
from app.models import ClaimVersion, Payment
from app.recovery import financially_paid, outstanding_cents, recovered_cents


@pytest.fixture
def claim_id():
    return uuid.uuid4()


def version(claim_id, expected, *, when=None, status="New"):
    return ClaimVersion(
        id=uuid.uuid4(),
        claim_id=claim_id,
        source_created_at=when or datetime(2026, 7, 1),
        expected_amount_cents=expected,
        billed_amount_cents=999999,
        patient_ref="PT-1",
        payer_id=None,
        date_of_service=None,
        denial_date=None,
        denial_received_date=None,
        denial_reason="test",
        source_status=status,
        next_follow_up=None,
    )


def payment(claim_id, amount, state="accepted"):
    return Payment(claim_id=claim_id, state=state, amount_cents=amount)


def test_no_payments_and_source_paid_is_not_payment(claim_id):
    versions = [version(claim_id, 3009977, status="Paid")]
    assert recovered_cents(claim_id, []) == 0
    assert outstanding_cents(claim_id, versions, []) == 3009977
    assert not financially_paid(claim_id, versions, [])
    assert versions[0].source_status == "Paid"


def test_partial_multiple_exact_and_overpayment(claim_id):
    versions = [version(claim_id, 948000, status="Appealed")]
    first = payment(claim_id, 278055)
    assert recovered_cents(claim_id, [first]) == 278055
    assert outstanding_cents(claim_id, versions, [first]) == 669945
    assert not financially_paid(claim_id, versions, [first])
    second = payment(claim_id, 669945)
    payments = [first, second]
    assert recovered_cents(claim_id, payments) == 948000
    assert outstanding_cents(claim_id, versions, payments) == 0
    assert financially_paid(claim_id, versions, payments)
    assert versions[0].source_status == "Appealed"
    payments.append(payment(claim_id, 1))
    assert recovered_cents(claim_id, payments) == 948001
    assert outstanding_cents(claim_id, versions, payments) == 0
    assert financially_paid(claim_id, versions, payments)


def test_only_accepted_resolved_payments_count(claim_id):
    payments = [
        payment(None, 1000),
        payment(claim_id, 2000, "unresolved"),
        payment(claim_id, 3000, "conflict"),
        payment(uuid.uuid4(), 4000),
        payment(claim_id, 1),
    ]
    assert recovered_cents(claim_id, payments) == 1
    assert outstanding_cents(claim_id, [version(claim_id, 100)], payments) == 99
    with pytest.raises(ValueError):
        recovered_cents(None, payments)


def test_latest_version_and_conflict(claim_id):
    older = version(claim_id, 533813, when=datetime(2026, 7, 5))
    newer = version(claim_id, 658813, when=datetime(2026, 7, 14))
    payments = [payment(claim_id, 533813)]
    assert outstanding_cents(claim_id, [newer, older], payments) == 125000
    assert not financially_paid(claim_id, [older, newer], payments)
    conflict = version(claim_id, 658814, when=datetime(2026, 7, 14))
    with pytest.raises(ConflictingClaimVersions):
        outstanding_cents(claim_id, [older, newer, conflict], payments)
    with pytest.raises(ConflictingClaimVersions):
        financially_paid(claim_id, [older, newer, conflict], payments)
    with pytest.raises(ValueError):
        outstanding_cents(claim_id, [], payments)
    with pytest.raises(ValueError):
        outstanding_cents(claim_id, [version(uuid.uuid4(), 1)], payments)


def test_zero_expected_is_no_balance_not_paid(claim_id):
    versions = [version(claim_id, 0)]
    for payments in ([], [payment(claim_id, 1)]):
        assert outstanding_cents(claim_id, versions, payments) == 0
        assert not financially_paid(claim_id, versions, payments)
