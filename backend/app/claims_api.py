# ruff: noqa: B008, UP045
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.activity_rules import correct_activity, create_activity, current_revision
from app.auth import get_current_user, get_db
from app.claim_rules import (
    ConflictingClaimVersions,
    appeal_deadline,
    authoritative_version,
    receipt_date_validity,
)
from app.config import settings
from app.models import (
    Account,
    Activity,
    ActivityRevision,
    Claim,
    ClaimStatusEvent,
    ClaimVersion,
    Payer,
    Payment,
    User,
)
from app.recovery import financially_paid, outstanding_cents, recovered_cents
from app.work_today import dollars
from app.workflow import transition_claim

router = APIRouter()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActivityInput(StrictModel):
    activity_type: Literal["call", "email", "chat", "note"]
    activity_date: date
    note: str = Field(min_length=1, max_length=20000)

    @field_validator("note")
    @classmethod
    def note_not_blank(cls, value):
        if not value.strip():
            raise ValueError("Note must not be blank")
        return value


class CorrectionInput(ActivityInput):
    expected_revision: int = Field(ge=1)
    correction_reason: str = Field(min_length=1, max_length=2000)

    @field_validator("correction_reason")
    @classmethod
    def reason_not_blank(cls, value):
        if not value.strip():
            raise ValueError("Correction reason must not be blank")
        return value


class StatusInput(StrictModel):
    new_status: Literal["New", "In Review", "Appealed", "Denied - Final"]
    expected_revision: int = Field(ge=0)
    reason: Optional[str] = None


class ClaimSummary(BaseModel):
    claim_id: UUID
    claim_number: str
    account_id: str
    hospital_name: str
    payer_name: Optional[str]
    workflow_status: str
    workflow_revision: int
    appeal_deadline: Optional[date]
    expected_amount: Optional[str]
    recovered_amount: Optional[str]
    outstanding_amount: Optional[str]
    review_reason: Optional[str]


class ClaimList(BaseModel):
    items: list[ClaimSummary]
    total: int
    page: int
    page_size: int


class PaymentView(BaseModel):
    payment_date: date
    reference: str
    amount: str
    state: str


class RevisionView(BaseModel):
    revision: int
    activity_type: str
    note: str
    activity_date: date
    actor_label: str
    actor_kind: str
    actor_user_id: Optional[UUID]
    correction_reason: Optional[str]
    created_at: datetime


class ActivityView(RevisionView):
    activity_id: UUID
    corrected: bool


class StatusEventView(BaseModel):
    previous_status: str
    new_status: str
    actor: str
    reason: Optional[str]
    created_at: datetime


class ClaimDetail(BaseModel):
    claim: ClaimSummary
    source_status: Optional[str]
    date_of_service: Optional[date]
    denial_date: Optional[date]
    denial_received_date: Optional[date]
    deadline_validity: str
    denial_reason: Optional[str]
    billed_amount: Optional[str]
    financially_paid: Optional[bool]
    payments: list[PaymentView]
    activities: list[ActivityView]
    workflow_history: list[StatusEventView]
    review_indicators: list[str]


