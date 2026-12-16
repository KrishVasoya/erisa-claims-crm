from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user, get_db
from app.claim_rules import (
    ConflictingClaimVersions,
    appeal_deadline,
    authoritative_version,
)
from app.config import settings
from app.models import Account, Claim, ClaimVersion, Payer, Payment, User
from app.recovery import recovered_cents

router = APIRouter(prefix="/claims")


class WorkTodayItem(BaseModel):
    claim_id: UUID
    claim_number: str
    account_id: str
    hospital_name: str
    payer_name: Optional[str]  # noqa: UP045
    workflow_status: str
    appeal_deadline: Optional[date]  # noqa: UP045
    days_remaining: Optional[int]  # noqa: UP045
    deadline_state: str
    expected_amount: Optional[str]  # noqa: UP045
    recovered_amount: Optional[str]  # noqa: UP045
    outstanding_amount: Optional[str]  # noqa: UP045
    review_reason: Optional[str]  # noqa: UP045


def dollars(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def work_today(session: Session, as_of: date) -> list[WorkTodayItem]:
    """Three bulk reads; conflicting/missing versions appear last for review."""
    claims = session.execute(
        select(Claim, Account)
        .join(Account, Claim.account_id == Account.id)
        .where(Claim.workflow_status != "Denied - Final")
    ).all()
    versions = defaultdict(list)
    payers = {}
    for version, payer_name in session.execute(
        select(ClaimVersion, Payer.display_name).outerjoin(
            Payer, ClaimVersion.payer_id == Payer.id
        )
    ):
        versions[version.claim_id].append(version)
        payers[version.id] = payer_name
    payments = defaultdict(list)
    for payment in session.scalars(
        select(Payment).where(
            Payment.state == "accepted", Payment.claim_id.is_not(None)
        )
    ):
        payments[payment.claim_id].append(payment)
    result = []
    for claim, account in claims:
        try:
            current = authoritative_version(versions[claim.id])
        except ConflictingClaimVersions:
            current = None
            reason = "conflicting claim versions"
        else:
            reason = "missing claim version" if current is None else None
        if current is None:
            result.append(
                WorkTodayItem(
                    claim_id=claim.id,
                    claim_number=claim.external_number,
                    account_id=account.external_id,
                    hospital_name=account.name,
                    payer_name=None,
                    workflow_status=claim.workflow_status,
                    appeal_deadline=None,
                    days_remaining=None,
                    deadline_state="unknown",
                    expected_amount=None,
                    recovered_amount=None,
                    outstanding_amount=None,
                    review_reason=reason,
                )
            )
            continue
        recovered = recovered_cents(claim.id, payments[claim.id])
        outstanding = max(current.expected_amount_cents - recovered, 0)
        if outstanding == 0:
            continue
        deadline = appeal_deadline(current)
        days = (deadline - as_of).days if deadline else None
        state = (
            "unknown"
            if days is None
            else "overdue"
            if days < 0
            else "due soon"
            if days <= 30
            else "upcoming"
        )
        result.append(
            WorkTodayItem(
                claim_id=claim.id,
                claim_number=claim.external_number,
                account_id=account.external_id,
                hospital_name=account.name,
                payer_name=payers[current.id],
                workflow_status=claim.workflow_status,
                appeal_deadline=deadline,
                days_remaining=days,
                deadline_state=state,
                expected_amount=dollars(current.expected_amount_cents),
                recovered_amount=dollars(recovered),
                outstanding_amount=dollars(outstanding),
                review_reason="receipt date missing or unreliable"
                if deadline is None
                else None,
            )
        )

    def sort_key(item):
        group = (
            2
            if item.outstanding_amount is None
            else 1
            if item.appeal_deadline is None
            else 0
        )
        # Decimal strings are converted back to integer cents without floating point.
        amount = (
            0
            if item.outstanding_amount is None
            else int(item.outstanding_amount.replace(".", ""))
        )
        return (
            group,
            item.appeal_deadline or date.max,
            -amount,
            item.account_id,
            item.claim_number,
            str(item.claim_id),
        )

    return sorted(result, key=sort_key)


@router.get("/work-today", response_model=list[WorkTodayItem])
def get_work_today(
    as_of: Optional[date] = None,  # noqa: UP045
    user: User = Depends(get_current_user),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
):
    business_date = (
        as_of
        if as_of is not None
        else datetime.now(timezone.utc)
        .astimezone(ZoneInfo(settings.app_timezone))
        .date()
    )
    return work_today(session, business_date)
