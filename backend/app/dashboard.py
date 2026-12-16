from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import get_current_user, get_db
from app.claim_rules import ConflictingClaimVersions, authoritative_version
from app.config import settings
from app.models import Account, Claim, ClaimVersion, Payer, Payment, User
from app.work_today import dollars

router = APIRouter(prefix="/dashboard")


class MonthlyRecovery(BaseModel):
    month: str
    recovered_amount: str


class HospitalRecovery(BaseModel):
    account_id: str
    hospital_name: str
    recovered_amount: str


class PayerRecovery(BaseModel):
    payer_id: Optional[str]  # noqa: UP045
    payer_name: str
    recovered_amount: str


class RecoveryDashboard(BaseModel):
    as_of: date
    this_month: str
    total_recovered: str
    accepted_payment_count: int
    recovery_over_time: list[MonthlyRecovery]
    recovery_by_hospital: list[HospitalRecovery]
    recovery_by_payer: list[PayerRecovery]


def recovery_dashboard(session: Session, as_of: date) -> RecoveryDashboard:
    """Aggregate accepted, resolved payments received by as_of, in integer cents."""
    population = (
        Payment.state == "accepted",
        Payment.claim_id.is_not(None),
        Payment.payment_date <= as_of,
    )
    month = func.strftime("%Y-%m", Payment.payment_date)
    monthly = session.execute(
        select(
            month.label("month"), func.sum(Payment.amount_cents), func.count(Payment.id)
        )
        .join(Claim, Payment.claim_id == Claim.id)
        .where(*population)
        .group_by(month)
        .order_by(month)
    ).all()
    hospitals = session.execute(
        select(Account.external_id, Account.name, func.sum(Payment.amount_cents))
        .join(Claim, Claim.account_id == Account.id)
        .join(Payment, Payment.claim_id == Claim.id)
        .where(*population)
        .group_by(Account.id, Account.external_id, Account.name)
    ).all()
    claim_totals = session.execute(
        select(Claim.id, func.sum(Payment.amount_cents))
        .join(Payment, Payment.claim_id == Claim.id)
        .where(*population)
        .group_by(Claim.id)
    ).all()
    versions = defaultdict(list)
    names = {}
    if claim_totals:
        claim_ids = [claim_id for claim_id, _ in claim_totals]
        for version, name in session.execute(
            select(ClaimVersion, Payer.display_name)
            .outerjoin(Payer, Payer.id == ClaimVersion.payer_id)
            .where(ClaimVersion.claim_id.in_(claim_ids))
        ):
            versions[version.claim_id].append(version)
            names[version.payer_id] = name
    payer_totals = defaultdict(int)
    for claim_id, amount in claim_totals:
        try:
            version = authoritative_version(versions[claim_id])
        except ConflictingClaimVersions:
            version = None
        payer_totals[version.payer_id if version else None] += amount
    total = sum(amount for _, amount, _ in monthly)
    current_month = as_of.strftime("%Y-%m")
    return RecoveryDashboard(
        as_of=as_of,
        this_month=dollars(
            sum(amount for m, amount, _ in monthly if m == current_month)
        ),
        total_recovered=dollars(total),
        accepted_payment_count=sum(count for _, _, count in monthly),
        recovery_over_time=[
            MonthlyRecovery(month=m, recovered_amount=dollars(amount))
            for m, amount, _ in monthly
        ],
        recovery_by_hospital=[
            HospitalRecovery(
                account_id=external_id,
                hospital_name=name,
                recovered_amount=dollars(amount),
            )
            for external_id, name, amount in sorted(
                hospitals, key=lambda row: (-row[2], row[0])
            )
        ],
        recovery_by_payer=[
            PayerRecovery(
                payer_id=str(key) if key else None,
                payer_name=names.get(key) or "Unknown",
                recovered_amount=dollars(amount),
            )
            for key, amount in sorted(
                payer_totals.items(),
                key=lambda row: (
                    -row[1],
                    (names.get(row[0]) or "Unknown").casefold(),
                    str(row[0]),
                ),
            )
        ],
    )


@router.get("/recovery", response_model=RecoveryDashboard)
def get_dashboard(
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
    return recovery_dashboard(session, business_date)