def business_timestamp(value: datetime) -> datetime:
    """SQLite stores audit instants as naive UTC; expose the configured business offset."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(ZoneInfo(settings.app_timezone))


def revision_view(rev):
    return RevisionView(
        revision=rev.revision,
        activity_type=rev.activity_type,
        note=rev.note,
        activity_date=rev.activity_date,
        actor_label=rev.actor_label,
        actor_kind=rev.actor_kind,
        actor_user_id=rev.actor_user_id,
        correction_reason=rev.correction_reason,
        created_at=rev.created_at,
    )


def get_claim(session, claim_id):
    claim = session.get(Claim, claim_id)
    if claim is None:
        raise HTTPException(404, "Claim not found")
    return claim


def summaries(session, claims):
    if not claims:
        return []
    ids = [claim.id for claim, _ in claims]
    versions = {}
    for v in session.scalars(
        select(ClaimVersion).where(ClaimVersion.claim_id.in_(ids))
    ):
        versions.setdefault(v.claim_id, []).append(v)
    payments = {}
    for p in session.scalars(select(Payment).where(Payment.claim_id.in_(ids))):
        payments.setdefault(p.claim_id, []).append(p)
    payer_ids = {v.payer_id for vs in versions.values() for v in vs if v.payer_id}
    payers = (
        {
            p.id: p.display_name
            for p in session.scalars(select(Payer).where(Payer.id.in_(payer_ids)))
        }
        if payer_ids
        else {}
    )
    result = []
    for claim, account in claims:
        vs = versions.get(claim.id, [])
        try:
            current = authoritative_version(vs)
            review = "missing claim version" if current is None else None
        except ConflictingClaimVersions:
            current, review = None, "conflicting claim versions"
        ps = payments.get(claim.id, [])
        recovered = recovered_cents(claim.id, ps)
        item = ClaimSummary(
            claim_id=claim.id,
            claim_number=claim.external_number,
            account_id=account.external_id,
            hospital_name=account.name,
            payer_name=payers.get(current.payer_id) if current else None,
            workflow_status=claim.workflow_status,
            workflow_revision=claim.workflow_revision,
            appeal_deadline=appeal_deadline(current) if current else None,
            expected_amount=dollars(current.expected_amount_cents) if current else None,
            recovered_amount=dollars(recovered) if current else None,
            outstanding_amount=dollars(outstanding_cents(claim.id, vs, ps))
            if current
            else None,
            review_reason=review,
        )
        result.append((item, current, vs, ps))
    return result


@router.get("/claims", response_model=ClaimList)
def list_claims(
    claim_number: Optional[str] = Query(None, min_length=1, max_length=100),
    account: Optional[str] = Query(None, min_length=1),
    payer: Optional[str] = Query(None, min_length=1),
    workflow_status: Optional[
        Literal["New", "In Review", "Appealed", "Denied - Final"]
    ] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    query = select(Claim, Account).join(Account, Claim.account_id == Account.id)
    for value in (claim_number, account, payer):
        if value is not None and not value.strip():
            raise HTTPException(422, "Filter must not be blank")
    if claim_number is not None:
        query = query.where(
            Claim.external_number.contains(claim_number.strip(), autoescape=True)
        )
    if account is not None:
        query = query.where(Account.external_id == account.strip())
    if workflow_status is not None:
        query = query.where(Claim.workflow_status == workflow_status)
    if payer is not None:
        # Payer filtering applies to the authoritative version below, before pagination.
        pass
    rows = session.execute(
        query.order_by(Account.external_id, Claim.external_number, Claim.id)
    ).all()
    data = summaries(session, rows)
    if payer is not None:
        data = [
            entry
            for entry in data
            if entry[0].payer_name
            and entry[0].payer_name.casefold() == payer.strip().casefold()
        ]
    total = len(data)
    return ClaimList(
        items=[v[0] for v in data[(page - 1) * page_size : page * page_size]],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/claims/{claim_id}", response_model=ClaimDetail)
def claim_detail(
    claim_id: UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    claim = get_claim(session, claim_id)
    account = session.get(Account, claim.account_id)
    summary, current, versions, payments = summaries(session, [(claim, account)])[0]
    activity_rows = session.execute(
        select(Activity, ActivityRevision)
        .join(ActivityRevision, Activity.id == ActivityRevision.activity_id)
        .where(Activity.claim_id == claim.id)
        .order_by(ActivityRevision.revision.desc())
    ).all()
    latest = {}
    for activity, revision in activity_rows:
        latest.setdefault(activity.id, revision)
    activities = [
        ActivityView(
            activity_id=activity_id,
            corrected=rev.revision > 1,
            **revision_view(rev).model_dump(),
        )
        for activity_id, rev in latest.items()
    ]
    activities.sort(key=lambda x: (x.activity_date, str(x.activity_id)))
    history = session.execute(
        select(ClaimStatusEvent, User.display_name)
        .join(User, ClaimStatusEvent.actor_id == User.id)
        .where(ClaimStatusEvent.claim_id == claim.id)
        .order_by(ClaimStatusEvent.revision)
    ).all()
    issues = []
    if summary.review_reason:
        issues.append(summary.review_reason)
    if current and summary.appeal_deadline is None:
        issues.append("receipt date missing or unreliable")
    if session.scalar(
        select(func.count())
        .select_from(Payment)
        .where(
            Payment.account_id == claim.account_id,
            Payment.claim_id.is_(None),
            Payment.source_claim_number == claim.external_number,
            Payment.state != "accepted",
        )
    ):
        issues.append("unresolved payment reference")
    return ClaimDetail(
        claim=summary,
        source_status=current.source_status if current else None,
        date_of_service=current.date_of_service if current else None,
        denial_date=current.denial_date if current else None,
        denial_received_date=current.denial_received_date if current else None,
        deadline_validity=receipt_date_validity(
            current.denial_date, current.denial_received_date
        ).value
        if current
        else "unknown",
        denial_reason=current.denial_reason if current else None,
        billed_amount=dollars(current.billed_amount_cents) if current else None,
        financially_paid=financially_paid(claim.id, versions, payments)
        if current
        else None,
        payments=[
            PaymentView(
                payment_date=p.payment_date,
                reference=p.raw_reference,
                amount=dollars(p.amount_cents),
                state=p.state,
            )
            for p in sorted(payments, key=lambda p: (p.payment_date, str(p.id)))
        ],
        activities=activities,
        workflow_history=[
            StatusEventView(
                previous_status=e.previous_status,
                new_status=e.new_status,
                actor=name,
                reason=e.reason,
                created_at=business_timestamp(e.created_at),
            )
            for e, name in history
        ],
        review_indicators=issues,
    )


@router.get("/activities/{activity_id}/revisions", response_model=list[RevisionView])
def revision_history(
    activity_id: UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    if session.get(Activity, activity_id) is None:
        raise HTTPException(404, "Activity not found")
    return [
        revision_view(r)
        for r in session.scalars(
            select(ActivityRevision)
            .where(ActivityRevision.activity_id == activity_id)
            .order_by(ActivityRevision.revision)
        )
    ]


@router.post(
    "/claims/{claim_id}/activities", response_model=ActivityView, status_code=201
)
def log_activity(
    claim_id: UUID,
    body: ActivityInput,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    get_claim(session, claim_id)
    activity = create_activity(
        session,
        claim_id=claim_id,
        activity_date=body.activity_date,
        source_type=body.activity_type,
        note=body.note,
        actor_label=user.display_name,
        actor_kind="human",
        actor_user_id=user.id,
    )
    revision = current_revision(session, activity.id)
    session.commit()
    return ActivityView(
        activity_id=activity.id, corrected=False, **revision_view(revision).model_dump()
    )


@router.post(
    "/activities/{activity_id}/corrections",
    response_model=ActivityView,
    status_code=201,
)
def correction(
    activity_id: UUID,
    body: CorrectionInput,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    if session.get(Activity, activity_id) is None:
        raise HTTPException(404, "Activity not found")
    try:
        revision = correct_activity(
            session,
            activity_id=activity_id,
            expected_revision=body.expected_revision,
            activity_date=body.activity_date,
            source_type=body.activity_type,
            note=body.note,
            actor_label=user.display_name,
            correction_reason=body.correction_reason,
            actor_user_id=user.id,
        )
        session.commit()
    except (ValueError, IntegrityError):
        session.rollback()
        raise HTTPException(409, "Activity revision is stale") from None
    return ActivityView(
        activity_id=activity_id, corrected=True, **revision_view(revision).model_dump()
    )


@router.post("/claims/{claim_id}/status", response_model=StatusEventView)
def status_change(
    claim_id: UUID,
    body: StatusInput,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    claim = get_claim(session, claim_id)
    if claim.workflow_revision != body.expected_revision:
        raise HTTPException(409, "Workflow revision is stale")
    try:
        event = transition_claim(
            session,
            claim_id=claim_id,
            actor=user,
            new_status=body.new_status,
            expected_revision=body.expected_revision,
            reason=body.reason,
        )
        session.commit()
    except ValueError as exc:
        session.rollback()
        raise HTTPException(
            409 if "stale" in str(exc) else 422, "Invalid or stale workflow transition"
        ) from None
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "Workflow revision is stale") from None
    return StatusEventView(
        previous_status=event.previous_status,
        new_status=event.new_status,
        actor=user.display_name,
        reason=event.reason,
        created_at=business_timestamp(event.created_at),
    )
